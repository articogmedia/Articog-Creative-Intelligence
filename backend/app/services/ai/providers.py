from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.reviews import Evidence


class FindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    severity: str = Field(pattern=r"^(critical|high|medium|low|info)$")
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=3000)
    recommendation: str | None = Field(default=None, max_length=3000)
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence] = Field(min_length=1)


class FindingBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[FindingOutput]


class AIProviderError(RuntimeError):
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
    async def generate_findings(self, prompt: str) -> FindingBatch:
        """Return validated findings, or raise a typed provider error."""
