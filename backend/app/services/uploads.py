import asyncio
from pathlib import Path
import uuid

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings
from app.services.malware import (
    MalwareDetectedError,
    MalwareScannerUnavailable,
    get_malware_scanner,
)
from app.schemas.reviews import AssetCategory
from app.services.storage import StorageError, StorageFileTooLarge, get_storage_backend


ALLOWED_EXTENSIONS: dict[AssetCategory, set[str]] = {
    AssetCategory.MAIN_VIDEO: {".mp4", ".mov", ".webm", ".m4v"},
    AssetCategory.REFERENCE_MASTER: {".mp4", ".mov", ".webm", ".m4v"},
    AssetCategory.APPROVED_SCRIPT: {".pdf", ".doc", ".docx", ".txt", ".fdx"},
    AssetCategory.STORYBOARD_IMAGES: {".jpg", ".jpeg", ".png", ".webp"},
    AssetCategory.SERIES_BIBLE: {".pdf", ".doc", ".docx", ".txt"},
    AssetCategory.EDITORIAL_TIMELINE: {".edl", ".otio", ".json"},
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
    ".fdx": "application/xml",
    ".edl": "text/plain",
    ".otio": "application/json",
    ".json": "application/json",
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
    if extension == ".fdx":
        try:
            return header.decode("utf-8").lstrip().startswith("<")
        except UnicodeDecodeError:
            return False
    if extension == ".edl":
        try:
            return bool(header.decode("utf-8").strip())
        except UnicodeDecodeError:
            return False
    if extension in {".json", ".otio"}:
        try:
            return header.decode("utf-8").lstrip().startswith(("{", "["))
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
    if category in {AssetCategory.MAIN_VIDEO, AssetCategory.REFERENCE_MASTER}:
        max_bytes = settings.max_video_bytes
    elif category in {AssetCategory.APPROVED_SCRIPT, AssetCategory.SERIES_BIBLE}:
        max_bytes = settings.max_approved_script_bytes
    elif category in {
        AssetCategory.PRODUCT_REFERENCE_IMAGES,
        AssetCategory.STORYBOARD_IMAGES,
        AssetCategory.CHARACTER_REFERENCE_SHEETS,
        AssetCategory.LOCATION_REFERENCE_SHEETS,
        AssetCategory.BRAND_GUIDELINES,
    }:
        max_bytes = settings.max_visual_reference_file_bytes
    else:
        max_bytes = settings.max_reference_bytes
    try:
        storage = get_storage_backend(settings)
        storage_key = storage.create_upload_key(
            workspace_id,
            project_id,
            str(uuid.uuid4()),
            extension,
        )
    except StorageError as error:
        await upload.close()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "STORAGE_BACKEND_UNAVAILABLE",
                "message": "The upload could not be stored because storage is unavailable.",
            },
        ) from error

    try:
        try:
            total_bytes, header = await storage.store_upload(storage_key, upload, max_bytes)
        except StorageFileTooLarge as error:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={
                    "code": "FILE_TOO_LARGE",
                    "message": "The uploaded file exceeds the configured size limit.",
                },
            ) from error
        if total_bytes == 0 or not _validate_signature(extension, header):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail={"code": "INVALID_FILE_CONTENT", "message": "The file content does not match its declared type."},
            )
        try:
            scanner = get_malware_scanner(settings)
            if scanner is None and getattr(storage, "requires_malware_scan", False):
                raise MalwareScannerUnavailable()
            if scanner is not None:
                await asyncio.to_thread(scanner.scan, storage.local_path(storage_key))
        except MalwareDetectedError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "MALWARE_DETECTED",
                    "message": "The upload was blocked because malware was detected.",
                },
            ) from error
        except MalwareScannerUnavailable as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "MALWARE_SCANNER_UNAVAILABLE",
                    "message": "The upload was blocked because malware scanning is unavailable.",
                },
            ) from error
        await asyncio.to_thread(storage.commit_upload, storage_key)
        return storage_key, total_bytes, filename[:255], CANONICAL_MEDIA_TYPES[extension]
    except StorageError as error:
        storage.delete(storage_key)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "STORAGE_BACKEND_UNAVAILABLE",
                "message": "The upload could not be stored because storage is unavailable.",
            },
        ) from error
    except Exception:
        storage.delete(storage_key)
        raise
    finally:
        await upload.close()


def delete_storage_file(storage_key: str) -> None:
    settings = get_settings()
    get_storage_backend(settings).delete(storage_key)
