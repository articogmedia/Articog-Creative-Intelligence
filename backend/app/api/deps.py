from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.security import (
    AuthenticatedUser,
    require_admin,
    require_reviewer,
    require_user,
)
from app.db.session import get_session

WorkspaceDep = Annotated[AuthenticatedUser, Depends(require_user)]
CurrentUserDep = WorkspaceDep
ReviewerDep = Annotated[AuthenticatedUser, Depends(require_reviewer)]
AdminDep = Annotated[AuthenticatedUser, Depends(require_admin)]
SessionDep = Annotated[Session, Depends(get_session)]
