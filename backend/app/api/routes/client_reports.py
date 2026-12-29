import csv
from datetime import datetime, timedelta, timezone
import hashlib
import html
import io
import json
import secrets
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from app.api.deps import ClientReportManageDep, SessionDep
from app.api.routes.findings import _findings_export_records, _safe_csv_cell
from app.db.models import ClientReportLink, ReviewJob
from app.schemas.reviews import (
    ClientReportEvidence,
    ClientReportExportLinks,
    ClientReportFinding,
    ClientReportLinkCreate,
    ClientReportLinkCreated,
    ClientReportLinkRead,
    ClientReportLinksResponse,
    ClientReportResponse,
)
from app.services.audit import record_audit_event
from app.services.readiness import (
    delivery_qc_state_for_technical_status,
    review_mode_status,
)

router = APIRouter(tags=["client reports"])
MAX_LINK_LIFETIME_HOURS = 30 * 24
DEFAULT_LINK_LIFETIME_HOURS = 7 * 24


@router.get(
    "/jobs/{job_id}/client-links",
    response_model=ClientReportLinksResponse,
)
def list_client_report_links(
    job_id: UUID,
    reviewer: ClientReportManageDep,
    session: SessionDep,
) -> ClientReportLinksResponse:
    _get_workspace_job(session, reviewer.workspace_id, job_id)
    links = session.scalars(
        select(ClientReportLink)
        .where(
            ClientReportLink.workspace_id == reviewer.workspace_id,
            ClientReportLink.job_id == str(job_id),
        )
        .order_by(ClientReportLink.created_at.desc())
    ).all()
    return ClientReportLinksResponse(
        links=[ClientReportLinkRead.model_validate(link) for link in links]
    )


@router.post(
    "/jobs/{job_id}/client-links",
    response_model=ClientReportLinkCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_client_report_link(
    job_id: UUID,
    payload: ClientReportLinkCreate,
    reviewer: ClientReportManageDep,
    session: SessionDep,
) -> ClientReportLinkCreated:
    job = _get_workspace_job(session, reviewer.workspace_id, job_id)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours)
    link = ClientReportLink(
        workspace_id=reviewer.workspace_id,
        job_id=job.id,
        token_hash=_hash_token(token),
        created_by_user_id=reviewer.user_id,
        expires_at=expires_at,
    )
    session.add(link)
    session.flush()
    record_audit_event(
        session,
        workspace_id=reviewer.workspace_id,
        actor_user_id=reviewer.user_id,
        action="client_report_link.created",
        entity_type="client_report_link",
        entity_id=link.id,
        details={
            "job_id": job.id,
            "expires_at": expires_at.isoformat(),
        },
    )
    session.commit()
    session.refresh(link)
    return ClientReportLinkCreated(
        id=link.id,
        token=token,
        expires_at=link.expires_at,
    )


@router.delete(
    "/jobs/{job_id}/client-links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_client_report_link(
    job_id: UUID,
    link_id: UUID,
    reviewer: ClientReportManageDep,
    session: SessionDep,
) -> Response:
    link = session.scalar(
        select(ClientReportLink).where(
            ClientReportLink.id == str(link_id),
            ClientReportLink.workspace_id == reviewer.workspace_id,
            ClientReportLink.job_id == str(job_id),
        )
    )
    if link is None:
        raise HTTPException(status_code=404, detail={"code": "CLIENT_LINK_NOT_FOUND"})
    if link.revoked_at is None:
        link.revoked_at = datetime.now(timezone.utc)
        record_audit_event(
            session,
            workspace_id=reviewer.workspace_id,
            actor_user_id=reviewer.user_id,
            action="client_report_link.revoked",
            entity_type="client_report_link",
            entity_id=link.id,
            details={"job_id": link.job_id},
        )
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/client-reports/{token}", response_class=HTMLResponse)
def read_client_report(
    token: str,
    request: Request,
    session: SessionDep,
) -> HTMLResponse:
    link, job = _get_active_link_and_job(session, token)
    report = _client_report_data(session, link, job, token, request)
    findings_html = "".join(
        _render_finding(finding)
        for finding in report.findings
    )
    mode_status = review_mode_status(job.review_mode, job.technical_status)
    if report.review_mode == "quick_scan":
        mode_note = (
            f"<p><strong>{html.escape(mode_status or '')}</strong> "
            "A person must review the video before any release decision.</p>"
        )
    elif report.review_mode == "delivery_qc":
        mode_note = (
            f"<p><strong>{html.escape(mode_status or '')}</strong> "
            "Buyer-specific measured delivery checks only; unknown requirements remain unverified. "
            "This is not approval.</p>"
        )
    elif report.review_mode == "film":
        mode_note = (
            f"<p><strong>{html.escape(mode_status or '')}</strong> "
            "Scene decisions are shown individually; no aggregate score or automated approval.</p>"
        )
    else:
        mode_note = ""
    export_base = html.escape(
        f"{_proxy_prefix(request)}/api/v1/client-reports/{token}",
        quote=True,
    )
    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Read-only client report</title>
  <style>
    body {{ color: #171717; font: 16px/1.5 system-ui, sans-serif; margin: 0; }}
    main {{ margin: 2rem auto; max-width: 860px; padding: 0 1.25rem; }}
    nav {{ display: flex; flex-wrap: wrap; gap: 1rem; margin: 1.5rem 0; }}
    article {{ border-top: 1px solid #bbb; padding: 1rem 0; }}
    .muted {{ color: #555; }}
    @media print {{ nav {{ display: none; }} main {{ margin: 0; max-width: none; }} }}
  </style>
</head>
<body>
  <main>
    <h1>Read-only review report</h1>
    <p>Technical status: {html.escape(report.job_status.value)}</p>
    {mode_note}
    <p class="muted">Findings and exports only. This report is not approval or legal advice; a person makes the final decision.</p>
    <nav aria-label="Report exports">
      <a href="{export_base}/findings/export.json">Download JSON</a>
      <a href="{export_base}/findings/export.csv">Download CSV</a>
      <a href="{export_base}/data.json">View report data</a>
      <button type="button" onclick="window.print()">Print / Save as PDF</button>
    </nav>
    <h2>Findings ({len(report.findings)})</h2>
    <ol>{findings_html or '<li>No findings.</li>'}</ol>
  </main>
</body>
</html>"""
    return HTMLResponse(
        content=content,
        headers=_public_headers("inline; filename=client-report.html"),
    )


@router.get(
    "/client-reports/{token}/data.json",
    response_model=ClientReportResponse,
)
def read_client_report_data(
    token: str,
    request: Request,
    response: Response,
    session: SessionDep,
) -> ClientReportResponse:
    link, job = _get_active_link_and_job(session, token)
    response.headers.update(_public_headers("inline"))
    return _client_report_data(session, link, job, token, request)


@router.get("/client-reports/{token}/findings/export.json")
def export_client_report_json(token: str, session: SessionDep) -> Response:
    link, job = _get_active_link_and_job(session, token)
    payload = {
        "job_status": job.status,
        "review_mode": job.review_mode,
        "review_mode_status": review_mode_status(job.review_mode, job.technical_status),
        "delivery_qc_state": (
            delivery_qc_state_for_technical_status(job.technical_status)
            if job.review_mode == "delivery_qc"
            else None
        ),
        "findings": [
            finding.model_dump(mode="json")
            for finding in _client_findings(session, link.workspace_id, job.id)
        ],
    }
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers=_public_headers('attachment; filename="client-report-findings.json"'),
    )


@router.get("/client-reports/{token}/findings/export.csv")
def export_client_report_csv(token: str, session: SessionDep) -> Response:
    link, job = _get_active_link_and_job(session, token)
    findings = _client_findings(session, link.workspace_id, job.id)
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
        ]
    )
    for finding in findings:
        evidence_rows = finding.evidence or [None]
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
                    finding.finding_id,
                    finding.category,
                    finding.severity,
                    evidence.start_seconds if evidence else None,
                    evidence.end_seconds if evidence else None,
                    evidence.evidence_class if evidence else None,
                    finding.confidence,
                    finding.evidence_coverage_count,
                    finding.description,
                    finding.suggested_fix,
                    finding.ai_generated_shot,
                    finding.regeneration_prompt,
                )
            )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers=_public_headers('attachment; filename="client-report-findings.csv"'),
    )


def _client_report_data(
    session: SessionDep,
    link: ClientReportLink,
    job: ReviewJob,
    token: str,
    request: Request,
) -> ClientReportResponse:
    proxy_prefix = _proxy_prefix(request)
    export_base = f"{proxy_prefix}/api/v1/client-reports/{token}"
    return ClientReportResponse(
        job_status=job.status,
        review_mode=job.review_mode,
        review_mode_status=review_mode_status(job.review_mode, job.technical_status),
        delivery_qc_state=(
            delivery_qc_state_for_technical_status(job.technical_status)
            if job.review_mode == "delivery_qc"
            else None
        ),
        findings=_client_findings(session, link.workspace_id, job.id),
        exports=ClientReportExportLinks(
            json=f"{export_base}/findings/export.json",
            csv=f"{export_base}/findings/export.csv",
        ),
    )


def _proxy_prefix(request: Request) -> str:
    prefix = request.headers.get("x-forwarded-prefix", "").rstrip("/")
    return prefix if prefix in {"", "/api/backend"} else ""


def _render_finding(finding: ClientReportFinding) -> str:
    evidence_html = "".join(
        "<p>"
        f"{evidence.start_seconds:g}s–{evidence.end_seconds:g}s · "
        f"Evidence class {html.escape(evidence.evidence_class)}: "
        f"{html.escape(evidence.quote_or_observation)}"
        "</p>"
        for evidence in finding.evidence
    )
    assessments_html = "".join(
        "<li>"
        f"<strong>{html.escape(assessment.reviewer)}</strong> · "
        f"{html.escape(assessment.severity.value)} · "
        f"{assessment.confidence:.0%}<br>"
        f"{html.escape(assessment.description)}"
        "</li>"
        for assessment in finding.reviewer_assessments
    )
    assessments_section = (
        "<details><summary>Reviewer assessments</summary>"
        f"<ul>{assessments_html}</ul></details>"
        if assessments_html
        else ""
    )
    regeneration_html = (
        "<p><strong>Optional regeneration guidance:</strong> "
        f"{html.escape(finding.regeneration_prompt)}</p>"
        if finding.regeneration_prompt
        else ""
    )
    return (
        "<li><article>"
        f"<h3>{html.escape(finding.severity.value)} · {html.escape(finding.category)}</h3>"
        f"<p>Confidence: {finding.confidence:.0%} · Evidence coverage: "
        f"{finding.evidence_coverage_count} time-coded item(s)</p>"
        f"<p>{html.escape(finding.description)}</p>"
        f"<p><strong>Suggested fix:</strong> {html.escape(finding.suggested_fix)}</p>"
        f"{evidence_html}{assessments_section}{regeneration_html}"
        "</article></li>"
    )


def _client_findings(
    session: SessionDep,
    workspace_id: str,
    job_id: str,
) -> list[ClientReportFinding]:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == job_id,
            ReviewJob.workspace_id == workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    records = _findings_export_records(
        session,
        workspace_id,
        job_id,
        job.project.video_type,
    )
    return [
        ClientReportFinding(
            finding_id=record["finding_id"],
            category=record["category"],
            severity=record["severity"],
            confidence=record["confidence"],
            evidence_coverage_count=record["evidence_coverage_count"],
            reviewer_assessments=record["reviewer_assessments"],
            human_verification_required=record["human_verification_required"],
            speech_language=record["speech_language"],
            verification_status=record["verification_status"],
            description=record["description"],
            suggested_fix=record["suggested_fix"],
            ai_generated_shot=record["ai_generated_shot"],
            regeneration_prompt=record["regeneration_prompt"],
            evidence=[
                ClientReportEvidence(
                    start_seconds=evidence["start_seconds"],
                    end_seconds=evidence["end_seconds"],
                    evidence_class=evidence["evidence_class"],
                    quote_or_observation=evidence["quote_or_observation"],
                )
                for evidence in record["evidence"]
            ],
        )
        for record in records
    ]


def _get_workspace_job(
    session: SessionDep,
    workspace_id: str,
    job_id: UUID,
) -> ReviewJob:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    return job


def _get_active_link_and_job(
    session: SessionDep,
    token: str,
) -> tuple[ClientReportLink, ReviewJob]:
    if not token or len(token) > 128:
        raise HTTPException(status_code=404, detail={"code": "CLIENT_REPORT_NOT_FOUND"})
    link = session.scalar(
        select(ClientReportLink).where(ClientReportLink.token_hash == _hash_token(token))
    )
    if link is None or link.revoked_at is not None or _as_utc(link.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=404, detail={"code": "CLIENT_REPORT_NOT_FOUND"})
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == link.job_id,
            ReviewJob.workspace_id == link.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "CLIENT_REPORT_NOT_FOUND"})
    return link, job


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _public_headers(content_disposition: str) -> dict[str, str]:
    return {
        "Content-Disposition": content_disposition,
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow",
    }
