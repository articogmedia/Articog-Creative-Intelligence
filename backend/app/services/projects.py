from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Project


def get_project(session: Session, workspace_id: str, project_id: UUID) -> Project:
    project = session.scalar(
        select(Project).where(
            Project.id == str(project_id),
            Project.workspace_id == workspace_id,
        )
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "PROJECT_NOT_FOUND"})
    return project
