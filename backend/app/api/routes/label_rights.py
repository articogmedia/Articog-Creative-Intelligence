from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import RightsClearDep, SessionDep, WorkspaceDep
from app.db.models import ConsentRecord, Project
from app.schemas.reviews import (
    AIGeneratedContentStatus,
    LabelRightsChecklistData,
    LabelRightsChecklistRead,
    RightsCheckStatus,
)
from app.services.approvals import invalidate_project_approval
from app.services.ai_label_guidance import derive_ai_label_guidance
from app.services.projects import get_project

router = APIRouter(tags=["label and rights"])
CHECKLIST_CONSENT_TYPE = "label_rights_checklist"


def _is_checklist_complete(checklist: LabelRightsChecklistData) -> bool:
    if checklist.ai_generated_content == AIGeneratedContentStatus.NOT_CHECKED:
        return False
    return all(
        status != RightsCheckStatus.NOT_CHECKED
        for status in checklist.model_dump().values()
        if isinstance(status, RightsCheckStatus)
    )


def _read_checklist(
    project: Project,
    record: ConsentRecord | None,
) -> LabelRightsChecklistRead:
    checklist = (
        LabelRightsChecklistData.model_validate(record.details_json)
        if record is not None and record.details_json is not None
        else LabelRightsChecklistData()
    )
    return LabelRightsChecklistRead(
        project_id=UUID(project.id),
        checklist=checklist,
        complete=_is_checklist_complete(checklist),
        guidance=derive_ai_label_guidance(project, checklist),
    )


def _get_checklist_record(
    workspace_id: str,
    project_id: UUID,
    session: SessionDep,
) -> ConsentRecord | None:
    return session.scalar(
        select(ConsentRecord).where(
            ConsentRecord.workspace_id == workspace_id,
            ConsentRecord.project_id == str(project_id),
            ConsentRecord.consent_type == CHECKLIST_CONSENT_TYPE,
        )
    )


@router.get(
    "/projects/{project_id}/label-rights-checklist",
    response_model=LabelRightsChecklistRead,
)
def get_label_rights_checklist(
    project_id: UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> LabelRightsChecklistRead:
    project = get_project(session, workspace.workspace_id, project_id)
    record = _get_checklist_record(workspace.workspace_id, UUID(project.id), session)
    return _read_checklist(project, record)


@router.patch(
    "/projects/{project_id}/label-rights-checklist",
    response_model=LabelRightsChecklistRead,
)
def save_label_rights_checklist(
    project_id: UUID,
    checklist: LabelRightsChecklistData,
    workspace: RightsClearDep,
    session: SessionDep,
) -> LabelRightsChecklistRead:
    project = get_project(session, workspace.workspace_id, project_id)
    record = _get_checklist_record(workspace.workspace_id, UUID(project.id), session)
    is_complete = _is_checklist_complete(checklist)
    if record is None:
        record = ConsentRecord(
            workspace_id=workspace.workspace_id,
            project_id=project.id,
            consent_type=CHECKLIST_CONSENT_TYPE,
            granted=is_complete,
            details_json=checklist.model_dump(mode="json"),
        )
        session.add(record)
    else:
        details = checklist.model_dump(mode="json")
        if record.details_json != details:
            invalidate_project_approval(session, workspace.workspace_id, project.id)
        record.granted = is_complete
        record.details_json = details
    session.commit()
    session.refresh(record)
    return _read_checklist(project, record)
