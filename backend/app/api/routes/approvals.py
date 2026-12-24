from datetime import timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import CreativeDirectorDep, SessionDep, WorkspaceDep
from app.services.readiness import (
    LABEL_RIGHTS_CONSENT_TYPE,
    NON_ACTIONABLE_DECISIONS,
    all_required_checks_complete,
    label_rights_complete,
    label_rights_has_failure,
)
from app.db.models import (
    Asset,
    ConsentRecord,
    Finding,
    ReviewApproval,
    ReviewJob,
    ReviewerDecision,
    User,
    utc_now,
)
from app.schemas.reviews import AssetCategory, ReviewApprovalRead
from app.services.audit import record_audit_event
from app.services.projects import get_project

router = APIRouter(tags=["human approval"])


def _latest_main_asset(
    workspace_id: str,
    project_id: str,
    session: SessionDep,
) -> Asset | None:
    return session.scalar(
        select(Asset)
        .where(
            Asset.workspace_id == workspace_id,
            Asset.project_id == project_id,
            Asset.category == AssetCategory.MAIN_VIDEO.value,
            Asset.deleted_at.is_(None),
        )
        .order_by(Asset.version.desc())
        .limit(1)
    )


def _job_is_ready_for_approval(
    job: ReviewJob,
    workspace_id: str,
    session: SessionDep,
) -> bool:
    if (
        job.review_mode != "standard"
        or job.status != "completed"
        or job.technical_status not in {"pass", "conditional"}
    ):
        return False
    project = get_project(session, workspace_id, UUID(job.project_id))
    if not all_required_checks_complete(
        job.check_results_json,
        video_type=project.video_type,
        review_mode=job.review_mode,
    ):
        return False

    latest_job = session.scalar(
        select(ReviewJob)
        .where(
            ReviewJob.workspace_id == workspace_id,
            ReviewJob.project_id == job.project_id,
        )
        .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
        .limit(1)
    )
    latest_asset = _latest_main_asset(workspace_id, job.project_id, session)
    if latest_job is None or latest_job.id != job.id or latest_asset is None:
        return False
    if job.main_asset_id != latest_asset.id:
        return False

    rights_record = session.scalar(
        select(ConsentRecord).where(
            ConsentRecord.workspace_id == workspace_id,
            ConsentRecord.project_id == job.project_id,
            ConsentRecord.consent_type == LABEL_RIGHTS_CONSENT_TYPE,
        )
    )
    if (
        not label_rights_complete(rights_record)
        or label_rights_has_failure(rights_record)
    ):
        return False

    excluded_decision = (
        select(ReviewerDecision.id)
        .where(
            ReviewerDecision.workspace_id == workspace_id,
            ReviewerDecision.finding_id == Finding.id,
            ReviewerDecision.decision.in_(NON_ACTIONABLE_DECISIONS),
        )
        .exists()
    )
    unresolved_must_fix = session.scalar(
        select(Finding.id)
        .where(
            Finding.workspace_id == workspace_id,
            Finding.job_id == job.id,
            Finding.severity == "must_fix",
            ~excluded_decision,
        )
        .limit(1)
    )
    pending_language_verification = session.scalar(
        select(Finding.id)
        .where(
            Finding.workspace_id == workspace_id,
            Finding.job_id == job.id,
            Finding.human_verification_required.is_(True),
            Finding.verification_status != "verified",
        )
        .limit(1)
    )
    return unresolved_must_fix is None and pending_language_verification is None


@router.get(
    "/projects/{project_id}/approval",
    response_model=ReviewApprovalRead | None,
)
def get_review_approval(
    project_id: UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> ReviewApprovalRead | None:
    project = get_project(session, workspace.workspace_id, project_id)
    approval = session.scalar(
        select(ReviewApproval).where(
            ReviewApproval.workspace_id == workspace.workspace_id,
            ReviewApproval.project_id == project.id,
        )
    )
    if approval is None:
        return None

    latest_asset = _latest_main_asset(workspace.workspace_id, project.id, session)
    latest_job = session.scalar(
        select(ReviewJob)
        .where(
            ReviewJob.workspace_id == workspace.workspace_id,
            ReviewJob.project_id == project.id,
        )
        .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
        .limit(1)
    )
    if (
        latest_asset is None
        or approval.asset_id != latest_asset.id
        or approval.asset_version != latest_asset.version
        or latest_job is None
        or approval.job_id != latest_job.id
        or not _job_is_ready_for_approval(latest_job, workspace.workspace_id, session)
    ):
        session.delete(approval)
        session.commit()
        return None
    reviewer = approval.reviewer_user or session.get(User, approval.reviewer_id)
    approved_at = approval.approved_at
    if approved_at.tzinfo is None:
        approved_at = approved_at.replace(tzinfo=timezone.utc)
    return ReviewApprovalRead(
        project_id=approval.project_id,
        job_id=approval.job_id,
        asset_id=approval.asset_id,
        asset_version=approval.asset_version,
        reviewer_id=approval.reviewer_id,
        reviewer_name=reviewer.display_name if reviewer is not None else None,
        reviewer_email=reviewer.email if reviewer is not None else None,
        approved_at=approved_at,
    )


@router.post(
    "/jobs/{job_id}/approval",
    response_model=ReviewApprovalRead,
)
def approve_review(
    job_id: UUID,
    reviewer: CreativeDirectorDep,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> ReviewApprovalRead:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    get_project(session, workspace.workspace_id, UUID(job.project_id))
    if not _job_is_ready_for_approval(job, workspace.workspace_id, session):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "HUMAN_REVIEW_NOT_REQUIRED",
                "message": "Approval is available only when the current review is ready for human approval.",
            },
        )

    asset = session.get(Asset, job.main_asset_id)
    if asset is None:
        raise HTTPException(status_code=409, detail={"code": "CURRENT_VIDEO_UNAVAILABLE"})
    approval = session.scalar(
        select(ReviewApproval).where(
            ReviewApproval.workspace_id == workspace.workspace_id,
            ReviewApproval.project_id == job.project_id,
        )
    )
    if approval is None:
        approval = ReviewApproval(
            workspace_id=workspace.workspace_id,
            project_id=job.project_id,
            job_id=job.id,
            asset_id=asset.id,
            asset_version=asset.version,
            reviewer_id=reviewer.user_id,
            reviewer_user_id=reviewer.user_id,
        )
        session.add(approval)
    else:
        approval.job_id = job.id
        approval.asset_id = asset.id
        approval.asset_version = asset.version
        approval.reviewer_id = reviewer.user_id
        approval.reviewer_user_id = reviewer.user_id
        approval.approved_at = utc_now()
    record_audit_event(
        session,
        workspace_id=workspace.workspace_id,
        actor_user_id=reviewer.user_id,
        action="review.approved",
        entity_type="review",
        entity_id=job.id,
        details={"project_id": job.project_id, "asset_version": asset.version},
    )
    session.commit()
    return ReviewApprovalRead(
        project_id=approval.project_id,
        job_id=approval.job_id,
        asset_id=approval.asset_id,
        asset_version=approval.asset_version,
        reviewer_id=reviewer.user_id,
        reviewer_name=reviewer.display_name,
        reviewer_email=reviewer.email,
        approved_at=approval.approved_at,
    )
