import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit
from uuid import uuid4
from collections.abc import Callable
from typing import Any, Protocol

from fastapi import UploadFile

from app.core.config import Settings, get_settings


class StorageError(ValueError):
    pass


class StorageFileTooLarge(StorageError):
    pass


class StorageBackend(Protocol):
    """Private storage adapter contract used by uploads, review jobs, and signed downloads.

    Object-store adapters stage private objects locally for malware scanning and media tools.
    """

    def create_upload_key(
        self,
        workspace_id: str,
        project_id: str,
        asset_id: str,
        extension: str,
    ) -> str: ...

    async def store_upload(
        self,
        storage_key: str,
        upload: UploadFile,
        max_bytes: int,
    ) -> tuple[int, bytes]: ...

    def commit_upload(self, storage_key: str) -> None: ...

    def local_path(self, storage_key: str) -> Path: ...

    def delete(self, storage_key: str) -> None: ...

    def create_signed_url(
        self,
        storage_key: str,
        expires_seconds: int,
        download_name: str,
        *,
        inline: bool = False,
    ) -> tuple[str, datetime] | None: ...


class LocalDiskStorage:
    requires_malware_scan = False

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def create_upload_key(
        self,
        workspace_id: str,
        project_id: str,
        asset_id: str,
        extension: str,
    ) -> str:
        workspace_key = hashlib.sha256(workspace_id.encode("utf-8")).hexdigest()
        path = self.root / workspace_key / project_id / f"{asset_id}{extension}"
        self.local_path(str(path))
        return str(path)

    async def store_upload(
        self,
        storage_key: str,
        upload: UploadFile,
        max_bytes: int,
    ) -> tuple[int, bytes]:
        path = self.local_path(storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        total_bytes = 0
        header = b""
        created = False
        try:
            with path.open("xb") as destination:
                created = True
                while chunk := await upload.read(1024 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise StorageFileTooLarge
                    if len(header) < 32:
                        header += chunk[: 32 - len(header)]
                    destination.write(chunk)
            return total_bytes, header
        except Exception:
            if created:
                self.delete(storage_key)
            raise

    def local_path(self, storage_key: str) -> Path:
        path = Path(storage_key).resolve()
        if self.root not in path.parents:
            raise StorageError("Asset storage key is outside the configured private storage directory.")
        return path

    def commit_upload(self, storage_key: str) -> None:
        self.local_path(storage_key)

    def delete(self, storage_key: str) -> None:
        path = self.local_path(storage_key)
        if path.is_file():
            os.remove(path)
        derivative_path = path.with_name(f"{path.name}.derivatives")
        if derivative_path.is_dir():
            shutil.rmtree(derivative_path)
        for directory in (path.parent, path.parent.parent):
            try:
                directory.rmdir()
            except OSError:
                pass

    def create_signed_url(
        self,
        storage_key: str,
        expires_seconds: int,
        download_name: str,
        *,
        inline: bool = False,
    ) -> tuple[str, datetime] | None:
        del storage_key, expires_seconds, download_name, inline
        return None


class S3CompatibleStorage:
    requires_malware_scan = True
    derivative_suffix = ".derivatives/"

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.bucket = settings.s3_bucket.strip()
        self.endpoint_url = settings.s3_endpoint_url.strip() or None
        self.region = settings.s3_region.strip()
        self.server_side_encryption = settings.s3_server_side_encryption
        self.kms_key_id = settings.s3_kms_key_id.strip()
        if not self.bucket:
            raise StorageError("S3_BUCKET is required when STORAGE_BACKEND=s3.")
        if not settings.s3_access_key_id.strip() or not settings.s3_secret_access_key:
            raise StorageError(
                "S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY must be configured in the environment."
            )
        if not self.region:
            raise StorageError("S3_REGION must not be empty.")
        if self.endpoint_url is not None:
            endpoint = urlsplit(self.endpoint_url)
            if (
                endpoint.scheme not in {"http", "https"}
                or not endpoint.netloc
                or endpoint.username is not None
                or endpoint.password is not None
                or endpoint.query
                or endpoint.fragment
            ):
                raise StorageError("S3_ENDPOINT_URL must be an HTTP(S) URL without credentials.")
        if self.server_side_encryption == "aws:kms" and not self.kms_key_id:
            raise StorageError("S3_KMS_KEY_ID is required when S3 server-side encryption uses aws:kms.")
        self.cache_root = Path(settings.private_storage_dir).resolve() / ".s3-cache"
        self.cache_root.mkdir(parents=True, exist_ok=True)
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as error:
                raise StorageError("The boto3 S3 client dependency is not installed.") from error
            try:
                client = boto3.client(
                    "s3",
                    endpoint_url=self.endpoint_url,
                    region_name=self.region,
                    aws_access_key_id=settings.s3_access_key_id,
                    aws_secret_access_key=settings.s3_secret_access_key,
                    aws_session_token=settings.s3_session_token or None,
                    config=Config(s3={"addressing_style": "path"}),
                )
            except Exception as error:
                raise StorageError("The configured S3 client could not be initialized.") from error
        self.client = client

    def create_upload_key(
        self,
        workspace_id: str,
        project_id: str,
        asset_id: str,
        extension: str,
    ) -> str:
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", extension):
            raise StorageError("The storage file extension is invalid.")
        workspace_key = hashlib.sha256(workspace_id.encode("utf-8")).hexdigest()
        project_key = _safe_key_component(project_id)
        asset_key = _safe_key_component(asset_id)
        return f"{workspace_key}/{project_key}/{asset_key}{extension}"

    async def store_upload(
        self,
        storage_key: str,
        upload: UploadFile,
        max_bytes: int,
    ) -> tuple[int, bytes]:
        path = self._cache_path(storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        total_bytes = 0
        header = b""
        created = False
        try:
            with path.open("xb") as destination:
                created = True
                while chunk := await upload.read(1024 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise StorageFileTooLarge
                    if len(header) < 32:
                        header += chunk[: 32 - len(header)]
                    destination.write(chunk)
            return total_bytes, header
        except Exception:
            if created:
                self._remove_local_cache(storage_key)
            raise

    def commit_upload(self, storage_key: str) -> None:
        path = self._cache_path(storage_key)
        if not path.is_file():
            raise StorageError("The scanned S3 staging object is missing.")
        params: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": storage_key,
            "ServerSideEncryption": self.server_side_encryption,
        }
        if self.server_side_encryption == "aws:kms":
            params["SSEKMSKeyId"] = self.kms_key_id
        try:
            with path.open("rb") as source:
                self.client.put_object(**params, Body=source)
        except Exception as error:
            raise StorageError("The scanned object could not be committed to S3.") from error

    def local_path(self, storage_key: str) -> Path:
        path = self._cache_path(storage_key)
        if path.is_file():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f"{path.name}.{uuid4().hex}.download")
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=storage_key)
            body = response["Body"]
            try:
                with temporary_path.open("xb") as destination:
                    shutil.copyfileobj(body, destination)
            finally:
                body.close()
            os.replace(temporary_path, path)
        except Exception as error:
            if temporary_path.exists():
                temporary_path.unlink()
            raise StorageError("The private S3 object could not be staged locally.") from error
        return path

    def delete(self, storage_key: str) -> None:
        self._cache_path(storage_key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=storage_key)
            self._delete_derivative_objects(storage_key)
        except Exception as error:
            raise StorageError("The S3 object and its derivatives could not be deleted.") from error
        self._remove_local_cache(storage_key)

    def create_signed_url(
        self,
        storage_key: str,
        expires_seconds: int,
        download_name: str,
        *,
        inline: bool = False,
    ) -> tuple[str, datetime]:
        self._cache_path(storage_key)
        if not 1 <= expires_seconds <= 900:
            raise StorageError("S3 signed URL expiry must be between 1 and 900 seconds.")
        params = {
            "Bucket": self.bucket,
            "Key": storage_key,
            "ResponseContentDisposition": (
                f"{'inline' if inline else 'attachment'}; "
                f"filename*=UTF-8''{quote(download_name, safe='')}"
            ),
        }
        try:
            url = self.client.generate_presigned_url(
                "get_object",
                Params=params,
                ExpiresIn=expires_seconds,
            )
        except Exception as error:
            raise StorageError("A short-lived S3 download URL could not be created.") from error
        return url, datetime.now(timezone.utc) + timedelta(seconds=expires_seconds)

    def _cache_path(self, storage_key: str) -> Path:
        key_path = PurePosixPath(storage_key)
        if (
            key_path.is_absolute()
            or "\\" in storage_key
            or not key_path.parts
            or any(part in {"", ".", ".."} for part in key_path.parts)
        ):
            raise StorageError("The S3 object key is invalid.")
        path = (self.cache_root / Path(*key_path.parts)).resolve()
        if self.cache_root not in path.parents:
            raise StorageError("The S3 object key is outside the configured staging directory.")
        return path

    def _delete_derivative_objects(self, storage_key: str) -> None:
        prefix = f"{storage_key}{self.derivative_suffix}"
        continuation_token: str | None = None
        while True:
            params: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if continuation_token:
                params["ContinuationToken"] = continuation_token
            response = self.client.list_objects_v2(**params)
            objects = [
                {"Key": item["Key"]}
                for item in response.get("Contents", [])
                if isinstance(item, dict) and isinstance(item.get("Key"), str)
            ]
            if objects:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects})
            if not response.get("IsTruncated"):
                return
            continuation_token = response.get("NextContinuationToken")
            if not continuation_token:
                raise StorageError("S3 returned an incomplete derivative listing.")

    def _remove_local_cache(self, storage_key: str) -> None:
        path = self._cache_path(storage_key)
        if path.is_file():
            path.unlink()
        derivative_path = path.with_name(f"{path.name}{self.derivative_suffix.rstrip('/')}")
        if derivative_path.is_dir():
            shutil.rmtree(derivative_path)


StorageFactory = Callable[[Settings], StorageBackend]
_STORAGE_FACTORIES: dict[str, StorageFactory] = {}


def register_storage_backend(name: str, factory: StorageFactory) -> None:
    if not name.strip():
        raise ValueError("A storage backend name is required.")
    _STORAGE_FACTORIES[name] = factory


def get_storage_backend(settings: Settings | None = None) -> StorageBackend:
    current_settings = settings or get_settings()
    backend_name = getattr(current_settings, "storage_backend", "local")
    factory = _STORAGE_FACTORIES.get(backend_name)
    if factory is None:
        raise StorageError(f"Storage backend {backend_name!r} is not registered.")
    return factory(current_settings)


register_storage_backend(
    "local",
    lambda settings: LocalDiskStorage(settings.private_storage_dir),
)
register_storage_backend("s3", lambda settings: S3CompatibleStorage(settings))


def _safe_key_component(value: str) -> str:
    if not value or value in {".", ".."} or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise StorageError("A storage key identifier is invalid.")
    return value
