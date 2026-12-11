from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Finding, ReviewerDecision, ReviewJob
from app.schemas.reviews import (
    FindingRead,
    FindingsResponse,
    ReviewerDecisionRead,
    ReviewerDecisionUpdate,
)

router = APIRouter(tags=["findings and evidence"])


def _read_finding(finding: Finding) -> FindingRead:
    return FindingRead(
        id=finding.id,
        job_id=finding.job_id,
        code=finding.code,
        category=finding.category,
        severity=finding.severity,
        title=finding.title,
        description=finding.description,
        suggested_fix=finding.suggested_fix,
        confidence=finding.confidence,
        evidence=[
            {
                "id": item.id,
                "asset_id": item.asset_id,
                "start_seconds": item.start_seconds,
                "end_seconds": item.end_seconds,
                "evidence_type": item.evidence_type,
                "evidence_class": item.evidence_class,
                "quote_or_observation": item.quote_or_observation,
            }
            for item in finding.evidence
        ],
    )


@router.get("/jobs/{job_id}/findings", response_model=FindingsResponse)
def get_findings(job_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> FindingsResponse:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    findings = session.scalars(
        select(Finding)
        .where(Finding.job_id == job.id, Finding.workspace_id == workspace.workspace_id)
        .order_by(Finding.created_at)
    ).all()
    return FindingsResponse(job_id=job.id, findings=[_read_finding(finding) for finding in findings])


@router.patch("/findings/{finding_id}/decision", response_model=ReviewerDecisionRead)
def update_reviewer_decision(
    finding_id: UUID,
    payload: ReviewerDecisionUpdate,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> ReviewerDecision:
    finding = session.scalar(
        select(Finding).where(
            Finding.id == str(finding_id),
            Finding.workspace_id == workspace.workspace_id,
        )
    )
    if finding is None:
        raise HTTPException(status_code=404, detail={"code": "FINDING_NOT_FOUND"})
    decision = session.scalar(
        select(ReviewerDecision).where(
            ReviewerDecision.finding_id == finding.id,
            ReviewerDecision.workspace_id == workspace.workspace_id,
        )
    )
    if decision is None:
        decision = ReviewerDecision(
            workspace_id=workspace.workspace_id,
            finding_id=finding.id,
            reviewer_id=workspace.workspace_id,
            decision=payload.decision.value,
            comment=payload.comment,
        )
        session.add(decision)
    else:
        decision.decision = payload.decision.value
        decision.comment = payload.comment
    session.commit()
    session.refresh(decision)
    return decision
