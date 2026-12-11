import hmac
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedWorkspace:
    workspace_id: str


def require_workspace(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedWorkspace:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "A valid bearer token is required."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return workspace_for_token(credentials.credentials)


def workspace_for_token(token: str) -> AuthenticatedWorkspace:
    configured_tokens = get_settings().api_tokens
    if not configured_tokens:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "AUTH_NOT_CONFIGURED", "message": "API authentication is not configured."},
        )
    workspace_id: str | None = None
    for configured_token, workspace in configured_tokens.items():
        if hmac.compare_digest(token, configured_token):
            workspace_id = workspace
    if workspace_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "The provided bearer token is invalid."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthenticatedWorkspace(workspace_id=workspace_id)
