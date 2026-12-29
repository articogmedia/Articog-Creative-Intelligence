import csv
import io
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import (
    FindingResolveDep,
    RegenerationManageDep,
    SessionDep,
    WorkspaceDep,
)
from app.db.models import Finding, Project, ReviewerDecision, ReviewJob
from app.schemas.reviews import (
    FindingsCoverage,
    FindingReviewStatus,
    FindingRead,
    FindingRegenerationRead,
    FindingRegenerationUpdate,
    FindingsResponse,
    ReviewerDecisionRead,
    ReviewerDecisionUpdate,
)
from app.services.approvals import invalidate_project_approval
from app.services.audit import record_audit_event
from app.services.finding_severity import severity_for_finding
from app.services.readiness import (
    delivery_qc_state_for_technical_status,
    review_mode_status,
)

router = APIRouter(tags=["findings and evidence"])


def _read_finding(
    finding: Finding,
    decision: ReviewerDecision | None = None,
    video_type: str | None = None,
) -> FindingRead:
    decision_value = decision.decision if decision is not None else "open"
    review_status = {
        "accepted": FindingReviewStatus.ACCEPTED,
        "rejected": FindingReviewStatus.REJECTED,
        "intentional": FindingReviewStatus.INTENTIONAL,
        "dismissed": FindingReviewStatus.REJECTED,
    }.get(decision_value, FindingReviewStatus.OPEN)
    return FindingRead(
        id=finding.id,
        job_id=finding.job_id,
        comparison_key=finding.dedupe_key,
        review_status=review_status,
        human_decision=decision.decision if decision is not None else None,
        review_comment=decision.comment if decision is not None else None,
        reviewer_id=decision.reviewer_id if decision is not None else None,
        reviewer_name=(
            decision.reviewer_user.display_name
            if decision is not None and decision.reviewer_user is not None
            else None
        ),
        reviewer_email=(
            decision.reviewer_user.email
            if decision is not None and decision.reviewer_user is not None
            else None
        ),
        code=finding.code,
        category=finding.category,
        severity=(
            severity_for_finding(
                video_type=video_type,
                code=finding.code,
                title=finding.title,
                description=finding.description,
                current_severity=finding.severity,
            )
            if video_type is not None
            else finding.severity
        ),
        title=finding.title,
        description=finding.description,
        suggested_fix=finding.suggested_fix,
        ai_generated_shot=finding.ai_generated_shot,
        regeneration_prompt=finding.regeneration_prompt,
        confidence=finding.confidence,
        evidence_coverage_count=len(finding.evidence),
        rubric_version=finding.rubric_version,
        human_verification_required=finding.human_verification_required,
        speech_language=finding.speech_language,
        merged_sources=finding.merged_sources,
        reviewer_assessments=finding.reviewer_assessments or [],
        verification_status=finding.verification_status,
        verification_source=finding.verification_source,
        evidence=[
            {
                "id": item.id,
                "asset_id": item.asset_id,
                "start_seconds": item.start_seconds,
                "end_seconds": item.end_seconds,
                "evidence_type": item.evidence_type,
                "evidence_class": item.evidence_class,
                "quote_or_observation": item.quote_or_observation,
                "reviewer": item.reviewer,
            }
            for item in finding.evidence
        ],
    )


def _read_job_findings(
    session: SessionDep,
    workspace_id: str,
    job_id: str,
    video_type: str,
) -> list[FindingRead]:
    records = session.scalars(
        select(Finding)
        .where(Finding.job_id == job_id, Finding.workspace_id == workspace_id)
        .order_by(Finding.created_at)
    ).all()
    if not records:
        return []
    decisions = session.scalars(
        select(ReviewerDecision).where(
            ReviewerDecision.workspace_id == workspace_id,
            ReviewerDecision.finding_id.in_([finding.id for finding in records]),
        )
    ).all()
    decisions_by_finding = {decision.finding_id: decision for decision in decisions}
    return [
        _read_finding(finding, decisions_by_finding.get(finding.id), video_type)
        for finding in records
    ]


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
    project = session.get(Project, job.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail={"code": "PROJECT_NOT_FOUND"})
    coverage = _coverage_from_job(job)
    return FindingsResponse(
        job_id=job.id,
        findings=_read_job_findings(
            session,
            workspace.workspace_id,
            job.id,
            project.video_type,
        ),
        coverage=coverage,
    )


@router.get("/jobs/{job_id}/findings/export.json")
def export_findings_json(
    job_id: UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> Response:
    job = _get_export_job(session, workspace.workspace_id, job_id)
    findings = _findings_export_records(
        session,
        workspace.workspace_id,
        job.id,
        job.project.video_type,
    )
    payload = {
        "job_id": job.id,
        "job_status": job.status,
        "review_mode": job.review_mode,
        "review_mode_status": review_mode_status(job.review_mode, job.technical_status),
        "delivery_qc_state": (
            delivery_qc_state_for_technical_status(job.technical_status)
            if job.review_mode == "delivery_qc"
            else None
        ),
        "findings": findings,
    }
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="review-{job.id}-findings.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/jobs/{job_id}/findings/export.csv")
def export_findings_csv(
    job_id: UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> Response:
    job = _get_export_job(session, workspace.workspace_id, job_id)
    findings = _findings_export_records(
        session,
        workspace.workspace_id,
        job.id,
        job.project.video_type,
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(
        [
            "review_mode",
            "review_mode_status",
            "delivery_qc_state",
            "finding_id",
            "category",
            "severity",
            "time_start_seconds",
            "time_end_seconds",
            "evidence_class",
            "confidence",
            "evidence_coverage_count",
            "description",
            "suggested_fix",
            "ai_generated_shot",
            "regeneration_prompt",
            "human_decision",
            "human_decision_reason",
            "status",
            "human_verification_required",
            "speech_language",
            "reviewer_assessments",
            "verification_status",
        ]
    )
    for finding in findings:
        evidence_rows = finding["evidence"] or [{}]
        for evidence in evidence_rows:
            writer.writerow(
                _safe_csv_cell(value)
                for value in (
                    job.review_mode,
                    review_mode_status(job.review_mode, job.technical_status),
                    (
                        delivery_qc_state_for_technical_status(job.technical_status)
                        if job.review_mode == "delivery_qc"
                        else None
                    ),
                    finding["finding_id"],
                    finding["category"],
                    finding["severity"],
                    evidence.get("start_seconds"),
                    evidence.get("end_seconds"),
                    evidence.get("evidence_class"),
                    finding["confidence"],
                    finding["evidence_coverage_count"],
                    finding["description"],
                    finding["suggested_fix"],
                    finding["ai_generated_shot"],
                    finding["regeneration_prompt"],
                    finding["human_decision"],
                    finding["human_decision_reason"],
                    finding["status"],
                    finding["human_verification_required"],
                    finding["speech_language"],
                    json.dumps(finding["reviewer_assessments"], ensure_ascii=True),
                    finding["verification_status"],
                )
            )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="review-{job.id}-findings.csv"',
            "Cache-Control": "no-store",
        },
    )


def _get_export_job(session: SessionDep, workspace_id: str, job_id: UUID) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    return job


def _findings_export_records(
    session: SessionDep,
    workspace_id: str,
    job_id: str,
    video_type: str,
) -> list[dict[str, object]]:
    records = session.scalars(
        select(Finding)
        .options(selectinload(Finding.evidence))
        .where(
            Finding.job_id == job_id,
            Finding.workspace_id == workspace_id,
        )
        .order_by(Finding.created_at, Finding.id)
    ).all()
    if not records:
        return []
    decisions = session.scalars(
        select(ReviewerDecision).where(
            ReviewerDecision.workspace_id == workspace_id,
            ReviewerDecision.finding_id.in_([finding.id for finding in records]),
        )
    ).all()
    decisions_by_finding = {decision.finding_id: decision for decision in decisions}
    exported: list[dict[str, object]] = []
    for finding in records:
        decision = decisions_by_finding.get(finding.id)
        read = _read_finding(finding, decision, video_type)
        exported.append(
            {
                "finding_id": finding.id,
                "category": finding.category,
                "severity": read.severity.value,
                "confidence": finding.confidence,
                "evidence_coverage_count": len(read.evidence),
                "description": finding.description,
                "suggested_fix": finding.suggested_fix,
                "ai_generated_shot": finding.ai_generated_shot,
                "regeneration_prompt": finding.regeneration_prompt,
                "human_decision": decision.decision if decision is not None else None,
                "human_decision_reason": decision.comment if decision is not None else None,
                "status": read.review_status.value,
                "human_verification_required": finding.human_verification_required,
                "speech_language": finding.speech_language,
                "reviewer_assessments": [
                    assessment.model_dump(mode="json")
                    for assessment in read.reviewer_assessments
                ],
                "verification_status": finding.verification_status,
                "evidence": [
                    {
                        "start_seconds": evidence.start_seconds,
                        "end_seconds": evidence.end_seconds,
                        "evidence_class": evidence.evidence_class,
                        "quote_or_observation": evidence.quote_or_observation,
                    }
                    for evidence in read.evidence
                ],
            }
        )
    return exported


def _safe_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


@router.patch(
    "/findings/{finding_id}/regeneration",
    response_model=FindingRegenerationRead,
)
def update_finding_regeneration(
    finding_id: UUID,
    payload: FindingRegenerationUpdate,
    reviewer: RegenerationManageDep,
    session: SessionDep,
) -> FindingRegenerationRead:
    finding = session.scalar(
        select(Finding).where(
            Finding.id == str(finding_id),
            Finding.workspace_id == reviewer.workspace_id,
        )
    )
    if finding is None:
        raise HTTPException(status_code=404, detail={"code": "FINDING_NOT_FOUND"})
    finding.ai_generated_shot = payload.ai_generated_shot
    finding.regeneration_prompt = (
        payload.regeneration_prompt if payload.ai_generated_shot else None
    )
    session.commit()
    return FindingRegenerationRead(
        finding_id=finding.id,
        ai_generated_shot=finding.ai_generated_shot,
        regeneration_prompt=finding.regeneration_prompt,
    )


def _coverage_from_job(job: ReviewJob) -> FindingsCoverage:
    creative = next(
        (
            check
            for check in job.check_results_json
            if isinstance(check, dict) and check.get("check_id") == "creative_effectiveness"
        ),
        None,
    )
    measured = creative.get("measured_values") if creative else None
    coverage = measured.get("coverage") if isinstance(measured, dict) else None
    if not isinstance(coverage, dict):
        return FindingsCoverage(available=False)
    percent = coverage.get("percent")
    checked_weight = coverage.get("scored_weight")
    applicable_weight = coverage.get("applicable_weight")
    if (
        not isinstance(percent, (int, float))
        or isinstance(percent, bool)
        or not isinstance(checked_weight, int)
        or not isinstance(applicable_weight, int)
    ):
        return FindingsCoverage(available=False)
    return FindingsCoverage(
        available=True,
        percent=float(percent),
        checked_weight=checked_weight,
        applicable_weight=applicable_weight,
    )


@router.patch("/findings/{finding_id}/decision", response_model=ReviewerDecisionRead)
def update_reviewer_decision(
    finding_id: UUID,
    payload: ReviewerDecisionUpdate,
    workspace: FindingResolveDep,
    session: SessionDep,
) -> ReviewerDecisionRead:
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
    changed = decision is None
    previous_decision = decision.decision if decision is not None else None
    if decision is None:
        decision = ReviewerDecision(
            workspace_id=workspace.workspace_id,
            finding_id=finding.id,
            reviewer_id=workspace.user_id,
            reviewer_user_id=workspace.user_id,
            decision=payload.decision.value,
            comment=payload.comment,
        )
        session.add(decision)
    else:
        changed = (
            decision.decision != payload.decision.value
            or decision.comment != payload.comment
            or decision.reviewer_id != workspace.user_id
            or decision.reviewer_user_id != workspace.user_id
        )
        decision.reviewer_id = workspace.user_id
        decision.reviewer_user_id = workspace.user_id
        decision.decision = payload.decision.value
        decision.comment = payload.comment
    if changed:
        job = session.get(ReviewJob, finding.job_id)
        if job is not None:
            invalidate_project_approval(session, workspace.workspace_id, job.project_id)
        record_audit_event(
            session,
            workspace_id=workspace.workspace_id,
            actor_user_id=workspace.user_id,
            action="finding.decision_changed",
            entity_type="finding",
            entity_id=finding.id,
            details={
                "previous_decision": previous_decision,
                "decision": payload.decision.value,
            },
        )
    session.commit()
    session.refresh(decision)
    reviewer = decision.reviewer_user
    return ReviewerDecisionRead(
        finding_id=decision.finding_id,
        reviewer_id=decision.reviewer_id,
        reviewer_name=reviewer.display_name if reviewer is not None else None,
        reviewer_email=reviewer.email if reviewer is not None else None,
        decision=decision.decision,
        comment=decision.comment,
        created_at=decision.created_at,
    )
