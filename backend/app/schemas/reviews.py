from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class VideoType(StrEnum):
    META_AD = "meta_ad"
    BRAND_FILM = "brand_film"


class AssetCategory(StrEnum):
    MAIN_VIDEO = "main_video"
    APPROVED_SCRIPT = "approved_script"
    PRODUCT_REFERENCE_IMAGES = "product_reference_images"
    CHARACTER_REFERENCE_SHEETS = "character_reference_sheets"
    LOCATION_REFERENCE_SHEETS = "location_reference_sheets"
    BRAND_GUIDELINES = "brand_guidelines"
    OTHER_SUPPORTING_MATERIALS = "other_supporting_materials"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FindingSeverity(StrEnum):
    MUST_FIX = "must_fix"
    SHOULD_FIX = "should_fix"
    CAN_ACCEPT = "can_accept"


class EvidenceClass(StrEnum):
    MEASURED = "A"


class TechnicalCheckStatus(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class ReviewerDecisionValue(StrEnum):
    ACCEPTED = "accepted"
    NEEDS_REVISION = "needs_revision"
    DISMISSED = "dismissed"
    NEEDS_DISCUSSION = "needs_discussion"


class ApiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class ProjectCreateRequest(ApiSchema):
    name: str = Field(min_length=1, max_length=160)
    video_type: VideoType
    objective: str = Field(min_length=1, max_length=500)
    audience: str = Field(min_length=1, max_length=500)
    platform_placement: str = Field(min_length=1, max_length=240)
    territory: str = Field(min_length=1, max_length=120)
    language: str = Field(min_length=1, max_length=120)
    production_stage: str = Field(min_length=1, max_length=40)
    creative_brief: str | None = Field(default=None, max_length=5000)


class ProjectContextUpdate(ApiSchema):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    objective: str | None = Field(default=None, min_length=1, max_length=500)
    audience: str | None = Field(default=None, min_length=1, max_length=500)
    platform_placement: str | None = Field(default=None, min_length=1, max_length=240)
    territory: str | None = Field(default=None, min_length=1, max_length=120)
    language: str | None = Field(default=None, min_length=1, max_length=120)
    production_stage: str | None = Field(default=None, min_length=1, max_length=40)
    creative_brief: str | None = Field(default=None, max_length=5000)


class ProjectRead(ApiSchema):
    id: UUID
    name: str
    video_type: VideoType
    objective: str
    audience: str
    platform_placement: str
    territory: str
    language: str
    production_stage: str
    creative_brief: str | None
    created_at: datetime


class ProjectListItem(ApiSchema):
    id: UUID
    name: str
    video_type: VideoType
    created_at: datetime
    latest_job_id: UUID | None
    latest_job_status: JobStatus | None
    latest_job_has_must_fix: bool
    reference_count: int = Field(ge=0)


class AssetRead(ApiSchema):
    id: UUID
    project_id: UUID
    category: AssetCategory
    original_filename: str
    media_type: str
    size_bytes: int
    version: int
    validated: bool
    created_at: datetime


class SignedAssetUrl(ApiSchema):
    url: str
    expires_at: datetime


class VideoValidationRead(ApiSchema):
    asset_id: UUID
    valid: bool
    duration_seconds: float
    width: int
    height: int
    aspect_ratio: float
    frame_rate: float | None
    video_codec: str
    audio_codec: str | None
    has_audio: bool


class TechnicalCheckRead(ApiSchema):
    check_id: str
    status: TechnicalCheckStatus
    message: str
    measured_values: dict[str, Any]
    error_code: str | None


class ReviewJobCreate(ApiSchema):
    main_asset_id: UUID


class ReviewJobRead(ApiSchema):
    id: UUID
    project_id: UUID
    main_asset_id: UUID
    status: JobStatus
    stage: str
    progress: int = Field(ge=0, le=100)
    retry_count: int
    check_results_json: list[TechnicalCheckRead] = Field(default_factory=list)
    error_code: str | None
    cost_micros: int | None
    cost_currency: str | None
    created_at: datetime
    updated_at: datetime


class Evidence(ApiSchema):
    id: UUID | None = None
    asset_id: UUID | None = None
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    evidence_type: str = Field(min_length=1, max_length=48)
    evidence_class: EvidenceClass = EvidenceClass.MEASURED
    quote_or_observation: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_time_range(self) -> "Evidence":
        if self.end_seconds < self.start_seconds:
            raise ValueError("Evidence end_seconds must be greater than or equal to start_seconds.")
        return self


class FindingRead(ApiSchema):
    id: UUID
    job_id: UUID
    code: str
    category: Literal["technical"]
    severity: FindingSeverity
    title: str
    description: str
    suggested_fix: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence]


class FindingsResponse(ApiSchema):
    job_id: UUID
    findings: list[FindingRead]


class ReviewerDecisionUpdate(ApiSchema):
    decision: ReviewerDecisionValue
    comment: str | None = Field(default=None, max_length=2000)


class ReviewerDecisionRead(ApiSchema):
    finding_id: UUID
    decision: ReviewerDecisionValue
    comment: str | None
    created_at: datetime


class VersionSummary(ApiSchema):
    asset: AssetRead
    job: ReviewJobRead | None
    findings: list[FindingRead]


class VersionComparison(ApiSchema):
    project_id: UUID
    before: VersionSummary
    after: VersionSummary


class ErrorResponse(ApiSchema):
    detail: dict[str, Any] | str
