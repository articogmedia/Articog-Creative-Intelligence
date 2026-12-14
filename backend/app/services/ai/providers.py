from dataclasses import dataclass
from typing import Any, Literal, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field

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


class FindingBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[FindingOutput]


class CreativeAssessmentBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criteria: list[dict[str, Any]]
    stop_hold_flags: list[dict[str, Any]] = Field(default_factory=list)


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
