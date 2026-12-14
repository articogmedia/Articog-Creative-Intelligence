from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ReviewApproval


def invalidate_project_approval(
    session: Session,
    workspace_id: str,
    project_id: str,
) -> None:
    approval = session.scalar(
        select(ReviewApproval).where(
            ReviewApproval.workspace_id == workspace_id,
            ReviewApproval.project_id == project_id,
        )
    )
    if approval is not None:
        session.delete(approval)
