import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import WorkspaceDep
from app.services.rubrics import (
    RubricConfigurationError,
    RubricProfile,
    list_rubric_profiles,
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
