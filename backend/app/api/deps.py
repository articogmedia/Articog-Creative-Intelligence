from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedWorkspace, require_workspace
from app.db.session import get_session

WorkspaceDep = Annotated[AuthenticatedWorkspace, Depends(require_workspace)]
SessionDep = Annotated[Session, Depends(get_session)]
