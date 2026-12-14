import logging
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Asset, Project, ReviewJob
from app.schemas.reviews import (
    CreativeDirectorAssessmentUpdate,
    JobStatus,
    ReviewJobCreate,
    ReviewJobRead,
)
from app.services.ai.creative_effectiveness import apply_creative_director_marks
from app.services.approvals import invalidate_project_approval
from app.services.jobs.queue import QueueUnavailable, cancel_review, enqueue_review
from app.services.projects import get_project
from app.services.rubrics import RubricConfigurationError, get_rubric_profile

router = APIRouter(tags=["review jobs"])
logger = logging.getLogger("articog.api.jobs")


@router.post(
    "/projects/{project_id}/jobs",
    response_model=ReviewJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_review_job(
    project_id: UUID,
    payload: ReviewJobCreate,
    response: Response,
    workspace: WorkspaceDep,
    session: SessionDep,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> ReviewJob:
    project = get_project(session, workspace.workspace_id, project_id)
    existing = session.scalar(
        select(ReviewJob).where(
            ReviewJob.workspace_id == workspace.workspace_id,
            ReviewJob.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.project_id != project.id or existing.main_asset_id != str(payload.main_asset_id):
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
        rubric_version = get_rubric_profile(project.video_type).version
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

    job = ReviewJob(
        workspace_id=workspace.workspace_id,
        project_id=project.id,
        main_asset_id=asset.id,
        idempotency_key=idempotency_key,
        rubric_version=rubric_version,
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
def get_review_job(job_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> ReviewJob:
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
    workspace: WorkspaceDep,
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
def cancel_review_job(job_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> ReviewJob:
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
def retry_review_job(job_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> ReviewJob:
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
