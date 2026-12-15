from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User


def record_audit_event(
    session: Session,
    *,
    workspace_id: str,
    action: str,
    entity_type: str,
    entity_id: str | None,
    actor_user_id: str | None = None,
    actor_email: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    actor = session.get(User, actor_user_id) if actor_user_id else None
    session.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            actor_email=actor_email or (actor.email if actor else "system"),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details_json=details or {},
        )
    )
