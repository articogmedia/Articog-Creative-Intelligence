from dataclasses import dataclass
from typing import Any, Literal, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
