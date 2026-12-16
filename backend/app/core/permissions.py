from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.core.security import AuthenticatedUser, require_user
from app.schemas.reviews import UserRole


class Permission(StrEnum):
    WORKSPACE_READ = "workspace.read"
    PROJECT_CREATE = "project.create"
    PROJECT_CONTEXT_EDIT = "project.context.edit"
    PROJECT_OBJECTIVE_EDIT = "project.objective.edit"
    PROJECT_BRIEF_EDIT = "project.brief.edit"
    ASSET_UPLOAD = "asset.upload"
    ASSET_VALIDATE = "asset.validate"
    ASSET_READ = "asset.read"
    ASSET_DELETE = "asset.delete"
    REVIEW_START = "review.start"
    REVIEW_READ = "review.read"
    REVIEW_CONTROL = "review.control"
    AI_REGENERATION_MANAGE = "ai_regeneration.manage"
    RUBRIC_READ = "rubric.read"
    RUBRIC_MANAGE = "rubric.manage"
    FINDING_RESOLVE = "finding.resolve"
    ARTISTIC_APPROVE = "review.approve"
    RIGHTS_READ = "rights.read"
    RIGHTS_CLEAR = "rights.clear"
    OUTCOME_READ = "outcome.read"
    OUTCOME_WRITE = "outcome.write"
    DELIVERY_READ = "delivery.read"
    DELIVERY_VERIFY = "delivery.verify"
    DELIVERY_PROFILE_MANAGE = "delivery_profile.manage"
    CLIENT_REPORT_READ = "client_report.read"
    CLIENT_REPORT_MANAGE = "client_report.manage"
    RETENTION_MANAGE = "retention.manage"
    AUDIT_READ = "audit.read"
    ADMIN_MANAGE = "admin.manage"
    FILM_CONSENT_RECORD = "film.consent.record"
    FILM_SCENE_MANAGE = "film.scene.manage"
    FILM_SCENE_ADJUDICATE = "film.scene.adjudicate"


_INTERNAL_READ = frozenset(
    {
        Permission.WORKSPACE_READ,
        Permission.ASSET_READ,
        Permission.REVIEW_READ,
        Permission.RUBRIC_READ,
        Permission.RIGHTS_READ,
    }
)

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.ADMIN: frozenset(Permission),
    UserRole.PRODUCER: _INTERNAL_READ
    | frozenset(
        {
            Permission.PROJECT_CREATE,
            Permission.PROJECT_CONTEXT_EDIT,
            Permission.PROJECT_OBJECTIVE_EDIT,
            Permission.PROJECT_BRIEF_EDIT,
            Permission.ASSET_UPLOAD,
            Permission.ASSET_VALIDATE,
            Permission.REVIEW_START,
            Permission.REVIEW_CONTROL,
            Permission.FILM_CONSENT_RECORD,
            Permission.FILM_SCENE_MANAGE,
            Permission.RIGHTS_CLEAR,
            Permission.DELIVERY_READ,
            Permission.CLIENT_REPORT_MANAGE,
        }
    ),
    UserRole.CREATIVE_DIRECTOR: _INTERNAL_READ
    | frozenset(
        {
            Permission.REVIEW_START,
            Permission.REVIEW_CONTROL,
            Permission.AI_REGENERATION_MANAGE,
            Permission.FILM_SCENE_MANAGE,
            Permission.FILM_SCENE_ADJUDICATE,
            Permission.RUBRIC_MANAGE,
            Permission.FINDING_RESOLVE,
            Permission.ARTISTIC_APPROVE,
            Permission.DELIVERY_READ,
            Permission.CLIENT_REPORT_MANAGE,
        }
    ),
    UserRole.EDITOR: _INTERNAL_READ
    | frozenset(
        {
            Permission.ASSET_UPLOAD,
            Permission.ASSET_VALIDATE,
            Permission.REVIEW_START,
            Permission.REVIEW_CONTROL,
            Permission.FINDING_RESOLVE,
            Permission.FILM_SCENE_MANAGE,
        }
    ),
    UserRole.MARKETER: _INTERNAL_READ
    | frozenset(
        {
            Permission.PROJECT_CONTEXT_EDIT,
            Permission.PROJECT_OBJECTIVE_EDIT,
            Permission.OUTCOME_READ,
            Permission.OUTCOME_WRITE,
        }
    ),
    UserRole.QC_LEAD: _INTERNAL_READ
    | frozenset(
        {
            Permission.ASSET_VALIDATE,
            Permission.DELIVERY_READ,
            Permission.DELIVERY_VERIFY,
            Permission.DELIVERY_PROFILE_MANAGE,
        }
    ),
    UserRole.LEGAL_REVIEWER: _INTERNAL_READ
    | frozenset(
        {
            Permission.RIGHTS_CLEAR,
            Permission.FINDING_RESOLVE,
        }
    ),
    UserRole.CLIENT: frozenset({Permission.CLIENT_REPORT_READ}),
}

_LEGACY_ROLE_ALIASES = {"reviewer": UserRole.CREATIVE_DIRECTOR.value}


def has_permission(role: str | UserRole, permission: Permission) -> bool:
    role_value = role.value if isinstance(role, UserRole) else role
    role_value = _LEGACY_ROLE_ALIASES.get(role_value, role_value)
    try:
        normalized_role = UserRole(role_value)
    except ValueError:
        return False
    return permission in ROLE_PERMISSIONS[normalized_role]


def require_permission(permission: Permission):
    def authorize(
        user: Annotated[AuthenticatedUser, Depends(require_user)],
    ) -> AuthenticatedUser:
        if not has_permission(user.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "ROLE_PERMISSION_REQUIRED",
                    "permission": permission.value,
                },
            )
        return user

    return authorize
