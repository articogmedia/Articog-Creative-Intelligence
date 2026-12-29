import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.services.ai.costs import (
    CostLimitExceeded,
    CostMeteringUnavailable,
    PricingNotConfigured,
    ReviewJobCostTracker,
    before_paid_call,
    cost_block_reason,
    current_ai_model,
    mark_current_ai_call_cached,
    reset_current_model,
    reset_cost_tracker,
    set_current_model,
    set_cost_tracker,
    track_ai_call,
    estimate_review_cost,
    measured_cost_micros,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        gemini_model="test-model",
        gemini_detailed_model="test-model",
        gemini_model_prices_json=(
            '{"test-model":{"input_usd_per_million_tokens":1,'
            '"output_usd_per_million_tokens":2}}'
        ),
        gemini_job_cost_limit_usd=0.01,
        review_estimate_fixed_seconds=20,
        review_estimate_seconds_per_video_minute=30,
    )


class ReviewCostTests(unittest.TestCase):
    def test_estimate_uses_duration_prices_time_and_configured_limit(self) -> None:
        settings = _settings()
        short = estimate_review_cost(10, settings)
        long = estimate_review_cost(60, settings)

        self.assertGreater(long.estimated_cost_micros, short.estimated_cost_micros)
        self.assertEqual(short.cost_limit_micros, 10_000)
        self.assertEqual(short.estimated_duration_seconds, 25)
        self.assertEqual(long.estimated_duration_seconds, 50)

    def test_estimates_use_mode_specific_model_prices_and_fallback(self) -> None:
        settings = Settings(
            _env_file=None,
            gemini_model="quick-model",
            gemini_detailed_model="detailed-model",
            gemini_model_prices_json=(
                '{"quick-model":{"input_usd_per_million_tokens":1,'
                '"output_usd_per_million_tokens":2},'
                '"detailed-model":{"input_usd_per_million_tokens":10,'
                '"output_usd_per_million_tokens":20}}'
            ),
        )

        quick_scan = estimate_review_cost(10, settings, review_mode="quick_scan")
        detailed = estimate_review_cost(10, settings, review_mode="standard")
        film = estimate_review_cost(
            10,
            settings,
            review_mode="film",
            film_scene_count=1,
        )
        fallback = estimate_review_cost(
            10,
            Settings(
                _env_file=None,
                gemini_model="quick-model",
                gemini_model_prices_json=(
                    '{"quick-model":{"input_usd_per_million_tokens":1,'
                    '"output_usd_per_million_tokens":2}}'
                ),
            ),
            review_mode="film",
            film_scene_count=1,
        )

        self.assertGreater(detailed.estimated_cost_micros, quick_scan.estimated_cost_micros)
        self.assertGreater(film.estimated_cost_micros, fallback.estimated_cost_micros)

    def test_estimate_accounts_for_video_detail_fps_and_retries(self) -> None:
        prices = (
            '{"estimate-model":{"input_usd_per_million_tokens":1,'
            '"output_usd_per_million_tokens":1}}'
        )
        low_detail = Settings(
            _env_file=None,
            gemini_model="estimate-model",
            gemini_model_prices_json=prices,
            gemini_video_fps=1,
            gemini_media_resolution="MEDIA_RESOLUTION_LOW",
            gemini_short_ad_media_resolution="MEDIA_RESOLUTION_LOW",
            gemini_max_retries=0,
            gemini_job_cost_limit_usd=1,
        )
        higher_detail = low_detail.model_copy(
            update={
                "gemini_short_ad_media_resolution": "MEDIA_RESOLUTION_HIGH",
            }
        )
        higher_fps = low_detail.model_copy(
            update={"gemini_video_fps": 2},
        )
        retries = low_detail.model_copy(update={"gemini_max_retries": 2})

        low_estimate = estimate_review_cost(20, low_detail)
        detail_estimate = estimate_review_cost(20, higher_detail)
        fps_estimate = estimate_review_cost(20, higher_fps)
        retry_estimate = estimate_review_cost(20, retries)

        self.assertGreater(detail_estimate.estimated_cost_micros, low_estimate.estimated_cost_micros)
        self.assertGreater(fps_estimate.estimated_cost_micros, low_estimate.estimated_cost_micros)
        self.assertEqual(
            retry_estimate.estimated_cost_micros,
            low_estimate.estimated_cost_micros * 3,
        )
        self.assertEqual(retry_estimate.cost_limit_micros, low_estimate.cost_limit_micros)

    def test_film_estimate_uses_scene_chunks_and_film_limit(self) -> None:
        settings = Settings(
            _env_file=None,
            gemini_model="quick-model",
            gemini_detailed_model="detailed-model",
            gemini_model_prices_json=(
                '{"detailed-model":{"input_usd_per_million_tokens":1,'
                '"output_usd_per_million_tokens":1}}'
            ),
            gemini_job_cost_limit_usd=2,
            gemini_film_cost_limit_usd=0.5,
        )

        one_scene = estimate_review_cost(7200, settings, review_mode="film", film_scene_count=1)
        ten_scenes = estimate_review_cost(7200, settings, review_mode="film", film_scene_count=10)
        no_scenes = estimate_review_cost(7200, settings, review_mode="film", film_scene_count=0)

        self.assertEqual(one_scene.cost_limit_micros, 500_000)
        self.assertEqual(ten_scenes.cost_limit_micros, 500_000)
        self.assertGreater(ten_scenes.estimated_cost_micros, one_scene.estimated_cost_micros)
        self.assertEqual(no_scenes.estimated_cost_micros, 0)
        self.assertEqual(no_scenes.cost_limit_micros, 500_000)

    def test_empty_film_limit_falls_back_to_short_video_limit_without_dotenv(self) -> None:
        settings = Settings(
            _env_file=None,
            gemini_job_cost_limit_usd=1.25,
            gemini_film_cost_limit_usd="",
        )

        self.assertEqual(settings.effective_gemini_film_cost_limit_usd, 1.25)

    def test_usage_is_metered_and_blocks_paid_calls_after_limit(self) -> None:
        settings = _settings()
        job = SimpleNamespace(id="job-id", cost_micros=0, cost_currency=None)
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=5)

        with patch("app.services.ai.costs.get_settings", return_value=settings):
            tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
            self.assertEqual(job.cost_micros, 3)
            tracker.before_paid_call()
            with self.assertRaises(CostLimitExceeded):
                tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
            with self.assertRaises(CostLimitExceeded):
                tracker.before_paid_call()

        self.assertEqual(job.cost_micros, 6)
        self.assertEqual(job.cost_currency, "USD")
        self.assertEqual(session.commit.call_count, 2)

    def test_invalid_missing_model_price_is_not_silently_zero(self) -> None:
        settings = _settings()
        settings.gemini_model_prices_json = ""
        with patch("app.services.ai.costs.get_settings", return_value=settings):
            with self.assertRaisesRegex(PricingNotConfigured, "Pricing not configured"):
                estimate_review_cost(10, settings)
            with self.assertRaisesRegex(PricingNotConfigured, "Pricing not configured"):
                measured_cost_micros({"promptTokenCount": 10, "candidatesTokenCount": 10})

    def test_missing_prices_block_paid_calls_and_explain_unpriced_checks(self) -> None:
        settings = Settings(_env_file=None, gemini_model_prices_json="")
        job = SimpleNamespace(id="job-id", cost_micros=0, cost_currency=None)
        tracker = ReviewJobCostTracker(Mock(), job, limit_micros=0)
        tracker_token = set_cost_tracker(tracker)

        try:
            with patch("app.services.ai.costs.get_settings", return_value=settings):
                reason = cost_block_reason()
                self.assertIsNotNone(reason)
                self.assertEqual(reason[0], "PRICING_NOT_CONFIGURED")
                self.assertIn("pricing not configured", reason[1].lower())
                with self.assertRaisesRegex(
                    CostMeteringUnavailable,
                    "Pricing not configured",
                ):
                    before_paid_call()
        finally:
            reset_cost_tracker(tracker_token)

        with patch("app.services.ai.costs.get_settings", return_value=settings):
            with self.assertRaisesRegex(CostMeteringUnavailable, "Pricing not configured"):
                before_paid_call()

    def test_tracker_blocks_calls_when_usage_cannot_be_priced(self) -> None:
        settings = _settings()
        settings.gemini_model_prices_json = "{}"
        job = SimpleNamespace(id="job-id", cost_micros=0, cost_currency=None)
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=10)

        with patch("app.services.ai.costs.get_settings", return_value=settings):
            with self.assertRaises(CostMeteringUnavailable):
                tracker.record_usage({"promptTokenCount": 10, "candidatesTokenCount": 10})
            with self.assertRaises(CostMeteringUnavailable):
                tracker.before_paid_call()

        self.assertEqual(tracker.failure_code, "PRICING_NOT_CONFIGURED")
        session.commit.assert_not_called()

    def test_tracker_starts_blocked_when_existing_job_cost_is_at_limit(self) -> None:
        job = SimpleNamespace(id="job-id", cost_micros=10, cost_currency="USD")
        tracker = ReviewJobCostTracker(Mock(), job, limit_micros=10)

        with self.assertRaises(CostLimitExceeded):
            tracker.before_paid_call()

        self.assertEqual(tracker.failure_code, "COST_LIMIT_EXCEEDED")

    def test_tracker_logs_per_call_cost_and_zero_cost_cache_hits(self) -> None:
        settings = _settings()
        job = SimpleNamespace(
            id="job-id",
            cost_micros=0,
            cost_currency=None,
            ai_usage_json=[],
        )
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=100)
        tracker_token = set_cost_tracker(tracker)

        try:
            with patch("app.services.ai.costs.get_settings", return_value=settings):
                with track_ai_call("visual_characters", "test-model", 3):
                    tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
                with track_ai_call("creative_effectiveness", "test-model", 2):
                    mark_current_ai_call_cached()
        finally:
            reset_cost_tracker(tracker_token)

        self.assertEqual(len(job.ai_usage_json), 2)
        self.assertEqual(
            {key: value for key, value in job.ai_usage_json[0].items() if key != "latency_ms"},
            {
                "check_id": "visual_characters",
                "model": "test-model",
                "prompt_version": 3,
                "cost_micros": 3,
                "cached": False,
            },
        )
        self.assertGreaterEqual(job.ai_usage_json[0]["latency_ms"], 0)
        self.assertEqual(
            {key: value for key, value in job.ai_usage_json[1].items() if key != "latency_ms"},
            {
                "check_id": "creative_effectiveness",
                "model": "test-model",
                "prompt_version": 2,
                "cost_micros": 0,
                "cached": True,
            },
        )
        self.assertEqual(job.cost_micros, 3)

    def test_metering_and_saved_usage_use_the_active_model(self) -> None:
        settings = Settings(
            _env_file=None,
            gemini_model="quick-model",
            gemini_detailed_model="detailed-model",
            gemini_model_prices_json=(
                '{"quick-model":{"input_usd_per_million_tokens":1,'
                '"output_usd_per_million_tokens":2},'
                '"detailed-model":{"input_usd_per_million_tokens":10,'
                '"output_usd_per_million_tokens":20}}'
            ),
        )
        job = SimpleNamespace(
            id="job-id",
            cost_micros=0,
            cost_currency=None,
            ai_usage_json=[],
        )
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=100_000)
        tracker_token = set_cost_tracker(tracker)
        model_token = set_current_model(settings.model_for_review_mode("standard"))

        try:
            with patch("app.services.ai.costs.get_settings", return_value=settings):
                with track_ai_call("detailed_check", current_ai_model(settings), 1):
                    tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
        finally:
            reset_current_model(model_token)
            reset_cost_tracker(tracker_token)

        self.assertEqual(job.ai_usage_json[0]["model"], "detailed-model")
        self.assertEqual(job.cost_micros, 30)


if __name__ == "__main__":
    unittest.main()
