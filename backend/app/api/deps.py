from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.permissions import Permission, require_permission
from app.core.security import (
    AuthenticatedUser,
    require_user,
)
from app.db.session import get_session

CurrentUserDep = Annotated[AuthenticatedUser, Depends(require_user)]
WorkspaceDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.WORKSPACE_READ)),
]
ProjectCreateDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.PROJECT_CREATE)),
]
ProjectContextDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.PROJECT_CONTEXT_EDIT)),
]
AssetUploadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ASSET_UPLOAD)),
]
AssetValidateDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ASSET_VALIDATE)),
]
AssetReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ASSET_READ)),
]
AssetDeleteDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ASSET_DELETE)),
]
ReviewStartDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.REVIEW_START)),
]
ReviewReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.REVIEW_READ)),
]
ReviewControlDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.REVIEW_CONTROL)),
]
RegenerationManageDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.AI_REGENERATION_MANAGE)),
]
CreativeDirectorDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ARTISTIC_APPROVE)),
]
FindingResolveDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.FINDING_RESOLVE)),
]
RightsClearDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RIGHTS_CLEAR)),
]
OutcomeReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.OUTCOME_READ)),
]
OutcomeWriteDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.OUTCOME_WRITE)),
]
DeliveryReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.DELIVERY_READ)),
]
DeliveryProfileManageDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.DELIVERY_PROFILE_MANAGE)),
]
ClientReportManageDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.CLIENT_REPORT_MANAGE)),
]
RetentionManageDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RETENTION_MANAGE)),
]
AuditReadDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.AUDIT_READ)),
]
FilmConsentRecordDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.FILM_CONSENT_RECORD)),
]
FilmSceneManageDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.FILM_SCENE_MANAGE)),
]
FilmSceneAdjudicateDep = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.FILM_SCENE_ADJUDICATE)),
]
SessionDep = Annotated[Session, Depends(get_session)]
