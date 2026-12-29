from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NoReturn, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import Settings, get_settings
from app.schemas.reviews import Evidence, FindingSeverity


class FindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    severity: FindingSeverity
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=3000)
    suggested_fix: str = Field(min_length=1, max_length=3000)
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence] = Field(min_length=1)
    reference_files: list[str] = Field(default_factory=list, max_length=10)
    human_verification_required: bool = Field(default=False, strict=True)
    speech_language: Literal["telugu", "hindi", "hinglish", "other", "unknown"] | None = None
    verification_status: Literal[
        "not_required",
        "verified",
        "disagreed",
        "incomplete",
    ] = "not_required"
    verification_source: Literal["original", "second_pass"] = "original"


class FindingBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[FindingOutput]


class CreativeAssessmentBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criteria: list[dict[str, Any]]
    stop_hold_flags: list[dict[str, Any]] = Field(default_factory=list)
    policy_risk_flags: list[dict[str, Any]] = Field(default_factory=list)


class AttentionRiskNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: Literal[
        "hook_timing",
        "information_density",
        "repetitive_beats",
        "payoff",
        "share_rewatch",
    ]
    assessment: Literal["attention_risk", "potential_strength", "unclear"]
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(ge=0, allow_inf_nan=False)
    observation: str = Field(min_length=1, max_length=1200)

    @model_validator(mode="after")
    def validate_time_range(self) -> "AttentionRiskNote":
        if self.end_seconds < self.start_seconds:
            raise ValueError("An attention note must end at or after its start.")
        return self


class AttentionRiskBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: list[AttentionRiskNote] = Field(min_length=5, max_length=10)


class YouTubeABCDItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: Literal["attract", "connect", "direct"]
    status: Literal["pass", "fail", "not_verified"]
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    evidence_frame_seconds: float = Field(ge=0, allow_inf_nan=False)
    observation: str = Field(min_length=1, max_length=1200)


class YouTubeABCDResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checks: list[YouTubeABCDItem] = Field(min_length=3, max_length=3)


@dataclass(frozen=True)
class ProviderImage:
    timestamp_seconds: float
    mime_type: Literal["image/jpeg", "image/png"]
    data: bytes


@dataclass(frozen=True)
class ProviderReference:
    label: str
    mime_type: str
    data: bytes | None = None
    text: str | None = None


@dataclass(frozen=True)
class ProviderVideo:
    file_name: str
    file_uri: str
    mime_type: str
    duration_seconds: float | None = None


class AIProviderError(RuntimeError):
    pass


class AIProviderInvalidResponse(AIProviderError):
    pass


class AIProviderTimeout(AIProviderError):
    pass


class AIProviderRateLimited(AIProviderError):
    def __init__(self, retry_after: str | None = None) -> None:
        super().__init__("AI provider rate limit reached.")
        self.retry_after = retry_after


class AIProviderUnavailable(AIProviderError):
    pass


class AIProvider(Protocol):
    async def generate_findings(
        self,
        prompt: str,
        images: Sequence[ProviderImage] = (),
        references: Sequence[ProviderReference] = (),
    ) -> FindingBatch:
        """Return validated findings, or raise a typed provider error."""

    async def generate_creative_assessment(
        self,
        prompt: str,
        video_path: Path,
    ) -> CreativeAssessmentBatch:
        """Return a validated creative assessment for a video."""

    async def upload_video(
        self,
        video_path: Path,
        duration_seconds: float | None = None,
    ) -> ProviderVideo:
        """Make a video available to the provider and return its opaque handle."""

    async def delete_uploaded_video(self, uploaded_video: ProviderVideo) -> None:
        """Delete a previously uploaded provider video."""

    async def generate_creative_assessment_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> CreativeAssessmentBatch:
        """Return a validated creative assessment for an uploaded video."""

    async def generate_full_video_findings_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> FindingBatch:
        """Return findings grounded in the uploaded full video."""

    async def generate_attention_risk_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> AttentionRiskBatch:
        """Return qualitative attention-risk notes for the uploaded full video."""

    async def generate_full_video_findings(
        self,
        prompt: str,
        video_path: Path,
    ) -> FindingBatch:
        """Return findings grounded in the complete video and its audio."""

    async def generate_attention_risk(
        self,
        prompt: str,
        video_path: Path,
    ) -> AttentionRiskBatch:
        """Return qualitative attention-risk notes from the complete video."""

    async def generate_youtube_abcd(
        self,
        prompt: str,
        images: Sequence[ProviderImage] = (),
    ) -> YouTubeABCDResponse:
        """Return schema-validated model-dependent YouTube ABCD observations."""


class LocalAIProviderStub:
    """Local adapter placeholder; local media checks remain available without AI inference."""

    @staticmethod
    def _not_implemented() -> NoReturn:
        raise AIProviderUnavailable(
            "The local AI provider adapter is a documented stub; no AI request was made."
        )

    async def generate_findings(
        self,
        prompt: str,
        images: Sequence[ProviderImage] = (),
        references: Sequence[ProviderReference] = (),
    ) -> FindingBatch:
        del prompt, images, references
        self._not_implemented()

    async def generate_creative_assessment(
        self,
        prompt: str,
        video_path: Path,
    ) -> CreativeAssessmentBatch:
        del prompt, video_path
        self._not_implemented()

    async def upload_video(
        self,
        video_path: Path,
        duration_seconds: float | None = None,
    ) -> ProviderVideo:
        del video_path, duration_seconds
        self._not_implemented()

    async def delete_uploaded_video(self, uploaded_video: ProviderVideo) -> None:
        del uploaded_video
        self._not_implemented()

    async def generate_creative_assessment_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> CreativeAssessmentBatch:
        del prompt, uploaded_video
        self._not_implemented()

    async def generate_full_video_findings_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> FindingBatch:
        del prompt, uploaded_video
        self._not_implemented()

    async def generate_attention_risk_with_video(
        self,
        prompt: str,
        uploaded_video: ProviderVideo,
    ) -> AttentionRiskBatch:
        del prompt, uploaded_video
        self._not_implemented()

    async def generate_full_video_findings(
        self,
        prompt: str,
        video_path: Path,
    ) -> FindingBatch:
        del prompt, video_path
        self._not_implemented()

    async def generate_attention_risk(
        self,
        prompt: str,
        video_path: Path,
    ) -> AttentionRiskBatch:
        del prompt, video_path
        self._not_implemented()

    async def generate_youtube_abcd(
        self,
        prompt: str,
        images: Sequence[ProviderImage] = (),
    ) -> YouTubeABCDResponse:
        del prompt, images
        self._not_implemented()


def get_ai_provider() -> AIProvider:
    settings = get_settings()
    if settings.ai_provider == "gemini":
        from app.services.ai.gemini import GeminiProvider

        return GeminiProvider()
    from app.services.ai.local_provider import LocalAIProvider

    return LocalAIProvider(settings)


def ai_provider_unavailable_reason(
    settings: Settings | None = None,
) -> tuple[str, str] | None:
    settings = settings or get_settings()
    if getattr(settings, "ai_provider", "gemini") == "local":
        if not getattr(settings, "local_ai_base_url", "").strip() or not getattr(
            settings, "local_ai_model", ""
        ).strip():
            return (
                "LOCAL_AI_NOT_CONFIGURED",
                "AI review was not run because LOCAL_AI_BASE_URL and LOCAL_AI_MODEL are required.",
            )
        return None
    if not settings.gemini_api_key:
        return (
            "GEMINI_NOT_CONFIGURED",
            "AI review was not run because Gemini is not configured.",
        )
    return None
