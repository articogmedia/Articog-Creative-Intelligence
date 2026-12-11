from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Asset, Finding, ReviewJob
from app.schemas.reviews import (
    AssetCategory,
    FindingRead,
    ReviewJobRead,
    VersionComparison,
    VersionSummary,
)
from app.services.projects import get_project
from app.api.routes.findings import _read_finding

router = APIRouter(prefix="/projects", tags=["versions"])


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
        findings: list[FindingRead] = []
        if job is not None:
            records = session.scalars(
                select(Finding).where(
                    Finding.workspace_id == workspace.workspace_id,
                    Finding.job_id == job.id,
                ).order_by(Finding.created_at)
            ).all()
            findings = [_read_finding(record) for record in records]
        summaries.append(
            VersionSummary(
                asset=asset,
                job=ReviewJobRead.model_validate(job) if job is not None else None,
                findings=findings,
            )
        )
    return VersionComparison(project_id=project.id, before=summaries[0], after=summaries[1])
