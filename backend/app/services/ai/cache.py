from hashlib import sha256
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AIResponseCache


def content_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prompt_hash(prompt: str) -> str:
    return sha256(prompt.encode("utf-8")).hexdigest()


class AIResponseCacheStore:
    def __init__(self, session: Session) -> None:
        self.session = session

    def lookup(
        self,
        *,
        workspace_id: str,
        operation: str,
        content_hash_value: str,
        model: str,
        prompt_version: int,
        rubric_version: int,
        prompt_hash_value: str,
    ) -> dict | None:
        record = self.session.scalar(
            select(AIResponseCache).where(
                AIResponseCache.workspace_id == workspace_id,
                AIResponseCache.operation == operation,
                AIResponseCache.content_hash == content_hash_value,
                AIResponseCache.model == model,
                AIResponseCache.prompt_version == prompt_version,
                AIResponseCache.rubric_version == rubric_version,
                AIResponseCache.prompt_hash == prompt_hash_value,
            )
        )
        return record.response_json if record is not None else None

    def save(
        self,
        *,
        workspace_id: str,
        operation: str,
        content_hash_value: str,
        model: str,
        prompt_version: int,
        rubric_version: int,
        prompt_hash_value: str,
        response_json: dict,
    ) -> None:
        record = AIResponseCache(
            workspace_id=workspace_id,
            operation=operation,
            content_hash=content_hash_value,
            model=model,
            prompt_version=prompt_version,
            rubric_version=rubric_version,
            prompt_hash=prompt_hash_value,
            response_json=response_json,
        )
        self.session.add(record)
        self.session.flush()

    def discard(
        self,
        *,
        workspace_id: str,
        operation: str,
        content_hash_value: str,
        model: str,
        prompt_version: int,
        rubric_version: int,
        prompt_hash_value: str,
    ) -> None:
        record = self.session.scalar(
            select(AIResponseCache).where(
                AIResponseCache.workspace_id == workspace_id,
                AIResponseCache.operation == operation,
                AIResponseCache.content_hash == content_hash_value,
                AIResponseCache.model == model,
                AIResponseCache.prompt_version == prompt_version,
                AIResponseCache.rubric_version == rubric_version,
                AIResponseCache.prompt_hash == prompt_hash_value,
            )
        )
        if record is not None:
            self.session.delete(record)
            self.session.flush()
