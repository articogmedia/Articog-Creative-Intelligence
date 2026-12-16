from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import RetentionManageDep, SessionDep, WorkspaceDep
from app.db.models import AssetDeletionLog, ReviewJob
from app.schemas.reviews import (
    AssetDeletionLogListRead,
    ManualProjectAssetDeletionRead,
    ManualProjectAssetDeletionRequest,
    ProjectRead,
    ProjectRetentionUpdate,
)
from app.services.projects import get_project
from app.services.retention import manually_delete_project_assets

router = APIRouter(prefix="/projects", tags=["data retention"])


@router.patch("/{project_id}/retention", response_model=ProjectRead)
def update_project_retention(
    project_id: UUID,
    payload: ProjectRetentionUpdate,
    admin: RetentionManageDep,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> ProjectRead:
    del admin
    project = get_project(session, workspace.workspace_id, project_id)
    project.retention_days = payload.retention_days
    session.commit()
    session.refresh(project)
    return ProjectRead.model_validate(project)


@router.get("/{project_id}/deletion-log", response_model=AssetDeletionLogListRead)
def get_project_deletion_log(
    project_id: UUID,
    admin: RetentionManageDep,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> AssetDeletionLogListRead:
    del admin
    project = get_project(session, workspace.workspace_id, project_id)
    records = session.scalars(
        select(AssetDeletionLog)
        .where(
            AssetDeletionLog.workspace_id == workspace.workspace_id,
            AssetDeletionLog.project_id == project.id,
        )
        .order_by(AssetDeletionLog.deleted_at.desc())
    ).all()
    return AssetDeletionLogListRead(project_id=project.id, deletions=records)


@router.post(
    "/{project_id}/delete-assets",
    response_model=ManualProjectAssetDeletionRead,
)
def delete_project_assets(
    project_id: UUID,
    payload: ManualProjectAssetDeletionRequest,
    admin: RetentionManageDep,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> ManualProjectAssetDeletionRead:
    project = get_project(session, workspace.workspace_id, project_id)
    if payload.confirmation != project.name:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "PROJECT_CONFIRMATION_MISMATCH",
                "message": "Enter the exact project name to confirm deletion.",
            },
        )
    active_job = session.scalar(
        select(ReviewJob.id)
        .where(
            ReviewJob.workspace_id == workspace.workspace_id,
            ReviewJob.project_id == project.id,
            ReviewJob.status.in_(("queued", "running")),
        )
        .limit(1)
    )
    if active_job is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROJECT_REVIEW_IN_PROGRESS",
                "message": "Cancel or finish the active review before deleting project files.",
            },
        )
    deleted_count = manually_delete_project_assets(
        session,
        project,
        admin.user_id,
    )
    return ManualProjectAssetDeletionRead(
        project_id=project.id,
        deleted_count=deleted_count,
    )
