from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import OutcomeReadDep, OutcomeWriteDep, SessionDep
from app.db.models import (
    Asset,
    EvidenceRecord,
    Finding,
    OutcomeRecord,
    ReviewerDecision,
    ReviewJob,
)
from app.schemas.reviews import (
    AssetCategory,
    OutcomeCsvImportRequest,
    OutcomeCsvImportResponse,
    OutcomePredictionStatus,
    OutcomeRecordRead,
)
from app.services.audit import record_audit_event
from app.services.outcomes import hash_file, parse_outcome_csv
from app.services.projects import get_project
from app.services.storage import StorageError, get_storage_backend


router = APIRouter(tags=["outcomes"])


def _record_read(record: OutcomeRecord) -> OutcomeRecordRead:
    return OutcomeRecordRead(
        id=UUID(record.id),
        project_id=UUID(record.project_id),
        asset_id=UUID(record.asset_id) if record.asset_id else None,
        creative_version_hash=record.creative_version_hash,
        platform_account=record.platform_account,
        goal=record.goal,
        metric_definition=record.metric_definition,
        observation_horizon=record.observation_horizon,
        spend=record.spend,
        audience=record.audience,
        placements=record.placements,
        consent=record.consent,
        client_id=record.client_id,
        media_hash=record.media_hash,
        version=record.version,
        metric_name=record.metric_name,
        metric_value=record.value_json,
        pre_release_findings=record.pre_release_findings_json,
        observed_at=record.observed_at,
    )


@router.get(
    "/projects/{project_id}/outcomes",
    response_model=list[OutcomeRecordRead],
)
def list_outcomes(
    project_id: UUID,
    workspace: OutcomeReadDep,
    session: SessionDep,
) -> list[OutcomeRecordRead]:
    get_project(session, workspace.workspace_id, project_id)
    records = session.scalars(
        select(OutcomeRecord)
        .where(
            OutcomeRecord.workspace_id == workspace.workspace_id,
            OutcomeRecord.project_id == str(project_id),
        )
        .order_by(OutcomeRecord.observed_at.desc(), OutcomeRecord.id.desc())
    ).all()
    return [_record_read(record) for record in records]


@router.get(
    "/projects/{project_id}/outcomes/prediction-status",
    response_model=OutcomePredictionStatus,
)
def prediction_status(
    project_id: UUID,
    workspace: OutcomeReadDep,
    session: SessionDep,
) -> OutcomePredictionStatus:
    get_project(session, workspace.workspace_id, project_id)
    count = session.scalar(
        select(func.count(func.distinct(OutcomeRecord.creative_version_hash))).where(
            OutcomeRecord.workspace_id == workspace.workspace_id,
            OutcomeRecord.consent.is_(True),
        )
    ) or 0
    return OutcomePredictionStatus(
        posted_videos_with_outcomes=count,
        prediction_available=count >= 100,
    )


@router.post(
    "/projects/{project_id}/outcomes/import",
    response_model=OutcomeCsvImportResponse,
)
def import_outcomes(
    project_id: UUID,
    payload: OutcomeCsvImportRequest,
    workspace: OutcomeWriteDep,
    session: SessionDep,
) -> OutcomeCsvImportResponse:
    project = get_project(session, workspace.workspace_id, project_id)
    if not payload.consent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "OUTCOME_CONSENT_REQUIRED",
                "message": "Consent is required before importing outcome records.",
            },
        )

    asset = session.scalar(
        select(Asset).where(
            Asset.workspace_id == workspace.workspace_id,
            Asset.project_id == project.id,
            Asset.id == str(payload.asset_id),
            Asset.category == AssetCategory.MAIN_VIDEO.value,
            Asset.deleted_at.is_(None),
        )
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "OUTCOME_VERSION_NOT_FOUND",
                "message": "The selected creative version is unavailable.",
            },
        )

    try:
        media_hash = hash_file(get_storage_backend().local_path(asset.storage_key))
    except (OSError, StorageError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "OUTCOME_MEDIA_UNAVAILABLE",
                "message": "The selected creative version media is unavailable.",
            },
        ) from error

    try:
        rows = parse_outcome_csv(
            payload.csv_text,
            expected_client_id=payload.client_id,
            expected_media_hash=media_hash,
            expected_version=asset.version,
            consent_granted=payload.consent,
            project_goal=project.objective,
            audience=project.audience,
            placements=project.platform_placement,
            platform_account=payload.platform_account,
            observation_horizon=payload.observation_horizon,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "OUTCOME_CSV_INVALID",
                "message": str(error),
            },
        ) from error

    job = session.scalar(
        select(ReviewJob)
        .where(
            ReviewJob.workspace_id == workspace.workspace_id,
            ReviewJob.project_id == project.id,
            ReviewJob.main_asset_id == asset.id,
        )
        .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
    )
    pre_release_findings: list[dict[str, object]] = []
    if job is not None:
        findings = session.scalars(
            select(Finding)
            .where(
                Finding.workspace_id == workspace.workspace_id,
                Finding.job_id == job.id,
            )
            .order_by(Finding.created_at, Finding.id)
        ).all()
        finding_ids = [finding.id for finding in findings]
        decisions = (
            session.scalars(
                select(ReviewerDecision).where(
                    ReviewerDecision.workspace_id == workspace.workspace_id,
                    ReviewerDecision.finding_id.in_(finding_ids),
                )
            ).all()
            if finding_ids
            else []
        )
        decision_by_finding = {decision.finding_id: decision for decision in decisions}
        evidence = (
            session.scalars(
                select(EvidenceRecord)
                .where(
                    EvidenceRecord.workspace_id == workspace.workspace_id,
                    EvidenceRecord.finding_id.in_(finding_ids),
                )
                .order_by(EvidenceRecord.start_seconds, EvidenceRecord.id)
            ).all()
            if finding_ids
            else []
        )
        evidence_by_finding: dict[str, list[dict[str, object]]] = {}
        for item in evidence:
            evidence_by_finding.setdefault(item.finding_id, []).append(
                {
                    "start_seconds": item.start_seconds,
                    "end_seconds": item.end_seconds,
                    "evidence_type": item.evidence_type,
                    "evidence_class": item.evidence_class,
                    "quote_or_observation": item.quote_or_observation,
                }
            )
        for finding in findings:
            decision = decision_by_finding.get(finding.id)
            pre_release_findings.append(
                {
                    "finding_id": finding.id,
                    "code": finding.code,
                    "category": finding.category,
                    "severity": finding.severity,
                    "title": finding.title,
                    "description": finding.description,
                    "suggested_fix": finding.suggested_fix,
                    "confidence": finding.confidence,
                    "rubric_version": finding.rubric_version,
                    "human_verification_required": finding.human_verification_required,
                    "speech_language": finding.speech_language,
                    "verification_status": finding.verification_status,
                    "decision": decision.decision if decision else None,
                    "decision_comment": decision.comment if decision else None,
                    "evidence": evidence_by_finding.get(finding.id, []),
                }
            )
    records: list[OutcomeRecord] = []
    for row in rows:
        record = OutcomeRecord(
            workspace_id=workspace.workspace_id,
            project_id=project.id,
            asset_id=asset.id,
            job_id=job.id if job else None,
            creative_version_hash=row.creative_version_hash,
            platform_account=row.platform_account,
            goal=row.goal,
            metric_definition=row.metric_definition,
            observation_horizon=row.observation_horizon,
            spend=row.spend,
            audience=row.audience,
            placements=row.placements,
            consent=row.consent,
            client_id=row.client_id,
            media_hash=row.media_hash,
            version=row.version,
            metric_name=row.metric_name,
            value_json=row.metric_value,
            pre_release_findings_json=pre_release_findings,
        )
        session.add(record)
        records.append(record)
    record_audit_event(
        session,
        workspace_id=workspace.workspace_id,
        actor_user_id=workspace.user_id,
        actor_email=workspace.email,
        action="outcome.csv_imported",
        entity_type="project",
        entity_id=project.id,
        details={
            "asset_id": asset.id,
            "job_id": job.id if job else None,
            "creative_version_hash": rows[0].creative_version_hash,
            "imported_metric_count": len(rows),
            "missing_metric_count": sum(
                row.metric_value.get("status") == "missing_metric" for row in rows
            ),
            "pre_release_finding_count": len(pre_release_findings),
        },
    )
    session.commit()
    for record in records:
        session.refresh(record)
    return OutcomeCsvImportResponse(
        imported_count=len(records),
        records=[_record_read(record) for record in records],
    )
