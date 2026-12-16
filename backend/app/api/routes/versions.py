from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, or_, select

from app.api.deps import FindingResolveDep, SessionDep, WorkspaceDep
from app.db.models import Asset, Finding, ReviewJob, VersionFindingMatch
from app.schemas.reviews import (
    AssetCategory,
    ReviewJobRead,
    VersionComparison,
    VersionFindingMatchRead,
    VersionFindingMatchUpdate,
    VersionHistoryRead,
    VersionSummary,
)
from app.services.projects import get_project
from app.api.routes.findings import _read_job_findings
from app.services.audit import record_audit_event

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
                    _read_job_findings(
                        session,
                        workspace.workspace_id,
                        job.id,
                        job.project.video_type,
                    )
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
    if before < 1 or after < 1 or before >= after:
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
            _read_job_findings(
                session,
                workspace.workspace_id,
                job.id,
                job.project.video_type,
            )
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
    matches = session.scalars(
        select(VersionFindingMatch).where(
            VersionFindingMatch.workspace_id == workspace.workspace_id,
            VersionFindingMatch.project_id == project.id,
            VersionFindingMatch.before_version == before,
            VersionFindingMatch.after_version == after,
        )
    ).all()
    before_summary, after_summary = summaries
    matched_before = {match.before_finding_id for match in matches}
    matched_after = {match.after_finding_id for match in matches}
    intentional_before = {
        str(finding.id)
        for finding in before_summary.findings
        if finding.human_decision == "intentional"
    }
    intentional_after = {
        str(finding.id)
        for finding in after_summary.findings
        if finding.human_decision == "intentional"
    }
    for match in matches:
        if (
            match.before_finding_id in intentional_before
            or match.after_finding_id in intentional_after
        ):
            intentional_before.add(match.before_finding_id)
            intentional_after.add(match.after_finding_id)
    before_summary.findings = [
        finding.model_copy(
            update={
                "version_comparison": (
                    "intentional"
                    if str(finding.id) in intentional_before
                    else "remaining"
                    if str(finding.id) in matched_before
                    else "resolved"
                )
            }
        )
        for finding in before_summary.findings
    ]
    after_summary.findings = [
        finding.model_copy(
            update={
                "version_comparison": (
                    "intentional"
                    if str(finding.id) in intentional_after
                    else "remaining"
                    if str(finding.id) in matched_after
                    else "new"
                )
            }
        )
        for finding in after_summary.findings
    ]
    return VersionComparison(
        project_id=project.id,
        before=before_summary,
        after=after_summary,
        confirmed_matches=[
            VersionFindingMatchRead.model_validate(match)
            for match in matches
        ],
    )


@router.put(
    "/{project_id}/versions/matches",
    response_model=VersionFindingMatchRead,
)
def confirm_version_finding_match(
    project_id: UUID,
    payload: VersionFindingMatchUpdate,
    workspace: FindingResolveDep,
    session: SessionDep,
) -> VersionFindingMatch:
    project = get_project(session, workspace.workspace_id, project_id)
    if payload.before_version >= payload.after_version:
        raise HTTPException(status_code=422, detail={"code": "INVALID_VERSION_PAIR"})

    version_jobs: list[ReviewJob | None] = []
    for version in (payload.before_version, payload.after_version):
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
        version_jobs.append(
            session.scalar(
                select(ReviewJob)
                .where(
                    ReviewJob.workspace_id == workspace.workspace_id,
                    ReviewJob.project_id == project.id,
                    ReviewJob.main_asset_id == asset.id,
                )
                .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
            )
        )

    before_job, after_job = version_jobs
    before_finding = (
        session.scalar(
            select(Finding).where(
                Finding.id == str(payload.before_finding_id),
                Finding.workspace_id == workspace.workspace_id,
                Finding.job_id == before_job.id,
            )
        )
        if before_job is not None
        else None
    )
    after_finding = (
        session.scalar(
            select(Finding).where(
                Finding.id == str(payload.after_finding_id),
                Finding.workspace_id == workspace.workspace_id,
                Finding.job_id == after_job.id,
            )
        )
        if after_job is not None
        else None
    )
    if before_finding is None or after_finding is None:
        raise HTTPException(status_code=404, detail={"code": "VERSION_FINDING_NOT_FOUND"})

    session.execute(
        delete(VersionFindingMatch).where(
            VersionFindingMatch.workspace_id == workspace.workspace_id,
            VersionFindingMatch.project_id == project.id,
            VersionFindingMatch.before_version == payload.before_version,
            VersionFindingMatch.after_version == payload.after_version,
            or_(
                VersionFindingMatch.before_finding_id == before_finding.id,
                VersionFindingMatch.after_finding_id == after_finding.id,
            ),
        )
    )
    match = VersionFindingMatch(
        workspace_id=workspace.workspace_id,
        project_id=project.id,
        before_version=payload.before_version,
        after_version=payload.after_version,
        before_finding_id=before_finding.id,
        after_finding_id=after_finding.id,
        reviewer_id=workspace.user_id,
    )
    session.add(match)
    record_audit_event(
        session,
        workspace_id=workspace.workspace_id,
        actor_user_id=workspace.user_id,
        action="version.finding_match_confirmed",
        entity_type="project",
        entity_id=project.id,
        details={
            "before_version": payload.before_version,
            "after_version": payload.after_version,
            "before_finding_id": before_finding.id,
            "after_finding_id": after_finding.id,
        },
    )
    session.commit()
    session.refresh(match)
    return match
