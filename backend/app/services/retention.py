from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Asset, AssetDeletionLog, Project, ReviewJob, utc_now
from app.services.audit import record_audit_event
from app.services.uploads import delete_storage_file

logger = logging.getLogger("articog.retention")


@dataclass(frozen=True)
class RetentionCandidate:
    asset_id: str
    project_id: str
    category: str
    uploaded_at: datetime
    retention_days: int


@dataclass(frozen=True)
class RetentionCleanupResult:
    dry_run: bool
    candidates: list[RetentionCandidate]
    deleted_count: int


def cleanup_expired_assets(
    session: Session,
    *,
    now: datetime | None = None,
    dry_run: bool = True,
) -> RetentionCleanupResult:
    reference_time = _utc(now or utc_now())
    active_project_ids = set(
        session.scalars(
            select(ReviewJob.project_id).where(ReviewJob.status.in_(("queued", "running")))
        ).all()
    )
    assets = session.execute(
        select(Asset, Project)
        .join(Project, Project.id == Asset.project_id)
        .where(
            Asset.deleted_at.is_(None),
            Asset.workspace_id == Project.workspace_id,
        )
    ).all()
    candidates = [
        RetentionCandidate(
            asset_id=asset.id,
            project_id=project.id,
            category=asset.category,
            uploaded_at=asset.created_at,
            retention_days=project.retention_days,
        )
        for asset, project in assets
        if project.id not in active_project_ids
        and _utc(asset.created_at) + timedelta(days=project.retention_days) <= reference_time
    ]
    if dry_run:
        logger.info("Retention dry run found %d expired assets.", len(candidates))
        return RetentionCleanupResult(dry_run=True, candidates=candidates, deleted_count=0)

    candidate_ids = {candidate.asset_id for candidate in candidates}
    deleted_count = _delete_candidates(
        session,
        [(asset, project.retention_days) for asset, project in assets if asset.id in candidate_ids],
        reason="retention",
        user_id=None,
        deleted_at=reference_time,
    )
    return RetentionCleanupResult(
        dry_run=False,
        candidates=candidates,
        deleted_count=deleted_count,
    )


def manually_delete_project_assets(
    session: Session,
    project: Project,
    user_id: str,
    *,
    now: datetime | None = None,
) -> int:
    assets = session.scalars(
        select(Asset).where(
            Asset.project_id == project.id,
            Asset.workspace_id == project.workspace_id,
            Asset.deleted_at.is_(None),
        )
    ).all()
    return _delete_candidates(
        session,
        [(asset, project.retention_days) for asset in assets],
        reason="manual",
        user_id=user_id,
        deleted_at=_utc(now or utc_now()),
    )


def manually_delete_asset(
    session: Session,
    asset: Asset,
    retention_days: int,
    user_id: str,
    *,
    now: datetime | None = None,
) -> int:
    return _delete_candidates(
        session,
        [(asset, retention_days)],
        reason="manual",
        user_id=user_id,
        deleted_at=_utc(now or utc_now()),
    )


def _delete_candidates(
    session: Session,
    candidates: list[tuple[Asset, int]],
    *,
    reason: str,
    user_id: str | None,
    deleted_at: datetime,
) -> int:
    for asset, retention_days in candidates:
        delete_storage_file(asset.storage_key)
        asset.deleted_at = deleted_at
        session.add(
            AssetDeletionLog(
                workspace_id=asset.workspace_id,
                project_id=asset.project_id,
                asset_id=asset.id,
                asset_category=asset.category,
                uploaded_at=asset.created_at,
                deleted_at=deleted_at,
                retention_days=retention_days,
                reason=reason,
                deleted_by_user_id=user_id,
            )
        )
        record_audit_event(
            session,
            workspace_id=asset.workspace_id,
            actor_user_id=user_id,
            action="asset.deleted",
            entity_type="asset",
            entity_id=asset.id,
            details={
                "project_id": asset.project_id,
                "category": asset.category,
                "reason": reason,
            },
        )
        logger.info(
            "Deleted project asset content.",
            extra={
                "asset_id": asset.id,
                "project_id": asset.project_id,
                "reason": reason,
                "user_id": user_id,
            },
        )
    if candidates:
        session.commit()
    return len(candidates)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
