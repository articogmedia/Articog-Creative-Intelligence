import logging

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import CreativeDirectorDep, SessionDep, WorkspaceDep
from app.services.audit import record_audit_event
from app.services.rubrics import (
    RubricConfigurationError,
    RubricProfile,
    SUPPORTED_RUBRIC_IDS,
    list_rubric_profiles,
    remove_rubric_version,
    save_new_rubric_version,
)


logger = logging.getLogger("articog.api.rubrics")
router = APIRouter(prefix="/rubrics", tags=["rubrics"])


@router.get("", response_model=list[RubricProfile])
def read_rubrics(workspace: WorkspaceDep) -> list[RubricProfile]:
    del workspace
    try:
        return list_rubric_profiles()
    except RubricConfigurationError as error:
        logger.exception("Could not load review rubric configuration.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "RUBRIC_CONFIGURATION_INVALID",
                "message": "Review rubric configuration is invalid; correct the JSON files and restart the API.",
            },
        ) from error


@router.post(
    "/{rubric_id}/versions",
    response_model=RubricProfile,
    status_code=status.HTTP_201_CREATED,
)
def create_rubric_version(
    rubric_id: str,
    rubric: RubricProfile,
    reviewer: CreativeDirectorDep,
    session: SessionDep,
) -> RubricProfile:
    if rubric_id not in SUPPORTED_RUBRIC_IDS or rubric.rubric_id != rubric_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "RUBRIC_ID_MISMATCH",
                "message": "The rubric ID in the path and request must match.",
            },
        )
    try:
        versioned = save_new_rubric_version(rubric)
    except RubricConfigurationError as error:
        logger.exception("Could not save a new review rubric version.")
        is_conflict = "already exists" in str(error)
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
                if is_conflict
                else status.HTTP_503_SERVICE_UNAVAILABLE
            ),
            detail={
                "code": "RUBRIC_VERSION_CONFLICT" if is_conflict else "RUBRIC_SAVE_FAILED",
                "message": (
                    "A new rubric version could not be created."
                    if not is_conflict
                    else "A rubric version with that number already exists."
                ),
            },
        ) from error
    try:
        record_audit_event(
            session,
            workspace_id=reviewer.workspace_id,
            actor_user_id=reviewer.user_id,
            actor_email=reviewer.email,
            action="rubric.version_created",
            entity_type="rubric",
            entity_id=f"{versioned.rubric_id}.v{versioned.version}",
            details={
                "rubric_id": versioned.rubric_id,
                "version": versioned.version,
            },
        )
        session.commit()
    except SQLAlchemyError as error:
        session.rollback()
        remove_rubric_version(versioned.rubric_id, versioned.version)
        logger.exception("Could not audit the newly created rubric version.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "RUBRIC_AUDIT_FAILED",
                "message": "The new rubric version could not be audited and was not retained.",
            },
        ) from error
    return versioned
