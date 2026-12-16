from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import OutcomeReadDep, OutcomeWriteDep, SessionDep
from app.db.models import Asset, OutcomeRecord, ReviewJob
from app.schemas.reviews import (
    AssetCategory,
    OutcomeCsvImportRequest,
    OutcomeCsvImportResponse,
    OutcomePredictionStatus,
    OutcomeRecordRead,
)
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
        )
        session.add(record)
        records.append(record)
    session.commit()
    for record in records:
        session.refresh(record)
    return OutcomeCsvImportResponse(
        imported_count=len(records),
        records=[_record_read(record) for record in records],
    )
