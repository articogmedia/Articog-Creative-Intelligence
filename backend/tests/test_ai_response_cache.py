from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.services.ai.cache import AIResponseCacheStore, content_hash, prompt_hash
from app.schemas.reviews import TechnicalCheckStatus
from app.services.ai.full_video_review import (
    _CachedFullVideoProvider,
    run_order_of_events,
)
from app.services.ai.providers import (
    FindingBatch,
)


class AIResponseCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.store = AIResponseCacheStore(self.session)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def key(self, **changes: object) -> dict[str, object]:
        key = {
            "workspace_id": "workspace-1",
            "operation": "full_video_findings",
            "content_hash_value": "a" * 64,
            "model": "gemini-test",
            "prompt_version": 1,
            "rubric_version": 1,
            "prompt_hash_value": "b" * 64,
        }
        key.update(changes)
        return key

    def test_cache_is_workspace_scoped_and_versioned(self) -> None:
        self.store.save(**self.key(), response_json={"findings": []})

        self.assertEqual(self.store.lookup(**self.key()), {"findings": []})
        self.assertIsNone(
            self.store.lookup(**self.key(workspace_id="workspace-2"))
        )
        self.assertIsNone(self.store.lookup(**self.key(model="gemini-new")))
        self.assertIsNone(self.store.lookup(**self.key(prompt_version=2)))
        self.assertIsNone(self.store.lookup(**self.key(rubric_version=2)))

    async def test_invalid_cached_schema_is_discarded_and_valid_response_is_cached(self) -> None:
        class Provider:
            calls = 0

            async def generate_full_video_findings(
                self,
                prompt: str,
                video_path: Path,
            ) -> FindingBatch:
                del prompt, video_path
                self.calls += 1
                return FindingBatch(findings=[])

        provider = Provider()
        cached_provider = _CachedFullVideoProvider(
            provider,
            self.store,
            "workspace-1",
            "gemini-test",
            1,
        )
        with tempfile.TemporaryDirectory(prefix="articog-cache-test-") as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"video")
            self.store.save(
                **self.key(
                    content_hash_value=content_hash(video),
                    prompt_hash_value=prompt_hash("prompt"),
                ),
                response_json={"findings": [{"severity": "INVALID"}]},
            )
            first = await cached_provider.generate_full_video_findings(
                "prompt",
                video,
            )
            second = await cached_provider.generate_full_video_findings(
                "prompt",
                video,
            )

        self.assertEqual(first, FindingBatch(findings=[]))
        self.assertEqual(second, FindingBatch(findings=[]))
        self.assertEqual(provider.calls, 1)

    async def test_invalid_provider_response_marks_check_incomplete(self) -> None:
        class Provider:
            async def generate_full_video_findings(
                self,
                prompt: str,
                video_path: Path,
            ) -> dict:
                del prompt, video_path
                return {"findings": [{"severity": "INVALID"}]}

        cached_provider = _CachedFullVideoProvider(
            Provider(),
            self.store,
            "workspace-1",
            "gemini-test",
            1,
        )
        with tempfile.TemporaryDirectory(prefix="articog-cache-test-") as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"video")
            result = await run_order_of_events(
                video,
                10.0,
                SimpleNamespace(
                    video_type="meta_ad",
                    objective="Awareness",
                    territory="India",
                    language="English",
                ),
                "Approved script",
                provider=cached_provider,
            )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "GEMINI_INVALID_RESPONSE")


if __name__ == "__main__":
    unittest.main()
