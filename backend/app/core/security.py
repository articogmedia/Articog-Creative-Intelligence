from dataclasses import dataclass
import hashlib

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import LoginSession, User
from app.db.models import utc_now
from app.db.session import get_session

SESSION_COOKIE_NAME = "articog_session"


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    workspace_id: str
    email: str
    display_name: str
    role: str
    session_id: str


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_request_origin(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().allowed_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ORIGIN_NOT_ALLOWED", "message": "The request origin is not allowed."},
        )


def require_user(
    request: Request,
    session: Session = Depends(get_session),
) -> AuthenticatedUser:
    validate_request_origin(request)
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise _authentication_required()

    record = session.execute(
        select(LoginSession, User)
        .join(User, User.id == LoginSession.user_id)
        .where(
            LoginSession.token_hash == hash_session_token(token),
            LoginSession.expires_at > utc_now(),
            User.is_active.is_(True),
        )
    ).first()
    if record is None:
        raise _authentication_required()
    login_session, user = record
    return AuthenticatedUser(
        user_id=user.id,
        workspace_id=user.workspace_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        session_id=login_session.id,
    )


def require_reviewer(
    user: AuthenticatedUser = Depends(require_user),
) -> AuthenticatedUser:
    if user.role not in {"reviewer", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "REVIEWER_ROLE_REQUIRED", "message": "A reviewer or admin role is required."},
        )
    return user


def require_admin(
    user: AuthenticatedUser = Depends(require_user),
) -> AuthenticatedUser:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ADMIN_ROLE_REQUIRED", "message": "An admin role is required."},
        )
    return user


def _authentication_required() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "AUTH_REQUIRED", "message": "A valid user session is required."},
    )
