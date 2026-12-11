from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Asset, ReviewJob
from app.schemas.reviews import (
    AssetCategory,
    ReviewJobRead,
    VersionComparison,
    VersionHistoryRead,
    VersionSummary,
)
from app.services.projects import get_project
from app.api.routes.findings import _read_job_findings

router = APIRouter(prefix="/projects", tags=["versions"])


@router.get("/{project_id}/versions", response_model=VersionHistoryRead)
def list_versions(
    project_id: UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> VersionHistoryRead:
    project = get_project(session, workspace.workspace_id, project_id)
    assets = session.scalars(
        select(Asset)
        .where(
            Asset.workspace_id == workspace.workspace_id,
            Asset.project_id == project.id,
            Asset.category == AssetCategory.MAIN_VIDEO.value,
        )
        .order_by(Asset.version, Asset.created_at)
    ).all()
    versions: list[VersionSummary] = []
    for asset in assets:
        job = session.scalar(
            select(ReviewJob)
            .where(
                ReviewJob.workspace_id == workspace.workspace_id,
                ReviewJob.main_asset_id == asset.id,
            )
            .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
        )
        versions.append(
            VersionSummary(
                asset=asset,
                job=ReviewJobRead.model_validate(job) if job is not None else None,
                findings=(
                    _read_job_findings(session, workspace.workspace_id, job.id)
                    if job is not None
                    else []
                ),
            )
        )
    return VersionHistoryRead(project_id=project.id, versions=versions)


@router.get("/{project_id}/versions/compare", response_model=VersionComparison)
def compare_versions(
    project_id: UUID,
    before: int,
    after: int,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> VersionComparison:
    project = get_project(session, workspace.workspace_id, project_id)
    if before < 1 or after < 1 or before == after:
        raise HTTPException(status_code=422, detail={"code": "INVALID_VERSION_PAIR"})

    summaries: list[VersionSummary] = []
    for version in (before, after):
        asset = session.scalar(
            select(Asset).where(
                Asset.workspace_id == workspace.workspace_id,
                Asset.project_id == project.id,
                Asset.category == AssetCategory.MAIN_VIDEO.value,
                Asset.version == version,
            )
        )
        if asset is None:
            raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
        job = session.scalar(
            select(ReviewJob).where(
                ReviewJob.workspace_id == workspace.workspace_id,
                ReviewJob.main_asset_id == asset.id,
            ).order_by(ReviewJob.created_at.desc())
        )
        findings = (
            _read_job_findings(session, workspace.workspace_id, job.id)
            if job is not None
            else []
        )
        summaries.append(
            VersionSummary(
                asset=asset,
                job=ReviewJobRead.model_validate(job) if job is not None else None,
                findings=findings,
            )
        )
    return VersionComparison(project_id=project.id, before=summaries[0], after=summaries[1])
