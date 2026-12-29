from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import (
    AssetDeleteDep,
    AssetReadDep,
    AssetUploadDep,
    AssetValidateDep,
    SessionDep,
)
from app.core.config import get_settings
from app.db.models import Asset, ProjectReference
from app.schemas.reviews import AssetCategory, AssetRead, SignedAssetUrl, VideoValidationRead
from app.services.approvals import invalidate_project_approval
from app.services.media.ffmpeg import probe_video
from app.services.projects import get_project
from app.services.retention import manually_delete_asset
from app.services.storage import StorageError, get_storage_backend
from app.services.uploads import delete_storage_file, store_upload

router = APIRouter(tags=["assets"])
SIGNED_URL_TTL_SECONDS = 300


def _read_asset(asset_id: UUID, workspace_id: str, session: SessionDep) -> Asset:
    asset = session.scalar(
        select(Asset).where(
            Asset.id == str(asset_id),
            Asset.workspace_id == workspace_id,
            Asset.deleted_at.is_(None),
        )
    )
    if asset is None:
        raise HTTPException(status_code=404, detail={"code": "ASSET_NOT_FOUND"})
    return asset


@router.post(
    "/projects/{project_id}/assets",
    response_model=AssetRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_asset(
    project_id: UUID,
    workspace: AssetUploadDep,
    session: SessionDep,
    category: AssetCategory = Form(...),
    upload: UploadFile = File(...),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> Asset:
    project = get_project(session, workspace.workspace_id, project_id)
    existing = session.scalar(
        select(Asset).where(
            Asset.workspace_id == workspace.workspace_id,
            Asset.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        await upload.close()
        if existing.project_id != project.id or existing.category != category.value:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT"})
        if existing.deleted_at is not None:
            raise HTTPException(
                status_code=410,
                detail={"code": "ASSET_CONTENT_EXPIRED", "message": "The asset content has been deleted."},
            )
        return existing

    storage_key, size_bytes, filename, media_type = await store_upload(
        upload, category, workspace.workspace_id, project.id
    )
    version = 1
    if category == AssetCategory.MAIN_VIDEO:
        latest_version = session.scalar(
            select(func.max(Asset.version)).where(
                Asset.workspace_id == workspace.workspace_id,
                Asset.project_id == project.id,
                Asset.category == AssetCategory.MAIN_VIDEO.value,
            )
        )
        version = (latest_version or 0) + 1
    asset = Asset(
        workspace_id=workspace.workspace_id,
        project_id=project.id,
        idempotency_key=idempotency_key,
        category=category.value,
        original_filename=filename,
        storage_key=storage_key,
        media_type=media_type,
        size_bytes=size_bytes,
        version=version,
    )
    session.add(asset)
    session.flush()
    if category == AssetCategory.MAIN_VIDEO and version > 1:
        invalidate_project_approval(session, workspace.workspace_id, project.id)
    if category != AssetCategory.MAIN_VIDEO:
        session.add(
            ProjectReference(
                workspace_id=workspace.workspace_id,
                project_id=project.id,
                asset_id=asset.id,
                reference_type=category.value,
            )
        )
    try:
        session.commit()
    except Exception:
        session.rollback()
        delete_storage_file(storage_key)
        raise
    session.refresh(asset)
    return asset


@router.post("/assets/{asset_id}/validate-video", response_model=VideoValidationRead)
def validate_video(asset_id: UUID, workspace: AssetValidateDep, session: SessionDep) -> dict:
    asset = _read_asset(asset_id, workspace.workspace_id, session)
    if asset.category not in {
        AssetCategory.MAIN_VIDEO.value,
        AssetCategory.REFERENCE_MASTER.value,
    }:
        raise HTTPException(status_code=422, detail={"code": "NOT_A_VIDEO_ASSET"})
    try:
        path = get_storage_backend(get_settings()).local_path(asset.storage_key)
    except StorageError as error:
        raise HTTPException(
            status_code=503,
            detail={"code": "ASSET_STORAGE_UNAVAILABLE"},
        ) from error
    metadata = probe_video(path)
    asset.validated = True
    asset.metadata_json = metadata
    session.commit()
    return {"asset_id": asset.id, "valid": True, **metadata}


@router.get("/assets/{asset_id}/signed-url", response_model=SignedAssetUrl)
def create_signed_asset_url(
    asset_id: UUID,
    workspace: AssetReadDep,
    session: SessionDep,
    inline: bool = Query(default=False),
) -> SignedAssetUrl:
    settings = get_settings()
    if len(settings.asset_signing_secret) < 32:
        raise HTTPException(
            status_code=503,
            detail={"code": "ASSET_SIGNER_NOT_CONFIGURED", "message": "Signed asset access is not configured."},
        )
    asset = _read_asset(asset_id, workspace.workspace_id, session)
    try:
        storage = get_storage_backend(settings)
        create_signed_url = getattr(storage, "create_signed_url", None)
        if callable(create_signed_url):
            signed_url = create_signed_url(
                asset.storage_key,
                SIGNED_URL_TTL_SECONDS,
                asset.original_filename,
                inline=inline,
            )
            if signed_url is not None:
                url, expires_at = signed_url
                return SignedAssetUrl(url=url, expires_at=expires_at)
    except StorageError as error:
        raise HTTPException(
            status_code=503,
            detail={"code": "ASSET_STORAGE_UNAVAILABLE"},
        ) from error
    expiry = int((datetime.now(timezone.utc) + timedelta(seconds=SIGNED_URL_TTL_SECONDS)).timestamp())
    message = (
        f"{asset.id}.{workspace.workspace_id}.{expiry}"
        f"{'.inline' if inline else ''}"
    ).encode()
    signature = hmac.new(settings.asset_signing_secret.encode(), message, hashlib.sha256).hexdigest()
    query = {
        "workspace": workspace.workspace_id,
        "expires": expiry,
        "signature": signature,
    }
    if inline:
        query["inline"] = "true"
    return SignedAssetUrl(
        url=f"/api/v1/assets/{asset.id}/download?{urlencode(query)}",
        expires_at=datetime.fromtimestamp(expiry, tz=timezone.utc),
    )


@router.get("/assets/{asset_id}/download")
def download_asset(
    asset_id: UUID,
    user: AssetReadDep,
    session: SessionDep,
    workspace_id: str | None = Query(default=None, alias="workspace"),
    expires: int | None = None,
    signature: str | None = None,
    inline: bool = Query(default=False),
) -> FileResponse:
    settings = get_settings()
    if (
        workspace_id != user.workspace_id
        or expires is None
        or signature is None
        or len(settings.asset_signing_secret) < 32
        or expires < int(datetime.now(timezone.utc).timestamp())
        or expires > int(datetime.now(timezone.utc).timestamp()) + SIGNED_URL_TTL_SECONDS
    ):
        raise HTTPException(status_code=403, detail={"code": "SIGNED_URL_INVALID"})
    message = (
        f"{asset_id}.{workspace_id}.{expires}"
        f"{'.inline' if inline else ''}"
    ).encode()
    expected = hmac.new(settings.asset_signing_secret.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail={"code": "SIGNED_URL_INVALID"})

    asset = _read_asset(asset_id, user.workspace_id, session)
    try:
        path = get_storage_backend(settings).local_path(asset.storage_key)
    except StorageError:
        raise HTTPException(status_code=404, detail={"code": "ASSET_CONTENT_NOT_FOUND"}) from None
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "ASSET_CONTENT_NOT_FOUND"})
    return FileResponse(
        path,
        media_type=asset.media_type,
        filename=asset.original_filename,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(
    asset_id: UUID,
    admin: AssetDeleteDep,
    session: SessionDep,
    confirmation: str | None = Header(default=None, alias="X-Confirm-Delete"),
) -> None:
    asset = _read_asset(asset_id, admin.workspace_id, session)
    if asset.category == AssetCategory.MAIN_VIDEO.value and asset.version > 1:
        raise HTTPException(status_code=409, detail={"code": "VERSION_IN_USE"})
    if asset.category == AssetCategory.MAIN_VIDEO.value and asset.validated:
        from app.db.models import ReviewJob

        used_by_job = session.scalar(
            select(ReviewJob.id).where(
                ReviewJob.workspace_id == admin.workspace_id,
                ReviewJob.main_asset_id == asset.id,
            )
        )
        if used_by_job is not None:
            raise HTTPException(status_code=409, detail={"code": "ASSET_IN_USE"})
    if confirmation != "yes":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "DELETE_CONFIRMATION_REQUIRED",
                "message": "Confirm this deletion with X-Confirm-Delete: yes.",
            },
        )
    manually_delete_asset(
        session,
        asset,
        asset.project.retention_days,
        admin.user_id,
    )


@router.post(
    "/projects/{project_id}/versions",
    response_model=AssetRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_revised_version(
    project_id: UUID,
    workspace: AssetUploadDep,
    session: SessionDep,
    upload: UploadFile = File(...),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> Asset:
    return await upload_asset(
        project_id=project_id,
        workspace=workspace,
        session=session,
        category=AssetCategory.MAIN_VIDEO,
        upload=upload,
        idempotency_key=idempotency_key,
    )
