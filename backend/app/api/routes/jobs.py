import logging
from copy import deepcopy
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from sqlalchemy import func, select

from app.api.deps import (
    CreativeDirectorDep,
    FindingResolveDep,
    ReviewControlDep,
    ReviewReadDep,
    ReviewStartDep,
    SessionDep,
)
from app.db.models import Asset, ConsentRecord, Finding, FilmScene, Project, ReviewJob, Rubric
from app.schemas.reviews import (
    AssetCategory,
    CreativeDirectorAssessmentUpdate,
    JobStatus,
    LanguageVerificationUpdate,
    ReviewEstimateRead,
    ReviewJobCreate,
    ReviewJobRead,
    VideoType,
)
from app.services.ai.creative_effectiveness import apply_creative_director_marks
from app.services.ai.costs import (
    CostConfigurationError,
    PricingNotConfigured,
    estimate_review_cost,
)
from app.services.delivery_qc import DeliveryQCConfigurationError, DeliveryQCProfile
from app.services.workspace_delivery_profiles import get_delivery_profile_for_workspace
from app.services.audit import record_audit_event
from app.services.approvals import invalidate_project_approval
from app.services.jobs.queue import QueueUnavailable, cancel_review, enqueue_review
from app.services.projects import get_project
from app.services.rubrics import RubricConfigurationError, get_rubric_profile

router = APIRouter(tags=["review jobs"])
logger = logging.getLogger("articog.api.jobs")


@router.post(
    "/jobs/{job_id}/language-verification",
    response_model=ReviewJobRead,
)
def verify_transcript_or_ocr(
    job_id: UUID,
    payload: LanguageVerificationUpdate,
    reviewer: FindingResolveDep,
    session: SessionDep,
) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == reviewer.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})

    check_results = deepcopy(job.check_results_json)
    if payload.check_id is not None:
        check = next(
            (
                item
                for item in check_results
                if isinstance(item, dict) and item.get("check_id") == payload.check_id
            ),
            None,
        )
        if check is None:
            raise HTTPException(status_code=404, detail={"code": "LANGUAGE_CHECK_NOT_FOUND"})
        measured_values = check.get("measured_values")
        if (
            not isinstance(measured_values, dict)
            or measured_values.get("human_verification_required") is not True
        ):
            raise HTTPException(
                status_code=409,
                detail={"code": "LANGUAGE_VERIFICATION_NOT_REQUIRED"},
            )
        item_key = "segments" if payload.check_id == "speech_transcription" else "text_blocks"
        items = measured_values.get(item_key)
        if not isinstance(items, list):
            raise HTTPException(
                status_code=409,
                detail={"code": "LANGUAGE_REVIEW_DATA_UNAVAILABLE"},
            )
        seen_indices: set[int] = set()
        for correction in payload.corrections:
            if correction.index in seen_indices or correction.index >= len(items):
                raise HTTPException(
                    status_code=422,
                    detail={"code": "LANGUAGE_CORRECTION_INDEX_INVALID"},
                )
            seen_indices.add(correction.index)
            item = items[correction.index]
            if not isinstance(item, dict):
                raise HTTPException(
                    status_code=409,
                    detail={"code": "LANGUAGE_REVIEW_DATA_UNAVAILABLE"},
                )
            items[correction.index] = {**item, "text": correction.text}
        measured_values[item_key] = items
        measured_values["human_verification_required"] = False
        measured_values["verification_status"] = "verified"
        check["measured_values"] = measured_values
        check["status"] = "complete"
        check["message"] = (
            "A reviewer confirmed or corrected the transcript/OCR text."
        )
        job.check_results_json = check_results

    if payload.finding_id is not None:
        finding = session.scalar(
            select(Finding).where(
                Finding.id == str(payload.finding_id),
                Finding.job_id == job.id,
                Finding.workspace_id == reviewer.workspace_id,
            )
        )
        if finding is None:
            raise HTTPException(status_code=404, detail={"code": "FINDING_NOT_FOUND"})
        if not finding.human_verification_required:
            raise HTTPException(
                status_code=409,
                detail={"code": "LANGUAGE_VERIFICATION_NOT_REQUIRED"},
            )
        if payload.correction_text is not None:
            finding.description = payload.correction_text
        finding.human_verification_required = False
        finding.verification_status = "verified"

    invalidate_project_approval(session, reviewer.workspace_id, job.project_id)
    record_audit_event(
        session,
        workspace_id=reviewer.workspace_id,
        actor_user_id=reviewer.user_id,
        action="language_verification.recorded",
        entity_type="review_job",
        entity_id=job.id,
        details={
            "check_id": payload.check_id,
            "finding_id": str(payload.finding_id) if payload.finding_id else None,
            "correction_count": len(payload.corrections)
            + int(payload.correction_text is not None),
        },
    )
    session.commit()
    session.refresh(job)
    return job


@router.get("/jobs/estimate", response_model=ReviewEstimateRead)
def estimate_review_job(
    workspace: ReviewStartDep,
    video_type: VideoType = Query(),
    duration_seconds: float = Query(gt=0, le=86_400),
    review_mode: Literal["standard", "quick_scan", "delivery_qc", "film"] = Query("standard"),
    film_scene_count: int = Query(default=0, ge=0),
) -> ReviewEstimateRead:
    del workspace, video_type
    try:
        estimate = estimate_review_cost(
            duration_seconds,
            review_mode=review_mode,
            film_scene_count=film_scene_count,
        )
    except PricingNotConfigured as error:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "MODEL_PRICES_UNAVAILABLE",
                "message": f"{error} Paid AI checks will remain incomplete.",
            },
        ) from error
    except CostConfigurationError as error:
        logger.exception("Could not estimate review cost because model prices are invalid.")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "MODEL_PRICES_UNAVAILABLE",
                "message": "Configure valid prices for the selected Gemini model.",
            },
        ) from error
    return ReviewEstimateRead(
        estimated_cost_micros=estimate.estimated_cost_micros,
        cost_limit_micros=estimate.cost_limit_micros,
        estimated_duration_seconds=estimate.estimated_duration_seconds,
        cost_currency=estimate.cost_currency,
    )


@router.post(
    "/projects/{project_id}/jobs",
    response_model=ReviewJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_review_job(
    project_id: UUID,
    payload: ReviewJobCreate,
    response: Response,
    workspace: ReviewStartDep,
    session: SessionDep,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> ReviewJob:
    project = get_project(session, workspace.workspace_id, project_id)
    if project.video_type == "feature_film":
        consent = session.scalar(
            select(ConsentRecord).where(
                ConsentRecord.workspace_id == workspace.workspace_id,
                ConsentRecord.project_id == project.id,
                ConsentRecord.consent_type == "film_processing_consent",
                ConsentRecord.granted.is_(True),
            )
        )
        details = consent.details_json if consent is not None else None
        if (
            payload.review_mode != "film"
            or not isinstance(details, dict)
            or not all(
                isinstance(details.get(key), str) and details[key].strip()
                for key in ("footage_destination", "retention_period", "written_consent")
            )
            or not isinstance(details.get("authorized_viewers"), list)
            or not details["authorized_viewers"]
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "FILM_CONSENT_REQUIRED",
                    "message": (
                        "Film review requires producer-recorded written consent for footage "
                        "destination, retention period, and authorized viewers."
                    ),
                },
            )
    elif payload.review_mode == "film":
        raise HTTPException(
            status_code=422,
            detail={"code": "FILM_REVIEW_REQUIRES_FEATURE_FILM_PROJECT"},
        )

    delivery_profile: DeliveryQCProfile | None = None
    if payload.review_mode == "delivery_qc":
        if payload.delivery_profile_id is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "DELIVERY_PROFILE_REQUIRED"},
            )
        try:
            delivery_profile = get_delivery_profile_for_workspace(
                session,
                workspace.workspace_id,
                payload.delivery_profile_id,
            )
        except FileNotFoundError as error:
            raise HTTPException(
                status_code=404,
                detail={"code": "DELIVERY_PROFILE_NOT_FOUND"},
            ) from error
        except DeliveryQCConfigurationError as error:
            logger.exception("Could not load delivery profile %s.", payload.delivery_profile_id)
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "DELIVERY_PROFILE_CONFIGURATION_INVALID",
                    "message": "The selected delivery profile is not valid.",
                },
            ) from error
    elif payload.delivery_profile_id is not None or payload.reference_master_asset_id is not None:
        raise HTTPException(
            status_code=422,
            detail={"code": "DELIVERY_PROFILE_REQUIRES_DELIVERY_QC"},
        )

    existing = session.scalar(
        select(ReviewJob).where(
            ReviewJob.workspace_id == workspace.workspace_id,
            ReviewJob.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if (
            existing.project_id != project.id
            or existing.main_asset_id != str(payload.main_asset_id)
            or existing.review_mode != payload.review_mode
            or existing.delivery_profile_id != payload.delivery_profile_id
            or existing.reference_master_asset_id != (
                str(payload.reference_master_asset_id)
                if payload.reference_master_asset_id is not None
                else None
            )
        ):
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT"})
        if existing.status == JobStatus.FAILED.value:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": existing.error_code or "JOB_FAILED",
                    "message": "The review job is not queued. Use the retry endpoint after resolving its error.",
                    "job_id": existing.id,
                },
            )
        response.status_code = status.HTTP_200_OK
        return existing

    try:
        rubric_version = (
            1
            if payload.review_mode == "film"
            else get_rubric_profile(project.video_type).version
        )
    except RubricConfigurationError as error:
        logger.exception("Could not load active rubric for project %s.", project.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "RUBRIC_CONFIGURATION_INVALID",
                "message": "A valid rubric is not available for this review.",
            },
        ) from error

    asset = session.scalar(
        select(Asset).where(
            Asset.id == str(payload.main_asset_id),
            Asset.workspace_id == workspace.workspace_id,
            Asset.project_id == project.id,
            Asset.category == "main_video",
            Asset.deleted_at.is_(None),
        )
    )
    if asset is None:
        raise HTTPException(status_code=404, detail={"code": "MAIN_VIDEO_NOT_FOUND"})
    if not asset.validated:
        raise HTTPException(status_code=409, detail={"code": "MAIN_VIDEO_NOT_VALIDATED"})
    duration_seconds = (
        asset.metadata_json.get("duration_seconds")
        if isinstance(asset.metadata_json, dict)
        else None
    )
    if not isinstance(duration_seconds, (int, float)) or isinstance(duration_seconds, bool):
        raise HTTPException(status_code=409, detail={"code": "VIDEO_METADATA_UNAVAILABLE"})
    pricing_not_configured = False
    if payload.review_mode == "delivery_qc":
        estimate = None
    else:
        film_scene_count = (
            session.scalar(
                select(func.count(FilmScene.id)).where(
                    FilmScene.workspace_id == workspace.workspace_id,
                    FilmScene.project_id == project.id,
                )
            )
            or 0
            if payload.review_mode == "film"
            else 0
        )
        try:
            estimate = estimate_review_cost(
                float(duration_seconds),
                review_mode=payload.review_mode,
                film_scene_count=film_scene_count,
            )
        except PricingNotConfigured:
            estimate = None
            pricing_not_configured = True
        except (CostConfigurationError, ValueError) as error:
            logger.exception("Could not configure review cost estimate for project %s.", project.id)
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "REVIEW_COST_CONFIGURATION_INVALID",
                    "message": "Review pricing and cost-limit configuration must be valid before starting a review.",
                },
            ) from error

    reference_master: Asset | None = None
    if payload.reference_master_asset_id is not None:
        reference_master = session.scalar(
            select(Asset).where(
                Asset.id == str(payload.reference_master_asset_id),
                Asset.workspace_id == workspace.workspace_id,
                Asset.project_id == project.id,
                Asset.category == AssetCategory.REFERENCE_MASTER.value,
                Asset.deleted_at.is_(None),
            )
        )
        if reference_master is None:
            raise HTTPException(status_code=404, detail={"code": "REFERENCE_MASTER_NOT_FOUND"})
        if not reference_master.validated:
            raise HTTPException(status_code=409, detail={"code": "REFERENCE_MASTER_NOT_VALIDATED"})

    if payload.review_mode != "film":
        previous_rubric = session.scalar(
            select(Rubric)
            .where(
                Rubric.workspace_id == workspace.workspace_id,
                Rubric.video_type == project.video_type,
            )
            .order_by(Rubric.version.desc())
            .limit(1)
        )
        current_rubric = session.scalar(
            select(Rubric).where(
                Rubric.workspace_id == workspace.workspace_id,
                Rubric.video_type == project.video_type,
                Rubric.version == rubric_version,
            )
        )
        if current_rubric is None:
            session.add(
                Rubric(
                    workspace_id=workspace.workspace_id,
                    video_type=project.video_type,
                    version=rubric_version,
                    criteria_json=[
                        criterion.model_dump(mode="json")
                        for criterion in get_rubric_profile(project.video_type).criteria
                    ],
                )
            )
        if previous_rubric is not None and previous_rubric.version != rubric_version:
            record_audit_event(
                session,
                workspace_id=workspace.workspace_id,
                actor_user_id=workspace.user_id,
                action="rubric.changed",
                entity_type="rubric",
                entity_id=f"{project.video_type}:v{rubric_version}",
                details={
                    "video_type": project.video_type,
                    "previous_version": previous_rubric.version,
                    "version": rubric_version,
                },
            )

    job = ReviewJob(
        workspace_id=workspace.workspace_id,
        project_id=project.id,
        main_asset_id=asset.id,
        review_mode=payload.review_mode,
        delivery_profile_id=delivery_profile.profile_id if delivery_profile else None,
        delivery_profile_json=(
            delivery_profile.model_dump(mode="json")
            if delivery_profile is not None
            else None
        ),
        reference_master_asset_id=reference_master.id if reference_master else None,
        idempotency_key=idempotency_key,
        rubric_version=rubric_version,
        cost_micros=0,
        cost_currency=estimate.cost_currency if estimate else "USD",
        estimated_cost_micros=(
            None
            if pricing_not_configured
            else estimate.estimated_cost_micros
            if estimate
            else 0
        ),
        estimated_duration_seconds=(
            None
            if pricing_not_configured
            else estimate.estimated_duration_seconds
            if estimate
            else 0
        ),
        cost_limit_micros=estimate.cost_limit_micros if estimate else 0,
    )
    session.add(job)
    session.commit()
    session.refresh(job)

    try:
        job.queue_task_id = enqueue_review(job.id)
        job.stage = "queued"
    except QueueUnavailable as error:
        job.status = JobStatus.FAILED.value
        job.stage = "queue_unavailable"
        job.error_code = "QUEUE_NOT_CONFIGURED"
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "QUEUE_NOT_CONFIGURED",
                "message": "Review processing is not available yet.",
                "job_id": job.id,
            },
        ) from error
    except Exception as error:
        job.status = JobStatus.FAILED.value
        job.stage = "queue_error"
        job.error_code = "QUEUE_SUBMISSION_FAILED"
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "QUEUE_SUBMISSION_FAILED",
                "message": "Review processing could not be scheduled.",
                "job_id": job.id,
            },
        ) from error
    session.commit()
    session.refresh(job)
    return job


@router.get("/jobs/{job_id}", response_model=ReviewJobRead)
def get_review_job(job_id: UUID, workspace: ReviewReadDep, session: SessionDep) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    return job


@router.patch("/jobs/{job_id}/creative-effectiveness", response_model=ReviewJobRead)
def update_creative_effectiveness(
    job_id: UUID,
    payload: CreativeDirectorAssessmentUpdate,
    workspace: CreativeDirectorDep,
    session: SessionDep,
) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    project = session.scalar(
        select(Project).where(
            Project.id == job.project_id,
            Project.workspace_id == workspace.workspace_id,
        )
    )
    if project is None:
        raise HTTPException(status_code=404, detail={"code": "PROJECT_NOT_FOUND"})
    if project.video_type != "brand_film":
        raise HTTPException(status_code=409, detail={"code": "CREATIVE_DIRECTOR_MARKS_NOT_APPLICABLE"})
    if job.status != JobStatus.COMPLETED.value:
        raise HTTPException(status_code=409, detail={"code": "CREATIVE_EFFECTIVENESS_NOT_READY"})

    check_results = job.check_results_json
    creative_check = next(
        (
            check
            for check in check_results
            if isinstance(check, dict) and check.get("check_id") == "creative_effectiveness"
        ),
        None,
    )
    if creative_check is None or not isinstance(creative_check.get("measured_values"), dict):
        raise HTTPException(status_code=409, detail={"code": "CREATIVE_EFFECTIVENESS_UNAVAILABLE"})
    try:
        outcome = apply_creative_director_marks(
            creative_check["measured_values"],
            [criterion.model_dump() for criterion in payload.criteria],
        )
    except ValueError as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "CREATIVE_ASSESSMENT_INVALID", "message": str(error)},
        ) from error

    replacement = outcome.as_check_result()
    if creative_check["measured_values"] != replacement["measured_values"]:
        invalidate_project_approval(session, workspace.workspace_id, job.project_id)
    job.check_results_json = [
        replacement if check is creative_check else check
        for check in check_results
    ]
    session.commit()
    session.refresh(job)
    return job


@router.post("/jobs/{job_id}/cancel", response_model=ReviewJobRead)
def cancel_review_job(job_id: UUID, workspace: ReviewControlDep, session: SessionDep) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    if job.status in {JobStatus.COMPLETED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value}:
        raise HTTPException(status_code=409, detail={"code": "JOB_NOT_CANCELLABLE"})
    if job.queue_task_id:
        try:
            cancel_review(job.queue_task_id)
        except QueueUnavailable as error:
            raise HTTPException(status_code=503, detail={"code": "QUEUE_NOT_CONFIGURED"}) from error
    job.status = JobStatus.CANCELLED.value
    job.stage = "cancelled"
    session.commit()
    session.refresh(job)
    return job


@router.post("/jobs/{job_id}/retry", response_model=ReviewJobRead, status_code=202)
def retry_review_job(job_id: UUID, workspace: ReviewControlDep, session: SessionDep) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    if job.status != JobStatus.FAILED.value:
        raise HTTPException(status_code=409, detail={"code": "JOB_NOT_RETRYABLE"})
    asset = session.get(Asset, job.main_asset_id)
    if asset is None or asset.deleted_at is not None:
        raise HTTPException(
            status_code=410,
            detail={"code": "VIDEO_CONTENT_EXPIRED", "message": "The video content has been deleted."},
        )

    job.status = JobStatus.QUEUED.value
    job.stage = "queued"
    job.progress = 0
    job.check_results_json = []
    job.error_code = None
    job.retry_count += 1
    session.commit()
    try:
        job.queue_task_id = enqueue_review(job.id)
    except Exception as error:
        job.status = JobStatus.FAILED.value
        job.stage = "queue_unavailable"
        job.error_code = "QUEUE_SUBMISSION_FAILED"
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "QUEUE_SUBMISSION_FAILED", "message": "Review processing could not be scheduled."},
        ) from error
    session.commit()
    session.refresh(job)
    return job
