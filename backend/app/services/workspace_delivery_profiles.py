from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DeliveryProfileVersion
from app.services.delivery_qc import (
    DeliveryQCConfigurationError,
    DeliveryQCProfile,
    get_delivery_profile,
    list_delivery_profiles,
)


def list_delivery_profiles_for_workspace(
    session: Session,
    workspace_id: str,
) -> list[DeliveryQCProfile]:
    profiles = list_delivery_profiles()
    custom_rows = session.scalars(
        select(DeliveryProfileVersion)
        .where(
            DeliveryProfileVersion.workspace_id == workspace_id,
            DeliveryProfileVersion.active.is_(True),
        )
        .order_by(DeliveryProfileVersion.profile_id)
    ).all()
    custom = [
        DeliveryQCProfile.model_validate_profile(row.profile_json)
        for row in custom_rows
    ]
    profile_ids = {profile.profile_id for profile in profiles}
    if profile_ids.intersection(profile.profile_id for profile in custom):
        raise DeliveryQCConfigurationError(
            "A workspace delivery profile conflicts with a bundled profile ID."
        )
    return [*profiles, *custom]


def get_delivery_profile_for_workspace(
    session: Session,
    workspace_id: str,
    profile_id: str,
) -> DeliveryQCProfile:
    record = session.scalar(
        select(DeliveryProfileVersion).where(
            DeliveryProfileVersion.workspace_id == workspace_id,
            DeliveryProfileVersion.profile_id == profile_id,
            DeliveryProfileVersion.active.is_(True),
        )
    )
    if record is not None:
        return DeliveryQCProfile.model_validate_profile(record.profile_json)
    return get_delivery_profile(profile_id)
