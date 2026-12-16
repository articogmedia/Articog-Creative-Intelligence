from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import AuditReadDep, SessionDep
from app.db.models import AuditLog
from app.schemas.reviews import AuditLogListRead

router = APIRouter(prefix="/audit-logs", tags=["audit log"])


@router.get("", response_model=AuditLogListRead)
def list_audit_events(
    admin: AuditReadDep,
    session: SessionDep,
    limit: int = Query(default=100, ge=1, le=200),
) -> AuditLogListRead:
    records = session.scalars(
        select(AuditLog)
        .where(AuditLog.workspace_id == admin.workspace_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    ).all()
    return AuditLogListRead(events=records)
