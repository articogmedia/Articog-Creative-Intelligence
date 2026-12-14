import hashlib
import os
from pathlib import Path
import uuid

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings
from app.schemas.reviews import AssetCategory


ALLOWED_EXTENSIONS: dict[AssetCategory, set[str]] = {
    AssetCategory.MAIN_VIDEO: {".mp4", ".mov", ".webm", ".m4v"},
    AssetCategory.APPROVED_SCRIPT: {".pdf", ".doc", ".docx", ".txt"},
    AssetCategory.PRODUCT_REFERENCE_IMAGES: {".jpg", ".jpeg", ".png", ".webp", ".pdf"},
    AssetCategory.CHARACTER_REFERENCE_SHEETS: {".jpg", ".jpeg", ".png", ".webp", ".pdf"},
    AssetCategory.LOCATION_REFERENCE_SHEETS: {".jpg", ".jpeg", ".png", ".webp", ".pdf"},
    AssetCategory.BRAND_GUIDELINES: {".pdf", ".doc", ".docx", ".txt", ".jpg", ".jpeg", ".png", ".webp"},
    AssetCategory.OTHER_SUPPORTING_MATERIALS: {
        ".pdf", ".doc", ".docx", ".txt", ".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"
    },
}
CANONICAL_MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".m4v": "video/x-m4v",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _validate_signature(extension: str, header: bytes) -> bool:
    if extension in {".mp4", ".mov", ".m4v"}:
        return len(header) >= 8 and header[4:8] == b"ftyp"
    if extension == ".webm":
        return header.startswith(b"\x1a\x45\xdf\xa3")
    if extension == ".pdf":
        return header.startswith(b"%PDF-")
    if extension == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if extension == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    if extension == ".doc":
        return header.startswith(b"\xd0\xcf\x11\xe0")
    if extension == ".docx":
        return header.startswith(b"PK\x03\x04")
    if extension == ".txt":
        try:
            header.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    return False


async def store_upload(
    upload: UploadFile,
    category: AssetCategory,
    workspace_id: str,
    project_id: str,
) -> tuple[str, int, str, str]:
    filename = Path((upload.filename or "").replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    if not filename or Path(filename).stem in {"", ".", ".."} or extension not in ALLOWED_EXTENSIONS[category]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "UNSUPPORTED_FILE_TYPE", "message": "The uploaded file type is not allowed."},
        )

    settings = get_settings()
    if category == AssetCategory.MAIN_VIDEO:
        max_bytes = settings.max_video_bytes
    elif category == AssetCategory.APPROVED_SCRIPT:
        max_bytes = settings.max_approved_script_bytes
    elif category in {
        AssetCategory.PRODUCT_REFERENCE_IMAGES,
        AssetCategory.CHARACTER_REFERENCE_SHEETS,
        AssetCategory.LOCATION_REFERENCE_SHEETS,
        AssetCategory.BRAND_GUIDELINES,
    }:
        max_bytes = settings.max_visual_reference_file_bytes
    else:
        max_bytes = settings.max_reference_bytes
    workspace_key = hashlib.sha256(workspace_id.encode("utf-8")).hexdigest()
    storage_root = Path(settings.private_storage_dir).resolve()
    storage_directory = (storage_root / workspace_key / project_id).resolve()
    if storage_root not in storage_directory.parents:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STORAGE_PATH"})
    storage_directory.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid.uuid4())
    storage_path = storage_directory / f"{asset_id}{extension}"
    total_bytes = 0
    header = b""

    try:
        with storage_path.open("xb") as destination:
            while chunk := await upload.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail={"code": "FILE_TOO_LARGE", "message": "The uploaded file exceeds the configured size limit."},
                    )
                if len(header) < 32:
                    header += chunk[: 32 - len(header)]
                destination.write(chunk)
        if total_bytes == 0 or not _validate_signature(extension, header):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail={"code": "INVALID_FILE_CONTENT", "message": "The file content does not match its declared type."},
            )
        return str(storage_path), total_bytes, filename[:255], CANONICAL_MEDIA_TYPES[extension]
    except Exception:
        if storage_path.exists():
            storage_path.unlink()
        raise
    finally:
        await upload.close()


def delete_storage_file(storage_key: str) -> None:
    settings = get_settings()
    root = Path(settings.private_storage_dir).resolve()
    path = Path(storage_key).resolve()
    if root not in path.parents:
        raise ValueError("Asset storage key is outside the configured private storage directory")
    if path.exists():
        os.remove(path)
        try:
            path.parent.rmdir()
            path.parent.parent.rmdir()
        except OSError:
            pass
