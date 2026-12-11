import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.schemas.reviews import Evidence, EvidenceClass, FindingSeverity, TechnicalCheckStatus
from app.services.ai.providers import (
    AIProviderError,
    AIProviderInvalidResponse,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    FindingBatch,
    FindingOutput,
    ProviderImage,
)
from app.services.ai.visual_review import run_visual_review
from app.services.media.ffmpeg import TimestampedFrame


class VisualReviewTests(unittest.IsolatedAsyncioTestCase):
    class Provider:
        def __init__(self, batch: FindingBatch | None = None, error: Exception | None = None) -> None:
            self.batch = batch or FindingBatch(findings=[])
            self.error = error
            self.prompt = ""
            self.images: list[ProviderImage] = []

        async def generate_findings(self, prompt: str, images=()) -> FindingBatch:
            self.prompt = prompt
            self.images = list(images)
            if self.error is not None:
                raise self.error
            return self.batch

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="articog-visual-tests-")
        self.root = Path(self.temp_dir.name)
        self.first_frame_path = self.root / "frame-1.jpg"
        self.first_frame_path.write_bytes(b"jpeg-frame-one")
        self.frames = [TimestampedFrame(timestamp_seconds=2.5002, path=self.first_frame_path)]
        self.project = SimpleNamespace(
            video_type="brand_film",
            name="Sample project",
            objective="Introduce the product",
            audience="New customers",
            platform_placement="Social",
            territory="India",
            language="English",
            production_stage="rough_cut",
            creative_brief="Keep the product clearly visible.",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def finding_batch(self, timestamp: float = 2.5) -> FindingBatch:
        return FindingBatch(
            findings=[
                FindingOutput(
                    code="VISUAL_PRODUCT_OBSCURED",
                    severity=FindingSeverity.SHOULD_FIX,
                    title="Product is obscured",
                    description="The product is partly hidden in the supplied frame.",
                    suggested_fix="Reframe the shot so the product is visible.",
                    confidence=0.75,
                    evidence=[
                        Evidence(
                            start_seconds=timestamp,
                            end_seconds=timestamp,
                            evidence_type="gemini_frame_observation",
                            evidence_class=EvidenceClass.MODEL_OBSERVATION,
                            quote_or_observation="The product is partly behind a foreground object.",
                        )
                    ],
                )
            ]
        )

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    async def test_brand_film_findings_must_match_an_extracted_frame(self, extract_frames) -> None:
        extract_frames.return_value = self.frames
        provider = self.Provider(self.finding_batch())

        result = await run_visual_review(
            Path("video.mp4"),
            10.0,
            self.project,
            provider,
        )

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(result.findings[0].evidence[0].start_seconds, 2.5002)
        self.assertEqual(result.findings[0].evidence[0].end_seconds, 2.5002)
        self.assertIn('"Emotion"', provider.prompt)
        self.assertNotIn('"Hook"', provider.prompt)
        self.assertEqual(provider.images[0].timestamp_seconds, 2.5)
        self.assertEqual(provider.images[0].data, b"jpeg-frame-one")

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    async def test_meta_ad_prompt_uses_its_own_criteria(self, extract_frames) -> None:
        extract_frames.return_value = self.frames
        self.project.video_type = "meta_ad"
        provider = self.Provider()

        result = await run_visual_review(Path("video.mp4"), 10.0, self.project, provider)

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertIn('"Hook"', provider.prompt)
        self.assertIn('"Early branding"', provider.prompt)
        self.assertNotIn('"Emotion"', provider.prompt)

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    async def test_unmatched_timestamp_is_incomplete_and_saves_no_findings(self, extract_frames) -> None:
        extract_frames.return_value = self.frames
        result = await run_visual_review(
            Path("video.mp4"),
            10.0,
            self.project,
            self.Provider(self.finding_batch(timestamp=7.0)),
        )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "GEMINI_UNVERIFIABLE_EVIDENCE")
        self.assertEqual(result.findings, [])

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    async def test_provider_errors_are_reported_as_incomplete(self, extract_frames) -> None:
        extract_frames.return_value = self.frames
        cases = (
            (AIProviderTimeout("timeout"), "GEMINI_TIMEOUT"),
            (AIProviderRateLimited("5"), "GEMINI_RATE_LIMITED"),
            (AIProviderInvalidResponse("invalid response"), "GEMINI_INVALID_RESPONSE"),
            (AIProviderUnavailable("provider unavailable"), "GEMINI_UNAVAILABLE"),
            (AIProviderError("provider rejected request"), "GEMINI_PROVIDER_ERROR"),
        )
        for error, expected_code in cases:
            with self.subTest(error=type(error).__name__):
                result = await run_visual_review(
                    Path("video.mp4"),
                    10.0,
                    self.project,
                    self.Provider(error=error),
                )
                self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
                self.assertEqual(result.error_code, expected_code)
                self.assertEqual(result.findings, [])

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    @patch("app.services.ai.visual_review.get_settings")
    async def test_missing_api_key_skips_frame_extraction(self, settings_factory, extract_frames) -> None:
        settings_factory.return_value = SimpleNamespace(gemini_api_key="")

        result = await run_visual_review(Path("video.mp4"), 10.0, self.project)

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "GEMINI_NOT_CONFIGURED")
        extract_frames.assert_not_called()

    @patch("app.services.ai.visual_review.extract_timestamped_frames")
    async def test_frame_extraction_failure_is_incomplete(self, extract_frames) -> None:
        extract_frames.side_effect = RuntimeError("ffmpeg failed")

        result = await run_visual_review(
            Path("video.mp4"),
            10.0,
            self.project,
            self.Provider(),
        )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "VISUAL_FRAME_EXTRACTION_FAILED")
        self.assertEqual(result.findings, [])


if __name__ == "__main__":
    unittest.main()
