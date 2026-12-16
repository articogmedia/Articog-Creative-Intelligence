import hashlib
import os
from pathlib import Path
from collections.abc import Callable
from typing import Protocol

from fastapi import UploadFile

from app.core.config import Settings, get_settings


class StorageError(ValueError):
    pass


class StorageFileTooLarge(StorageError):
    pass


class StorageBackend(Protocol):
    """Private storage adapter contract used by uploads, review jobs, and signed downloads.

    Object-store adapters must stage private objects through ``local_path`` for malware
    scanning and media tools; the application does not currently ship an object-store client.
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

    def local_path(self, storage_key: str) -> Path: ...

    def delete(self, storage_key: str) -> None: ...


class LocalDiskStorage:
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
        try:
            with path.open("xb") as destination:
                while chunk := await upload.read(1024 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise StorageFileTooLarge
                    if len(header) < 32:
                        header += chunk[: 32 - len(header)]
                    destination.write(chunk)
            return total_bytes, header
        except Exception:
            self.delete(storage_key)
            raise

    def local_path(self, storage_key: str) -> Path:
        path = Path(storage_key).resolve()
        if self.root not in path.parents:
            raise StorageError("Asset storage key is outside the configured private storage directory.")
        return path

    def delete(self, storage_key: str) -> None:
        path = self.local_path(storage_key)
        if path.is_file():
            os.remove(path)
            for directory in (path.parent, path.parent.parent):
                try:
                    directory.rmdir()
                except OSError:
                    pass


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
