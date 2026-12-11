from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Asset, Finding, Project, ReviewJob
from app.schemas.reviews import ProjectContextUpdate, ProjectCreateRequest, ProjectListItem, ProjectRead
from app.services.projects import get_project

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectListItem])
def list_projects(
    workspace: WorkspaceDep,
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[ProjectListItem]:
    projects = session.scalars(
        select(Project)
        .where(Project.workspace_id == workspace.workspace_id)
        .order_by(Project.created_at.desc())
        .limit(limit)
    ).all()
    result: list[ProjectListItem] = []
    for project in projects:
        latest_job = session.scalar(
            select(ReviewJob)
            .where(
                ReviewJob.workspace_id == workspace.workspace_id,
                ReviewJob.project_id == project.id,
            )
            .order_by(ReviewJob.created_at.desc())
        )
        reference_count = session.scalar(
            select(func.count(Asset.id)).where(
                Asset.workspace_id == workspace.workspace_id,
                Asset.project_id == project.id,
                Asset.category != "main_video",
            )
        )
        has_must_fix = (
            session.scalar(
                select(Finding.id)
                .where(
                    Finding.workspace_id == workspace.workspace_id,
                    Finding.job_id == latest_job.id,
                    Finding.severity == "must_fix",
                )
                .limit(1)
            )
            is not None
            if latest_job is not None
            else False
        )
        result.append(
            ProjectListItem(
                id=project.id,
                name=project.name,
                video_type=project.video_type,
                created_at=project.created_at,
                latest_job_id=latest_job.id if latest_job is not None else None,
                latest_job_status=latest_job.status if latest_job is not None else None,
                latest_job_has_must_fix=has_must_fix,
                reference_count=reference_count or 0,
            )
        )
    return result


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    response: Response,
    workspace: WorkspaceDep,
    session: SessionDep,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> Project:
    existing = session.scalar(
        select(Project).where(
            Project.workspace_id == workspace.workspace_id,
            Project.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        proposed = payload.model_dump(exclude={"video_type"})
        if existing.video_type != payload.video_type.value or any(
            getattr(existing, field) != value for field, value in proposed.items()
        ):
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT"})
        response.status_code = status.HTTP_200_OK
        return existing

    project = Project(
        workspace_id=workspace.workspace_id,
        idempotency_key=idempotency_key,
        **payload.model_dump(exclude={"video_type"}),
        video_type=payload.video_type.value,
    )
    session.add(project)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalar(
            select(Project).where(
                Project.workspace_id == workspace.workspace_id,
                Project.idempotency_key == idempotency_key,
            )
        )
        if existing is None:
            raise HTTPException(status_code=409, detail={"code": "PROJECT_CONFLICT"})
        response.status_code = status.HTTP_200_OK
        return existing
    session.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def read_project(project_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> Project:
    return get_project(session, workspace.workspace_id, project_id)


@router.patch("/{project_id}/context", response_model=ProjectRead)
def update_context(
    project_id: UUID,
    payload: ProjectContextUpdate,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> Project:
    project = get_project(session, workspace.workspace_id, project_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    session.commit()
    session.refresh(project)
    return project
