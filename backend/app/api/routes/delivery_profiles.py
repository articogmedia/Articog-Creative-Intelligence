import logging

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import DeliveryProfileManageDep, DeliveryReadDep, SessionDep
from app.db.models import DeliveryProfileVersion
from app.services.audit import record_audit_event
from app.services.delivery_qc import (
    DeliveryQCConfigurationError,
    DeliveryQCProfile,
    get_delivery_profile,
)
from app.services.workspace_delivery_profiles import list_delivery_profiles_for_workspace


router = APIRouter(tags=["delivery profiles"])
logger = logging.getLogger("articog.api.delivery_profiles")


def _record_profile_audit(
    session: Session,
    user,
    action: str,
    profile_id: str,
    version_number: int | None = None,
) -> None:
    record_audit_event(
        session,
        workspace_id=user.workspace_id,
        actor_user_id=user.user_id,
        actor_email=user.email,
        action=action,
        entity_type="delivery_profile",
        entity_id=profile_id,
        details={"version": version_number},
    )


def _profile_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "DELIVERY_PROFILE_NOT_FOUND"},
    )


def _workspace_profile(
    session: Session,
    workspace_id: str,
    profile_id: str,
) -> DeliveryProfileVersion | None:
    return session.scalar(
        select(DeliveryProfileVersion).where(
            DeliveryProfileVersion.workspace_id == workspace_id,
            DeliveryProfileVersion.profile_id == profile_id,
            DeliveryProfileVersion.active.is_(True),
        )
    )


@router.get("/delivery-profiles", response_model=list[DeliveryQCProfile])
def read_delivery_profiles(
    workspace: DeliveryReadDep,
    session: SessionDep,
) -> list[DeliveryQCProfile]:
    try:
        profiles = list_delivery_profiles_for_workspace(session, workspace.workspace_id)
    except (DeliveryQCConfigurationError, ValueError, TypeError) as error:
        logger.exception("Could not load delivery QC profiles.")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "DELIVERY_PROFILE_CONFIGURATION_INVALID",
                "message": "Delivery QC profiles are not available.",
            },
        ) from error
    _record_profile_audit(session, workspace, "delivery_profile.listed", "workspace")
    session.commit()
    return profiles


@router.get("/delivery-profiles/{profile_id}", response_model=DeliveryQCProfile)
def read_delivery_profile(
    profile_id: str,
    workspace: DeliveryReadDep,
    session: SessionDep,
) -> DeliveryQCProfile:
    record = _workspace_profile(session, workspace.workspace_id, profile_id)
    try:
        profile = (
            DeliveryQCProfile.model_validate_profile(record.profile_json)
            if record is not None
            else get_delivery_profile(profile_id)
        )
    except FileNotFoundError as error:
        raise _profile_not_found() from error
    except (DeliveryQCConfigurationError, ValueError, TypeError) as error:
        logger.exception("Could not load delivery profile %s.", profile_id)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "DELIVERY_PROFILE_CONFIGURATION_INVALID",
                "message": "The selected delivery profile is not valid.",
            },
        ) from error
    _record_profile_audit(
        session,
        workspace,
        "delivery_profile.read",
        profile_id,
        record.version_number if record else None,
    )
    session.commit()
    return profile


@router.post(
    "/delivery-profiles",
    response_model=DeliveryQCProfile,
    status_code=status.HTTP_201_CREATED,
)
def create_delivery_profile(
    payload: DeliveryQCProfile,
    user: DeliveryProfileManageDep,
    session: SessionDep,
) -> DeliveryQCProfile:
    try:
        profile = DeliveryQCProfile.model_validate_profile(payload.model_dump(mode="json"))
        get_delivery_profile(profile.profile_id)
    except (ValueError, TypeError) as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "DELIVERY_PROFILE_INVALID"},
        ) from error
    except FileNotFoundError:
        pass
    except DeliveryQCConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail={"code": "DELIVERY_PROFILE_CONFIGURATION_INVALID"},
        ) from error
    else:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUILTIN_DELIVERY_PROFILE_READ_ONLY",
                "message": "Create a workspace profile with a different ID instead.",
            },
        )
    if _workspace_profile(session, user.workspace_id, profile.profile_id) is not None:
        raise HTTPException(status_code=409, detail={"code": "DELIVERY_PROFILE_ALREADY_EXISTS"})
    stored = profile.model_copy(
        update={"version": "1", "profile_version": 1, "workspace_managed": True}
    )
    row = DeliveryProfileVersion(
        workspace_id=user.workspace_id,
        profile_id=stored.profile_id,
        version_number=1,
        active=True,
        profile_json=stored.model_dump(mode="json"),
    )
    session.add(row)
    _record_profile_audit(session, user, "delivery_profile.created", stored.profile_id, 1)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DELIVERY_PROFILE_ALREADY_EXISTS"},
        ) from error
    session.refresh(row)
    return stored


@router.put(
    "/delivery-profiles/{profile_id}",
    response_model=DeliveryQCProfile,
)
def update_delivery_profile(
    profile_id: str,
    payload: DeliveryQCProfile,
    user: DeliveryProfileManageDep,
    session: SessionDep,
) -> DeliveryQCProfile:
    if profile_id != payload.profile_id:
        raise HTTPException(status_code=422, detail={"code": "DELIVERY_PROFILE_ID_MISMATCH"})
    current = _workspace_profile(session, user.workspace_id, profile_id)
    if current is None:
        try:
            get_delivery_profile(profile_id)
        except FileNotFoundError as error:
            raise _profile_not_found() from error
        except DeliveryQCConfigurationError as error:
            raise HTTPException(
                status_code=503,
                detail={"code": "DELIVERY_PROFILE_CONFIGURATION_INVALID"},
            ) from error
        raise HTTPException(
            status_code=409,
            detail={"code": "BUILTIN_DELIVERY_PROFILE_READ_ONLY"},
        )
    try:
        profile = DeliveryQCProfile.model_validate_profile(payload.model_dump(mode="json"))
    except (DeliveryQCConfigurationError, ValueError, TypeError) as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "DELIVERY_PROFILE_INVALID"},
        ) from error
    version_number = int(
        session.scalar(
            select(func.max(DeliveryProfileVersion.version_number)).where(
                DeliveryProfileVersion.workspace_id == user.workspace_id,
                DeliveryProfileVersion.profile_id == profile_id,
            )
        )
        or current.version_number
    ) + 1
    stored = profile.model_copy(
        update={
            "version": str(version_number),
            "profile_version": version_number,
            "workspace_managed": True,
        }
    )
    current.active = False
    next_version = DeliveryProfileVersion(
        workspace_id=user.workspace_id,
        profile_id=profile_id,
        version_number=version_number,
        active=True,
        profile_json=stored.model_dump(mode="json"),
    )
    session.add(next_version)
    _record_profile_audit(
        session,
        user,
        "delivery_profile.version_created",
        profile_id,
        version_number,
    )
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DELIVERY_PROFILE_VERSION_CONFLICT"},
        ) from error
    session.refresh(next_version)
    return stored


@router.delete(
    "/delivery-profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_delivery_profile(
    profile_id: str,
    user: DeliveryProfileManageDep,
    session: SessionDep,
) -> Response:
    record = _workspace_profile(session, user.workspace_id, profile_id)
    if record is None:
        try:
            get_delivery_profile(profile_id)
        except FileNotFoundError as error:
            raise _profile_not_found() from error
        except DeliveryQCConfigurationError as error:
            raise HTTPException(
                status_code=503,
                detail={"code": "DELIVERY_PROFILE_CONFIGURATION_INVALID"},
            ) from error
        raise HTTPException(
            status_code=409,
            detail={"code": "BUILTIN_DELIVERY_PROFILE_READ_ONLY"},
        )
    record.active = False
    _record_profile_audit(
        session,
        user,
        "delivery_profile.archived",
        profile_id,
        record.version_number,
    )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
