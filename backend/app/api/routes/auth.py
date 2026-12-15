from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import delete, select

from app.api.deps import CurrentUserDep, SessionDep
from app.core.config import get_settings
from app.core.security import SESSION_COOKIE_NAME, hash_session_token, validate_request_origin
from app.db.models import LoginAttempt, LoginSession, User, utc_now
from app.schemas.reviews import AuthLoginRead, AuthLoginRequest, AuthUserRead
from app.services.audit import record_audit_event
from app.services.auth import hash_password, normalize_email, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])
SESSION_DURATION = timedelta(hours=12)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_ATTEMPT_LIMIT = 5
_DUMMY_PASSWORD_HASH = hash_password("articog-invalid-password-verification")


def _login_key(email: str) -> str:
    return hashlib.sha256(f"email:{email}".encode("utf-8")).hexdigest()


def _recent_attempts(session: SessionDep, key_hash: str, now: datetime) -> list[datetime]:
    return list(
        session.scalars(
            select(LoginAttempt.created_at)
            .where(
                LoginAttempt.key_hash == key_hash,
                LoginAttempt.created_at >= now - LOGIN_WINDOW,
            )
            .order_by(LoginAttempt.created_at.desc())
            .limit(LOGIN_ATTEMPT_LIMIT)
        ).all()
    )


def _rate_limit_response(attempts: list[datetime], now: datetime) -> HTTPException | None:
    if len(attempts) < LOGIN_ATTEMPT_LIMIT:
        return None
    oldest = attempts[-1]
    if oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=timezone.utc)
    else:
        oldest = oldest.astimezone(timezone.utc)
    retry_after = max(1, int((LOGIN_WINDOW - (now - oldest)).total_seconds()))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": "LOGIN_RATE_LIMITED", "message": "Too many login attempts. Try again later."},
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/login", response_model=AuthLoginRead)
def login(
    payload: AuthLoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
) -> AuthLoginRead:
    validate_request_origin(request)
    email = normalize_email(payload.email)
    key_hash = _login_key(email)
    now = utc_now()
    attempts = _recent_attempts(session, key_hash, now)
    rate_limit_error = _rate_limit_response(attempts, now)
    if rate_limit_error is not None:
        raise rate_limit_error

    matching_users = session.scalars(
        select(User).where(User.email == email).limit(2)
    ).all()
    user = matching_users[0] if len(matching_users) == 1 else None
    password_hash = user.password_hash if user is not None and user.is_active else _DUMMY_PASSWORD_HASH
    password_valid = verify_password(payload.password, password_hash)
    if user is None or not user.is_active or not password_valid:
        session.add(LoginAttempt(key_hash=key_hash, created_at=now))
        session.commit()
        latest_attempts = _recent_attempts(session, key_hash, now)
        rate_limit_error = _rate_limit_response(latest_attempts, now)
        if rate_limit_error is not None:
            raise rate_limit_error
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_CREDENTIALS", "message": "Email or password is incorrect."},
        )

    session.execute(delete(LoginAttempt).where(LoginAttempt.key_hash == key_hash))
    raw_token = secrets.token_urlsafe(32)
    login_session = LoginSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        created_at=now,
        expires_at=now + SESSION_DURATION,
    )
    session.add(login_session)
    record_audit_event(
        session,
        workspace_id=user.workspace_id,
        actor_user_id=user.id,
        actor_email=user.email,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
    )
    session.commit()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=int(SESSION_DURATION.total_seconds()),
        expires=now + SESSION_DURATION,
        path="/",
        secure=get_settings().environment.casefold() == "production",
        httponly=True,
        samesite="lax",
    )
    return AuthLoginRead(user=AuthUserRead.model_validate(user))


@router.get("/me", response_model=AuthUserRead)
def get_current_user(user: CurrentUserDep) -> AuthUserRead:
    return AuthUserRead(
        id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        workspace_id=user.workspace_id,
        role=user.role,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(user: CurrentUserDep, session: SessionDep, response: Response) -> Response:
    login_session = session.get(LoginSession, user.session_id)
    if login_session is not None:
        session.delete(login_session)
        session.commit()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=get_settings().environment.casefold() == "production",
        httponly=True,
        samesite="lax",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
