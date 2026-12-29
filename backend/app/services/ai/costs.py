import json
import math
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from time import perf_counter
from typing import Any

from app.core.config import Settings, get_settings
from sqlalchemy.orm import Session

from app.db.models import ReviewJob
from app.services.ai.providers import AIProviderError

IMAGE_TOKENS_PER_FRAME = 256
MAX_REVIEW_FRAMES = 8
VIDEO_REVIEW_CALLS = 4
VIDEO_PROMPT_TOKENS_PER_CALL = 1_500
VISUAL_PROMPT_TOKENS = 4_000
VIDEO_OUTPUT_TOKENS_PER_CALL = 1_500
VISUAL_OUTPUT_TOKENS = 3_000
FILM_PASS_CHUNK_SIZE = 10
FILM_PASS_OVERLAP = 1
FILM_SCENE_PROMPT_TOKENS = 500


class CostConfigurationError(ValueError):
    pass


class PricingNotConfigured(CostConfigurationError):
    pass


class CostLimitExceeded(AIProviderError):
    pass


class CostMeteringUnavailable(AIProviderError):
    pass


@dataclass
class _AICallAudit:
    check_id: str
    model: str
    prompt_version: int
    started_at: float
    cost_micros: int = 0
    cached: bool = False


class ReviewJobCostTracker:
    def __init__(self, session: Session, job: ReviewJob, limit_micros: int) -> None:
        self.session = session
        self.job = job
        self.limit_micros = limit_micros
        self.blocked = (job.cost_micros or 0) >= limit_micros
        self.failure_code: str | None = (
            "PRICING_NOT_CONFIGURED"
            if self.blocked and limit_micros == 0
            else "COST_LIMIT_EXCEEDED"
            if self.blocked
            else None
        )

    def before_paid_call(self) -> None:
        if self.blocked:
            if self.failure_code == "PRICING_NOT_CONFIGURED":
                raise CostMeteringUnavailable(
                    "Pricing not configured for the selected Gemini model; this AI check was not run."
                )
            if self.failure_code == "COST_METERING_UNAVAILABLE":
                raise CostMeteringUnavailable(
                    "Paid calls are blocked because prior usage could not be priced."
                )
            raise CostLimitExceeded("The configured per-job cost limit has been reached.")
        if (self.job.cost_micros or 0) >= self.limit_micros:
            self.blocked = True
            self.failure_code = "COST_LIMIT_EXCEEDED"
            raise CostLimitExceeded("The configured per-job cost limit has been reached.")

    def record_usage(self, usage: object) -> None:
        try:
            amount_micros = measured_cost_micros(usage)
        except (CostConfigurationError, CostMeteringUnavailable) as error:
            self.blocked = True
            self.failure_code = (
                "PRICING_NOT_CONFIGURED"
                if isinstance(error, PricingNotConfigured)
                else "COST_METERING_UNAVAILABLE"
            )
            if isinstance(error, CostMeteringUnavailable):
                raise
            if isinstance(error, PricingNotConfigured):
                raise CostMeteringUnavailable(str(error)) from error
            raise CostMeteringUnavailable(
                "Gemini usage could not be priced with the current model configuration."
            ) from error
        self.job.cost_micros = (self.job.cost_micros or 0) + amount_micros
        self.job.cost_currency = "USD"
        active_call = _CURRENT_AI_CALL.get()
        if active_call is not None:
            active_call.cost_micros += amount_micros
        if self.session.get(ReviewJob, self.job.id) is None:
            self.blocked = True
            self.failure_code = "COST_METERING_UNAVAILABLE"
            raise CostMeteringUnavailable("The review job disappeared during cost metering.")
        self.session.commit()
        if self.job.cost_micros >= self.limit_micros:
            self.blocked = True
            self.failure_code = "COST_LIMIT_EXCEEDED"
            raise CostLimitExceeded("The configured per-job cost limit has been reached.")


@dataclass(frozen=True)
class ModelPrices:
    input_usd_per_million_tokens: Decimal
    output_usd_per_million_tokens: Decimal


@dataclass(frozen=True)
class ReviewCostEstimate:
    estimated_cost_micros: int
    cost_limit_micros: int
    estimated_duration_seconds: int
    cost_currency: str = "USD"


_CURRENT_TRACKER: ContextVar[ReviewJobCostTracker | None] = ContextVar(
    "articog_review_cost_tracker",
    default=None,
)
_CURRENT_MODEL: ContextVar[str | None] = ContextVar("articog_review_model", default=None)
_CURRENT_AI_CHECK: ContextVar[str | None] = ContextVar("articog_ai_check", default=None)
_CURRENT_AI_CALL: ContextVar[_AICallAudit | None] = ContextVar("articog_ai_call", default=None)


def set_current_model(model: str) -> Token:
    return _CURRENT_MODEL.set(model)


def reset_current_model(token: Token) -> None:
    _CURRENT_MODEL.reset(token)


def current_ai_model(settings: Settings | None = None) -> str:
    model = _CURRENT_MODEL.get()
    if model is not None:
        return model
    settings = settings or get_settings()
    return getattr(settings, "ai_model_label", getattr(settings, "gemini_model", "unknown"))


def film_pass_chunk_sizes(scene_count: int) -> list[int]:
    if scene_count < 0:
        raise ValueError("Film scene count cannot be negative.")
    step = FILM_PASS_CHUNK_SIZE - FILM_PASS_OVERLAP
    return [
        min(FILM_PASS_CHUNK_SIZE, scene_count - start)
        for start in range(0, scene_count, step)
    ]


def _image_tokens_per_frame(media_resolution: str) -> int:
    return 64 if media_resolution == "MEDIA_RESOLUTION_LOW" else IMAGE_TOKENS_PER_FRAME


def _video_tokens_per_second(media_resolution: str) -> int:
    # Google documents about 100 tokens/s at low and 300 at high; estimate
    # medium conservatively at the high rate.
    return 100 if media_resolution == "MEDIA_RESOLUTION_LOW" else 300


def set_cost_tracker(tracker: ReviewJobCostTracker) -> Token:
    return _CURRENT_TRACKER.set(tracker)


def reset_cost_tracker(token: Token) -> None:
    _CURRENT_TRACKER.reset(token)


@contextmanager
def ai_check_context(check_id: str):
    token = _CURRENT_AI_CHECK.set(check_id)
    try:
        yield
    finally:
        _CURRENT_AI_CHECK.reset(token)


def current_ai_check_id() -> str | None:
    return _CURRENT_AI_CHECK.get()


@contextmanager
def track_ai_call(check_id: str, model: str, prompt_version: int):
    tracker = _CURRENT_TRACKER.get()
    if tracker is None:
        yield None
        return

    audit = _AICallAudit(
        check_id=check_id,
        model=model,
        prompt_version=prompt_version,
        started_at=perf_counter(),
    )
    token = _CURRENT_AI_CALL.set(audit)
    try:
        yield audit
    finally:
        _CURRENT_AI_CALL.reset(token)
        usage = list(getattr(tracker.job, "ai_usage_json", None) or [])
        usage.append(
            {
                "check_id": audit.check_id,
                "model": audit.model,
                "prompt_version": audit.prompt_version,
                "cost_micros": audit.cost_micros,
                "latency_ms": max(0, round((perf_counter() - audit.started_at) * 1000)),
                "cached": audit.cached,
            }
        )
        tracker.job.ai_usage_json = usage
        tracker.session.commit()


def mark_current_ai_call_cached() -> None:
    audit = _CURRENT_AI_CALL.get()
    if audit is not None:
        audit.cached = True


def cost_block_reason() -> tuple[str, str] | None:
    tracker = _CURRENT_TRACKER.get()
    if tracker is None or not tracker.blocked:
        return None
    if tracker.failure_code == "PRICING_NOT_CONFIGURED":
        return (
            "PRICING_NOT_CONFIGURED",
            "Pricing not configured for the selected Gemini model; this AI check was not run.",
        )
    if tracker.failure_code == "COST_METERING_UNAVAILABLE":
        return (
            "COST_METERING_UNAVAILABLE",
            "Review stopped because paid model usage could not be priced; this check was not run.",
        )
    return (
        "COST_LIMIT_EXCEEDED",
        "Review stopped because the configured per-job cost limit was reached; this check was not run.",
    )


def before_paid_call() -> None:
    tracker = _CURRENT_TRACKER.get()
    try:
        _model_prices()
    except PricingNotConfigured as error:
        if tracker is not None:
            tracker.blocked = True
            tracker.failure_code = "PRICING_NOT_CONFIGURED"
        raise CostMeteringUnavailable(str(error)) from error
    except CostConfigurationError as error:
        if tracker is not None:
            tracker.blocked = True
            tracker.failure_code = "COST_METERING_UNAVAILABLE"
        raise CostMeteringUnavailable(
            "Paid calls are blocked because model pricing is invalid."
        ) from error
    if tracker is not None:
        tracker.before_paid_call()


def record_paid_usage(usage: object) -> None:
    tracker = _CURRENT_TRACKER.get()
    if tracker is not None:
        tracker.record_usage(usage)


def _model_prices(settings: Settings | None = None, model: str | None = None) -> ModelPrices:
    settings = settings or get_settings()
    selected_model = model or current_ai_model(settings)
    if not settings.gemini_model_prices_json.strip():
        raise PricingNotConfigured(
            f"Pricing not configured for {selected_model}."
        )
    try:
        price_table: Any = json.loads(settings.gemini_model_prices_json)
    except json.JSONDecodeError as error:
        raise CostConfigurationError("GEMINI_MODEL_PRICES_JSON must be valid JSON.") from error
    if not isinstance(price_table, dict):
        raise CostConfigurationError("GEMINI_MODEL_PRICES_JSON must map model names to prices.")
    model_price = price_table.get(selected_model)
    if not isinstance(model_price, dict):
        raise PricingNotConfigured(f"Pricing not configured for {selected_model}.")
    try:
        input_price = Decimal(str(model_price["input_usd_per_million_tokens"]))
        output_price = Decimal(str(model_price["output_usd_per_million_tokens"]))
    except (KeyError, InvalidOperation, TypeError) as error:
        raise CostConfigurationError(
            f"Prices for {selected_model} require input and output USD per million tokens."
        ) from error
    if not input_price.is_finite() or not output_price.is_finite() or min(input_price, output_price) < 0:
        raise CostConfigurationError("Configured model prices must be finite and non-negative.")
    return ModelPrices(input_price, output_price)


def estimate_review_cost(
    duration_seconds: float,
    settings: Settings | None = None,
    *,
    review_mode: str = "standard",
    film_scene_count: int = 0,
) -> ReviewCostEstimate:
    settings = settings or get_settings()
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("Video duration must be a positive finite number.")
    if review_mode == "delivery_qc" or getattr(settings, "ai_provider", "gemini") == "local":
        return ReviewCostEstimate(
            estimated_cost_micros=0,
            cost_limit_micros=0,
            estimated_duration_seconds=(
                settings.review_estimate_fixed_seconds
                + math.ceil(
                    duration_seconds / 60
                    * settings.review_estimate_seconds_per_video_minute
                )
            ),
        )
    if review_mode == "film":
        chunk_sizes = film_pass_chunk_sizes(film_scene_count)
        cost_limit_usd = settings.effective_gemini_film_cost_limit_usd
        if not chunk_sizes:
            return ReviewCostEstimate(
                estimated_cost_micros=0,
                cost_limit_micros=int(
                    (Decimal(str(cost_limit_usd)) * Decimal(1_000_000)).to_integral_value(
                        rounding=ROUND_FLOOR
                    )
                ),
                estimated_duration_seconds=(
                    settings.review_estimate_fixed_seconds
                    + math.ceil(
                        duration_seconds / 60
                        * settings.review_estimate_seconds_per_video_minute
                    )
                ),
            )
        prices = _model_prices(settings, model=settings.model_for_review_mode(review_mode))
        image_tokens_per_frame = _image_tokens_per_frame(
            settings.gemini_media_resolution
        )
        input_tokens = sum(
            2 * VIDEO_PROMPT_TOKENS_PER_CALL
            + 2 * chunk_size * FILM_SCENE_PROMPT_TOKENS
            + chunk_size * image_tokens_per_frame
            for chunk_size in chunk_sizes
        )
        output_tokens = 2 * len(chunk_sizes) * VIDEO_OUTPUT_TOKENS_PER_CALL
    else:
        prices = _model_prices(settings, model=settings.model_for_review_mode(review_mode))
        media_resolution = settings.media_resolution_for_duration(duration_seconds)
        video_tokens_per_second = _video_tokens_per_second(media_resolution)
        frame_count = min(MAX_REVIEW_FRAMES, max(1, math.ceil(duration_seconds / 10)))
        input_tokens = (
            VIDEO_REVIEW_CALLS * (
                math.ceil(
                    duration_seconds
                    * settings.gemini_video_fps
                    * video_tokens_per_second
                )
                + VIDEO_PROMPT_TOKENS_PER_CALL
            )
            + frame_count * _image_tokens_per_frame(settings.gemini_media_resolution)
            + VISUAL_PROMPT_TOKENS
        )
        output_tokens = VIDEO_REVIEW_CALLS * VIDEO_OUTPUT_TOKENS_PER_CALL + VISUAL_OUTPUT_TOKENS
    # Budget worst-case billed usage across every configured attempt.
    input_tokens *= 1 + settings.gemini_max_retries
    output_tokens *= 1 + settings.gemini_max_retries
    estimated_cost_micros = int(
        (
            Decimal(input_tokens) * prices.input_usd_per_million_tokens
            + Decimal(output_tokens) * prices.output_usd_per_million_tokens
        ).to_integral_value(rounding=ROUND_CEILING)
    )
    cost_limit_usd = (
        settings.effective_gemini_film_cost_limit_usd
        if review_mode == "film"
        else settings.gemini_job_cost_limit_usd
    )
    cost_limit_micros = int(
        (Decimal(str(cost_limit_usd)) * Decimal(1_000_000)).to_integral_value(
            rounding=ROUND_FLOOR
        )
    )
    estimated_duration_seconds = (
        settings.review_estimate_fixed_seconds
        + math.ceil(duration_seconds / 60 * settings.review_estimate_seconds_per_video_minute)
    )
    return ReviewCostEstimate(
        estimated_cost_micros=estimated_cost_micros,
        cost_limit_micros=cost_limit_micros,
        estimated_duration_seconds=estimated_duration_seconds,
    )


def measured_cost_micros(usage: object, settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    if not isinstance(usage, dict):
        raise CostMeteringUnavailable("Gemini did not return token usage for a paid request.")
    input_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    if (
        not isinstance(input_tokens, int)
        or isinstance(input_tokens, bool)
        or input_tokens < 0
        or not isinstance(output_tokens, int)
        or isinstance(output_tokens, bool)
        or output_tokens < 0
    ):
        raise CostMeteringUnavailable("Gemini returned invalid token usage for a paid request.")
    prices = _model_prices(settings)
    amount = (
        Decimal(input_tokens) * prices.input_usd_per_million_tokens
        + Decimal(output_tokens) * prices.output_usd_per_million_tokens
    )
    return int(amount.to_integral_value(rounding=ROUND_CEILING))
