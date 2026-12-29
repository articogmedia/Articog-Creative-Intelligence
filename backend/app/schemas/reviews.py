from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class VideoType(StrEnum):
    META_AD = "meta_ad"
    ORGANIC_REEL = "organic_reel"
    UGC_AD = "ugc_ad"
    YOUTUBE_AD = "youtube_ad"
    PRODUCT_DEMO = "product_demo"
    BRAND_FILM = "brand_film"
    TRAILER = "trailer"
    D2C_PRODUCT_COMMERCIAL = "d2c_product_commercial"
    CORPORATE_B2B_FILM = "corporate_b2b_film"
    EDUCATION_TRAINING = "education_training"
    DOCUMENTARY_TESTIMONIAL = "documentary_testimonial"
    VERTICAL_EPISODIC_FICTION = "vertical_episodic_fiction"
    RECRUITMENT_REAL_ESTATE = "recruitment_real_estate"
    FEATURE_FILM = "feature_film"


class AssetCategory(StrEnum):
    MAIN_VIDEO = "main_video"
    REFERENCE_MASTER = "reference_master"
    APPROVED_SCRIPT = "approved_script"
    STORYBOARD_IMAGES = "storyboard_images"
    SERIES_BIBLE = "series_bible"
    EDITORIAL_TIMELINE = "editorial_timeline"
    PRODUCT_REFERENCE_IMAGES = "product_reference_images"
    CHARACTER_REFERENCE_SHEETS = "character_reference_sheets"
    LOCATION_REFERENCE_SHEETS = "location_reference_sheets"
    BRAND_GUIDELINES = "brand_guidelines"
    OTHER_SUPPORTING_MATERIALS = "other_supporting_materials"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    INCOMPLETE = "incomplete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FindingSeverity(StrEnum):
    MUST_FIX = "must_fix"
    SHOULD_FIX = "should_fix"
    CAN_ACCEPT = "can_accept"


class EvidenceClass(StrEnum):
    MEASURED = "A"
    MODEL_OBSERVATION = "B"
    SUBJECTIVE_RUBRIC = "C"
    VALIDATED_PREDICTION = "D"
    HYPOTHESIS = "E"


class TechnicalCheckStatus(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class TechnicalStatus(StrEnum):
    PASS = "pass"
    CONDITIONAL = "conditional"
    FAIL = "fail"
    INCOMPLETE = "incomplete"


class AudienceRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    NOT_ASSESSED = "not_assessed"


class ReviewerDecisionValue(StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    INTENTIONAL = "intentional"
    NEEDS_REVISION = "needs_revision"
    DISMISSED = "dismissed"
    NEEDS_DISCUSSION = "needs_discussion"


class FindingReviewStatus(StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    INTENTIONAL = "intentional"


class UserRole(StrEnum):
    ADMIN = "admin"
    PRODUCER = "producer"
    CREATIVE_DIRECTOR = "creative_director"
    EDITOR = "editor"
    MARKETER = "marketer"
    QC_LEAD = "qc_lead"
    LEGAL_REVIEWER = "legal_reviewer"
    CLIENT = "client"


class FilmSceneDecision(StrEnum):
    KEEP = "keep"
    DISCUSS = "discuss"
    FIX = "fix"


class RightsCheckStatus(StrEnum):
    NOT_CHECKED = "not_checked"
    CONFIRMED = "confirmed"
    NOT_APPLICABLE = "not_applicable"
    FAILED = "failed"


class AIGeneratedContentStatus(StrEnum):
    NOT_CHECKED = "not_checked"
    NONE = "none"
    PRESENT = "present"


class AIGeneratedComponent(StrEnum):
    PERSON = "person"
    VOICE = "voice"
    PLACE = "place"
    PRODUCT = "product"
    EVENT = "event"


class ApiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class FilmProcessingConsentRequest(ApiSchema):
    footage_destination: str = Field(min_length=1, max_length=500)
    retention_period: str = Field(min_length=1, max_length=240)
    authorized_viewers: list[str] = Field(min_length=1, max_length=100)
    written_consent: str = Field(min_length=1, max_length=2000)


class FilmEvidenceFrame(ApiSchema):
    source_time_seconds: float = Field(ge=0)
    reference: str = Field(min_length=1, max_length=500)
    note: str | None = Field(default=None, max_length=1000)


class FilmSceneUpsert(ApiSchema):
    story_order: int = Field(ge=0)
    story_time: str | None = Field(default=None, max_length=120)
    screen_time_start_seconds: float | None = Field(default=None, ge=0)
    screen_time_end_seconds: float | None = Field(default=None, ge=0)
    source_pts_start_seconds: float | None = Field(default=None, ge=0)
    source_pts_end_seconds: float | None = Field(default=None, ge=0)
    source_timecode_start: str | None = Field(default=None, max_length=32)
    source_timecode_end: str | None = Field(default=None, max_length=32)
    frame_rate: float | None = Field(default=None, gt=0, le=240)
    source_take: str | None = Field(default=None, max_length=160)
    shot_ids: list[str] = Field(default_factory=list, max_length=500)
    characters: list[str] = Field(default_factory=list, max_length=100)
    costume: list[str] = Field(default_factory=list, max_length=100)
    props: list[str] = Field(default_factory=list, max_length=100)
    injuries: list[str] = Field(default_factory=list, max_length=100)
    location: str | None = Field(default=None, max_length=240)
    time_of_day: str | None = Field(default=None, max_length=120)
    weather: str | None = Field(default=None, max_length=120)
    screen_direction: str | None = Field(default=None, max_length=240)
    action_state: dict[str, str] = Field(default_factory=dict, max_length=100)
    narrative_knowledge: list[str] = Field(default_factory=list, max_length=100)
    reference_ids: list[str] = Field(default_factory=list, max_length=100)
    evidence_frames: list[FilmEvidenceFrame] = Field(default_factory=list, max_length=100)
    approved_exceptions: list[str] = Field(default_factory=list, max_length=100)
    continuity_start: dict[str, str] = Field(default_factory=dict, max_length=100)
    continuity_end: dict[str, str] = Field(default_factory=dict, max_length=100)
    summary: str = Field(default="", max_length=5000)
    timecode_mode: Literal["drop_frame", "non_drop_frame"] = "non_drop_frame"
    decision: FilmSceneDecision = FilmSceneDecision.DISCUSS

    @model_validator(mode="after")
    def validate_screen_time_range(self) -> "FilmSceneUpsert":
        if (
            self.screen_time_start_seconds is not None
            and self.screen_time_end_seconds is not None
            and self.screen_time_end_seconds < self.screen_time_start_seconds
        ):
            raise ValueError("Screen-time end must not precede screen-time start.")
        if (
            self.source_pts_start_seconds is not None
            and self.source_pts_end_seconds is not None
            and self.source_pts_end_seconds < self.source_pts_start_seconds
        ):
            raise ValueError("Source PTS end must not precede source PTS start.")
        return self


class FilmSceneRead(FilmSceneUpsert):
    scene_id: str
    content_hash: str
    intentional_reason: str | None = None
    updated_at: datetime


class FilmScreenplayScene(ApiSchema):
    scene_id: str
    heading: str
    location: str
    props: list[str]
    costume: list[str]


class FilmScreenplayParseResponse(ApiSchema):
    extraction_method: Literal["deterministic_text_mentions"]
    scenes: list[FilmScreenplayScene]


class FilmTakeObservations(ApiSchema):
    props: list[str] | None = Field(default=None, max_length=100)
    hair: str | None = Field(default=None, max_length=500)
    costume: list[str] | None = Field(default=None, max_length=100)
    eye_line: str | None = Field(default=None, max_length=500)
    screen_direction: str | None = Field(default=None, max_length=500)
    dialogue: str | None = Field(default=None, max_length=4000)


class FilmTakeRead(ApiSchema):
    asset_id: UUID
    scene_id: str
    take_number: int = Field(ge=1)
    original_filename: str
    observations: FilmTakeObservations
    created_at: datetime


class FilmTakeDifference(ApiSchema):
    field: Literal["props", "hair", "costume", "eye_line", "screen_direction", "dialogue"]
    previous_take_number: int | None
    take_number: int = Field(ge=1)
    previous_value: str
    current_value: str
    status: TechnicalCheckStatus
    needs_visual_review: bool
    decision: Literal["discuss", "fix"] = "discuss"


class FilmTakeCheck(ApiSchema):
    field: Literal["props", "hair", "costume", "eye_line", "screen_direction", "dialogue"]
    status: TechnicalCheckStatus
    message: str


class FilmTakeVisualAssessment(ApiSchema):
    field: Literal["props", "hair", "costume", "eye_line", "screen_direction"]
    decision: Literal["consistent", "difference"]
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_note_for_difference(self) -> "FilmTakeVisualAssessment":
        if self.decision == "difference" and (
            self.note is None or not self.note.strip()
        ):
            raise ValueError("A note is required to record a visual difference.")
        if self.note is not None:
            self.note = self.note.strip() or None
        return self


class FilmTakeVisualReviewUpdate(ApiSchema):
    previous_take_number: int | None = Field(default=None, ge=1)
    assessments: list[FilmTakeVisualAssessment] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def require_each_visual_field_once(self) -> "FilmTakeVisualReviewUpdate":
        expected = {"props", "hair", "costume", "eye_line", "screen_direction"}
        fields = [assessment.field for assessment in self.assessments]
        if len(set(fields)) != len(fields) or set(fields) != expected:
            raise ValueError("Assess all five visual continuity fields exactly once.")
        return self


class FilmTakeVisualReviewRead(FilmTakeVisualReviewUpdate):
    take_number: int = Field(ge=1)
    reviewer_id: str
    reviewer_name: str
    reviewed_at: datetime


class FilmCutReviewAssessment(ApiSchema):
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    decision: Literal["no_issue", "continuity_issue"]
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_note_for_continuity_issue(self) -> "FilmCutReviewAssessment":
        if self.decision == "continuity_issue" and (
            self.note is None or not self.note.strip()
        ):
            raise ValueError("A note is required to record a cut-continuity issue.")
        if self.note is not None:
            self.note = self.note.strip() or None
        return self


class FilmMasterSyncVerificationUpdate(ApiSchema):
    verified: bool = Field(strict=True)
    note: str | None = Field(default=None, max_length=2000)
    cut_reviews: list[FilmCutReviewAssessment] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def require_note_when_verified(self) -> "FilmMasterSyncVerificationUpdate":
        if self.verified and (self.note is None or not self.note.strip()):
            raise ValueError("A reviewer note is required to verify synchronization.")
        if self.note is not None:
            self.note = self.note.strip() or None
        return self


class FilmDailyFootageRead(ApiSchema):
    scene_id: str
    takes: list[FilmTakeRead]
    differences: list[FilmTakeDifference]
    checks: list[FilmTakeCheck]
    visual_reviews: list[FilmTakeVisualReviewRead] = Field(default_factory=list)


class FilmSceneDecisionUpdate(ApiSchema):
    decision: FilmSceneDecision
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_reason_for_keep(self) -> "FilmSceneDecisionUpdate":
        if self.decision == FilmSceneDecision.KEEP and (
            self.reason is None or not self.reason.strip()
        ):
            raise ValueError("A director's reason is required to mark a scene Keep.")
        if self.reason is not None:
            self.reason = self.reason.strip()
        return self


class FilmConsentRead(ApiSchema):
    project_id: UUID
    footage_destination: str
    retention_period: str
    authorized_viewers: list[str]
    written_consent: str
    approved_by: str
    approved_at: datetime


class FilmContinuityConflict(ApiSchema):
    continuity_key: str
    previous_scene_id: str
    current_scene_id: str
    previous_end_state: str
    current_start_state: str
    evidence_frames: list[FilmEvidenceFrame]
    status: Literal["needs_discussion"] = "needs_discussion"


class FilmSceneSplitRequest(ApiSchema):
    source_format: Literal["edl", "otio", "timecode_mapping"]
    source_text: str = Field(min_length=1, max_length=1_048_576)
    frame_rate: float | None = Field(default=None, gt=0, le=240)
    timecode_mode: Literal["drop_frame", "non_drop_frame"] = "non_drop_frame"


class FilmSceneSplitSegment(ApiSchema):
    scene_id: str
    timeline_order: int = Field(ge=0)
    screen_time_start_seconds: float = Field(ge=0)
    screen_time_end_seconds: float = Field(ge=0)
    source_pts_start_seconds: float = Field(ge=0)
    source_pts_end_seconds: float = Field(ge=0)
    source_timecode_start: str | None
    source_timecode_end: str | None
    frame_rate: float = Field(gt=0, le=240)
    timecode_mode: Literal["drop_frame", "non_drop_frame"]


class FilmSceneSplitResponse(ApiSchema):
    project_id: UUID
    source_format: Literal["edl", "otio", "timecode_mapping"]
    story_order_assigned: Literal[False] = False
    message: str
    segments: list[FilmSceneSplitSegment]


class LabelRightsChecklistData(ApiSchema):
    ai_generated_content: AIGeneratedContentStatus = AIGeneratedContentStatus.NOT_CHECKED
    ai_generated_components: list[AIGeneratedComponent] = Field(default_factory=list)
    india_asci_label: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    india_it_rules_declaration: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    new_york_ai_people_disclosure: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    california_ai_performer_disclosure: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    us_ftc_ai_testimonial: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    music_license: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    footage_license: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    trademark_permission: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    voice_consent: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    likeness_consent: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    stock_license: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    model_generated_asset_rights: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    approved_claim_evidence: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    platform_territory_limits: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED
    client_sign_off: RightsCheckStatus = RightsCheckStatus.NOT_CHECKED

    @model_validator(mode="after")
    def validate_ai_components(self) -> "LabelRightsChecklistData":
        if self.ai_generated_content == AIGeneratedContentStatus.PRESENT and not self.ai_generated_components:
            raise ValueError("Select the AI-generated component types.")
        if self.ai_generated_content != AIGeneratedContentStatus.PRESENT and self.ai_generated_components:
            raise ValueError("AI-generated component types require a present AI-generated content selection.")
        return self


class AILabelGuidanceStatus(StrEnum):
    LIKELY_NEEDED = "likely_needed"
    CHECK_NEEDED = "check_needed"
    NOT_INDICATED = "not_indicated"


AILabelGuidanceRuleId = Literal[
    "india_asci",
    "india_it_rules",
    "new_york_ai_person",
    "california_ai_performer",
    "us_ftc_testimonial",
]


class AILabelGuidanceItem(ApiSchema):
    rule_id: AILabelGuidanceRuleId
    label: str
    status: AILabelGuidanceStatus
    reason: str
    note: str | None = None


class LabelRightsChecklistRead(ApiSchema):
    project_id: UUID
    checklist: LabelRightsChecklistData
    complete: bool
    guidance: list[AILabelGuidanceItem] = Field(default_factory=list)


class OutcomeCsvImportRequest(ApiSchema):
    asset_id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    csv_text: str = Field(min_length=1, max_length=1_048_576)
    consent: bool = Field(strict=True)
    platform_account: str | None = Field(default=None, max_length=240)
    observation_horizon: str | None = Field(default=None, max_length=120)


class OutcomeRecordRead(ApiSchema):
    id: UUID
    project_id: UUID
    asset_id: UUID | None
    creative_version_hash: str
    platform_account: str
    goal: str
    metric_definition: str
    observation_horizon: str
    spend: str
    audience: str
    placements: str
    consent: bool
    client_id: str
    media_hash: str
    version: int
    metric_name: str
    metric_value: dict[str, Any]
    pre_release_findings: list[dict[str, Any]] = Field(default_factory=list)
    observed_at: datetime


class OutcomeCsvImportResponse(ApiSchema):
    imported_count: int
    records: list[OutcomeRecordRead]


class OutcomePredictionStatus(ApiSchema):
    posted_videos_with_outcomes: int
    required_posted_videos: int = 100
    prediction_available: bool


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
    retention_days: int = Field(default=30, ge=1, le=3650)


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
    retention_days: int = Field(ge=1, le=3650)
    created_at: datetime


class ProjectListItem(ApiSchema):
    id: UUID
    name: str
    video_type: VideoType
    created_at: datetime
    latest_job_id: UUID | None
    latest_job_status: JobStatus | None
    latest_job_review_mode: Literal["standard", "quick_scan", "delivery_qc", "film"] | None = None
    latest_job_technical_status: TechnicalStatus = TechnicalStatus.INCOMPLETE
    latest_job_delivery_qc_state: Literal["pass", "fail", "incomplete"] | None = None
    latest_job_has_must_fix: bool
    latest_job_must_fix_count: int | None = Field(ge=0)
    latest_job_ready_for_review: bool
    latest_job_check_statuses: dict[str, TechnicalCheckStatus] = Field(default_factory=dict)
    latest_job_creative_coverage: float | None = Field(default=None, ge=0, le=100)
    latest_job_creative_score_available: bool = False
    latest_job_creative_has_stop_hold: bool = False
    latest_job_not_verified_checks: list[str] = Field(default_factory=list)
    latest_job_label_rights_complete: bool = False
    latest_job_label_rights_failed: bool = False
    reference_count: int = Field(ge=0)


class ProjectSummaryRead(ApiSchema):
    total_reviews: int = Field(ge=0)
    fix_first: int = Field(ge=0)
    in_progress: int = Field(ge=0)
    failed: int = Field(ge=0)
    ready_for_review: int = Field(ge=0)
    must_fix_findings: int = Field(ge=0)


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
    deleted_at: datetime | None = None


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
    review_mode: Literal["standard", "quick_scan", "delivery_qc", "film"] = "standard"
    delivery_profile_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    reference_master_asset_id: UUID | None = None


class ReviewEstimateRead(ApiSchema):
    estimated_cost_micros: int = Field(ge=0)
    cost_limit_micros: int = Field(ge=0)
    estimated_duration_seconds: int = Field(ge=0)
    cost_currency: str = Field(pattern=r"^[A-Z]{3}$")


class AIUsageRead(ApiSchema):
    check_id: str
    model: str
    prompt_version: int = Field(ge=1)
    cost_micros: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    cached: bool


class CreativeDirectorCriterionMark(ApiSchema):
    criterion_id: Literal["emotion", "craft"]
    rating: int | None = Field(default=None, ge=0, le=4, strict=True)
    not_applicable: bool = False
    reason: str | None = Field(default=None, max_length=1000)
    suggested_fix: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_mark(self) -> "CreativeDirectorCriterionMark":
        if self.not_applicable:
            if self.rating is not None or not self.reason or not self.reason.strip():
                raise ValueError("A reason is required when a criterion is marked not applicable.")
            self.reason = self.reason.strip()
            if self.suggested_fix is not None:
                raise ValueError("A suggested fix is not allowed when a criterion is not applicable.")
        elif self.reason is not None:
            raise ValueError("A reason is only allowed when a criterion is marked not applicable.")
        elif self.rating is not None and (
            self.suggested_fix is None or not self.suggested_fix.strip()
        ):
            raise ValueError("A suggested fix is required with a creative-director rating.")
        if self.suggested_fix is not None:
            self.suggested_fix = self.suggested_fix.strip()
        return self


class CreativeDirectorAssessmentUpdate(ApiSchema):
    criteria: list[CreativeDirectorCriterionMark] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def require_unique_criteria(self) -> "CreativeDirectorAssessmentUpdate":
        criterion_ids = [criterion.criterion_id for criterion in self.criteria]
        if len(criterion_ids) != len(set(criterion_ids)):
            raise ValueError("Each creative-director criterion may only be submitted once.")
        return self


class ReviewJobRead(ApiSchema):
    id: UUID
    project_id: UUID
    main_asset_id: UUID
    status: JobStatus
    review_mode: Literal["standard", "quick_scan", "delivery_qc", "film"] = "standard"
    technical_status: TechnicalStatus = TechnicalStatus.INCOMPLETE
    audience_risk: AudienceRisk = AudienceRisk.NOT_ASSESSED
    delivery_profile_id: str | None = None
    delivery_profile_json: dict[str, Any] | None = None
    delivery_qc_state: Literal["pass", "fail", "incomplete"] | None = None
    reference_master_asset_id: UUID | None = None
    stage: str
    progress: int = Field(ge=0, le=100)
    retry_count: int
    rubric_version: int = Field(ge=1)
    check_results_json: list[TechnicalCheckRead] = Field(default_factory=list)
    ai_usage_json: list[AIUsageRead] = Field(default_factory=list)
    error_code: str | None
    cost_micros: int | None
    cost_currency: str | None
    estimated_cost_micros: int | None
    estimated_duration_seconds: int | None
    cost_limit_micros: int | None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def derive_delivery_qc_state(self) -> "ReviewJobRead":
        if self.review_mode != "delivery_qc":
            self.delivery_qc_state = None
        elif self.technical_status == TechnicalStatus.PASS:
            self.delivery_qc_state = "pass"
        elif self.technical_status == TechnicalStatus.FAIL:
            self.delivery_qc_state = "fail"
        else:
            self.delivery_qc_state = "incomplete"
        return self


class AuditLogRead(ApiSchema):
    id: UUID
    actor_user_id: str | None
    actor_email: str
    action: str
    entity_type: str
    entity_id: str | None
    details_json: dict[str, Any]
    created_at: datetime


class AuditLogListRead(ApiSchema):
    events: list[AuditLogRead] = Field(default_factory=list)


class ReviewApprovalRead(ApiSchema):
    project_id: UUID
    job_id: UUID
    asset_id: UUID
    asset_version: int = Field(ge=1)
    reviewer_id: str
    reviewer_name: str | None = None
    reviewer_email: str | None = None
    approved_at: datetime


class AuthLoginRequest(ApiSchema):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=1, max_length=1024)


class AuthUserRead(ApiSchema):
    id: str
    email: str
    display_name: str
    workspace_id: str
    role: str


class AuthLoginRead(ApiSchema):
    user: AuthUserRead


class ProjectRetentionUpdate(ApiSchema):
    retention_days: int = Field(ge=1, le=3650)


class ManualProjectAssetDeletionRequest(ApiSchema):
    confirmation: str = Field(min_length=1, max_length=160)


class AssetDeletionLogRead(ApiSchema):
    asset_id: str
    asset_category: AssetCategory
    uploaded_at: datetime
    deleted_at: datetime
    retention_days: int = Field(ge=1, le=3650)
    reason: str
    deleted_by_user_id: str | None


class AssetDeletionLogListRead(ApiSchema):
    project_id: UUID
    deletions: list[AssetDeletionLogRead] = Field(default_factory=list)


class ManualProjectAssetDeletionRead(ApiSchema):
    project_id: UUID
    deleted_count: int = Field(ge=0)


class Evidence(ApiSchema):
    id: UUID | None = None
    asset_id: UUID | None = None
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    evidence_type: str = Field(min_length=1, max_length=48)
    evidence_class: EvidenceClass = EvidenceClass.MEASURED
    quote_or_observation: str = Field(min_length=1, max_length=2000)
    reviewer: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def validate_time_range(self) -> "Evidence":
        if self.end_seconds < self.start_seconds:
            raise ValueError("Evidence end_seconds must be greater than or equal to start_seconds.")
        return self


class ReviewerAssessment(ApiSchema):
    reviewer: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=100)
    severity: FindingSeverity
    confidence: float = Field(ge=0, le=1)
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1)
    suggested_fix: str = Field(min_length=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    verification_source: Literal["original", "second_pass"] = "original"


class FindingRead(ApiSchema):
    id: UUID
    job_id: UUID
    comparison_key: str = Field(min_length=1, max_length=64)
    review_status: FindingReviewStatus = FindingReviewStatus.OPEN
    human_decision: ReviewerDecisionValue | None = None
    review_comment: str | None = None
    reviewer_id: str | None = None
    reviewer_name: str | None = None
    reviewer_email: str | None = None
    code: str
    category: Literal["technical", "visual", "review"]
    severity: FindingSeverity
    title: str
    description: str
    suggested_fix: str = Field(min_length=1)
    ai_generated_shot: bool = False
    regeneration_prompt: str | None = Field(default=None, max_length=4000)
    confidence: float = Field(ge=0, le=1)
    evidence_coverage_count: int = Field(ge=0)
    version_comparison: Literal["resolved", "remaining", "new", "intentional"] | None = None
    rubric_version: int = Field(ge=1)
    human_verification_required: bool = False
    speech_language: Literal["telugu", "hindi", "hinglish", "other", "unknown"] | None = None
    merged_sources: list[str] = Field(default_factory=list)
    reviewer_assessments: list[ReviewerAssessment] = Field(default_factory=list)
    verification_status: Literal[
        "not_required",
        "verified",
        "disagreed",
        "incomplete",
    ] = "not_required"
    verification_source: Literal["original", "second_pass"] = "original"
    evidence: list[Evidence]


class LanguageTextCorrection(ApiSchema):
    index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=1200)

    @model_validator(mode="after")
    def normalize_text(self) -> "LanguageTextCorrection":
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("Corrected text cannot be blank.")
        return self


class LanguageVerificationUpdate(ApiSchema):
    check_id: Literal["speech_transcription", "on_screen_text"] | None = None
    finding_id: UUID | None = None
    corrections: list[LanguageTextCorrection] = Field(default_factory=list, max_length=500)
    correction_text: str | None = Field(default=None, max_length=3000)

    @model_validator(mode="after")
    def validate_target_and_correction(self) -> "LanguageVerificationUpdate":
        if self.check_id is None and self.finding_id is None:
            raise ValueError("A transcript/OCR check or finding must be selected.")
        if self.correction_text is not None:
            self.correction_text = self.correction_text.strip()
            if not self.correction_text:
                self.correction_text = None
        if self.finding_id is None and self.correction_text is not None:
            raise ValueError("correction_text is only valid for a finding.")
        if self.finding_id is not None and not self.corrections and self.correction_text is not None:
            return self
        if self.finding_id is not None and self.corrections:
            raise ValueError("Check-item corrections cannot be mixed with a finding correction.")
        if self.check_id is None and self.corrections:
            raise ValueError("Corrections require a transcript or OCR check.")
        if self.finding_id is not None and self.correction_text is None:
            return self
        return self


class FindingRegenerationUpdate(ApiSchema):
    ai_generated_shot: bool = Field(strict=True)
    regeneration_prompt: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_prompt_visibility(self) -> "FindingRegenerationUpdate":
        if self.regeneration_prompt is not None:
            self.regeneration_prompt = self.regeneration_prompt.strip() or None
        if not self.ai_generated_shot and self.regeneration_prompt is not None:
            raise ValueError("A regeneration prompt is only allowed for an AI-generated shot.")
        return self


class FindingRegenerationRead(ApiSchema):
    finding_id: UUID
    ai_generated_shot: bool
    regeneration_prompt: str | None = Field(default=None, max_length=4000)


class FindingsCoverage(ApiSchema):
    available: bool
    percent: float | None = Field(default=None, ge=0, le=100)
    checked_weight: int | None = Field(default=None, ge=0)
    applicable_weight: int | None = Field(default=None, ge=0)


class FindingsResponse(ApiSchema):
    job_id: UUID
    findings: list[FindingRead]
    coverage: FindingsCoverage


class ClientReportLinkCreate(ApiSchema):
    expires_in_hours: int = Field(default=168, ge=1, le=720)


class ClientReportLinkCreated(ApiSchema):
    id: UUID
    token: str
    expires_at: datetime


class ClientReportLinkRead(ApiSchema):
    id: UUID
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class ClientReportLinksResponse(ApiSchema):
    links: list[ClientReportLinkRead]


class ClientReportEvidence(ApiSchema):
    start_seconds: float
    end_seconds: float
    evidence_class: EvidenceClass
    quote_or_observation: str


class ClientReportFinding(ApiSchema):
    finding_id: UUID
    category: Literal["technical", "visual", "review"]
    severity: FindingSeverity
    confidence: float = Field(ge=0, le=1)
    evidence_coverage_count: int = Field(ge=0)
    reviewer_assessments: list[ReviewerAssessment] = Field(default_factory=list)
    human_verification_required: bool = False
    speech_language: Literal["telugu", "hindi", "hinglish", "other", "unknown"] | None = None
    verification_status: Literal[
        "not_required",
        "verified",
        "disagreed",
        "incomplete",
    ] = "not_required"
    description: str
    suggested_fix: str
    ai_generated_shot: bool = False
    regeneration_prompt: str | None = None
    evidence: list[ClientReportEvidence]


class ClientReportExportLinks(ApiSchema):
    json_url: str = Field(alias="json")
    csv_url: str = Field(alias="csv")


class ClientReportResponse(ApiSchema):
    job_status: JobStatus
    review_mode: Literal["standard", "quick_scan", "delivery_qc", "film"] = "standard"
    review_mode_status: str | None = None
    delivery_qc_state: Literal["pass", "fail", "incomplete"] | None = None
    findings: list[ClientReportFinding]
    exports: ClientReportExportLinks


class ReviewerDecisionUpdate(ApiSchema):
    decision: ReviewerDecisionValue
    comment: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_reason_for_rejection_or_intentional(self) -> "ReviewerDecisionUpdate":
        if self.decision in {
            ReviewerDecisionValue.REJECTED,
            ReviewerDecisionValue.INTENTIONAL,
            ReviewerDecisionValue.DISMISSED,
        }:
            if not self.comment or not self.comment.strip():
                raise ValueError("A reason is required for rejected or intentional findings.")
        if self.comment is not None:
            self.comment = self.comment.strip()
        return self


class ReviewerDecisionRead(ApiSchema):
    finding_id: UUID
    reviewer_id: str
    reviewer_name: str | None = None
    reviewer_email: str | None = None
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
    confirmed_matches: list["VersionFindingMatchRead"] = Field(default_factory=list)


class VersionFindingMatchRead(ApiSchema):
    before_version: int
    after_version: int
    before_finding_id: UUID
    after_finding_id: UUID
    reviewer_id: str
    created_at: datetime


class VersionFindingMatchUpdate(ApiSchema):
    before_version: int = Field(ge=1)
    after_version: int = Field(ge=1)
    before_finding_id: UUID
    after_finding_id: UUID


class VersionHistoryRead(ApiSchema):
    project_id: UUID
    versions: list[VersionSummary]


class ErrorResponse(ApiSchema):
    detail: dict[str, Any] | str
