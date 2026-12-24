import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.core.config import Settings
from app.services.ai.local_provider import LocalAIProvider
from app.services.ai.providers import AIProviderInvalidResponse
from app.services.ai.providers import YouTubeABCDResponse
from app.services.ai.youtube_abcd import (
    YOUTUBE_FORMAT_RULES,
    _validate_model_evidence,
    deterministic_brand_check,
    extract_explicit_brand_names,
    resolve_youtube_format,
    run_youtube_abcd_review,
)
from app.services.media.ffmpeg import TimestampedFrame


class YouTubeABCDTests(unittest.TestCase):
    def test_format_rules_cover_five_public_youtube_placements(self) -> None:
        self.assertEqual(
            set(YOUTUBE_FORMAT_RULES),
            {
                "in_stream_skippable",
                "in_stream_non_skippable",
                "bumper",
                "shorts",
                "demand_gen",
            },
        )
        self.assertEqual(
            resolve_youtube_format("YouTube in-stream skippable").format_id,
            "in_stream_skippable",
        )
        self.assertEqual(
            resolve_youtube_format("Non-skippable in-stream").format_id,
            "in_stream_non_skippable",
        )
        self.assertEqual(resolve_youtube_format("Bumper").format_id, "bumper")
        self.assertEqual(resolve_youtube_format("YouTube Shorts").format_id, "shorts")
        self.assertEqual(resolve_youtube_format("Demand Gen").format_id, "demand_gen")
        self.assertIsNone(resolve_youtube_format("unknown placement"))

    def test_brand_check_requires_first_five_seconds_and_both_channels(self) -> None:
        result = deterministic_brand_check(
            ["Acme"],
            [{"timestamp_seconds": 2.0, "text": "Acme"}],
            [{"start_seconds": 4.0, "text": "Try Acme today"}],
            ocr_complete=True,
            speech_complete=True,
        )
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["timestamp_seconds"], 2.0)
        self.assertEqual(result["evidence_frame_seconds"], 2.0)
        self.assertEqual(result["evidence_class"], "A")

        late = deterministic_brand_check(
            ["Acme"],
            [{"timestamp_seconds": 4.5, "text": "Acme"}],
            [{"start_seconds": 5.0, "text": "Acme"}],
            ocr_complete=True,
            speech_complete=True,
        )
        self.assertEqual(late["status"], "fail")

    def test_unknown_brand_or_missing_measurement_is_not_verified(self) -> None:
        unknown_brand = deterministic_brand_check(
            [],
            [],
            [],
            ocr_complete=True,
            speech_complete=True,
        )
        missing_transcript = deterministic_brand_check(
            ["Acme"],
            [{"timestamp_seconds": 2.0, "text": "Acme"}],
            [],
            ocr_complete=True,
            speech_complete=False,
        )
        self.assertEqual(unknown_brand["status"], "not_verified")
        self.assertEqual(missing_transcript["status"], "not_verified")

    def test_explicit_brand_parser_uses_only_brand_labelled_lines(self) -> None:
        self.assertEqual(
            extract_explicit_brand_names("Brand: Acme, Acme Labs\nIgnore: Other"),
            ["Acme", "Acme Labs"],
        )

    def test_missing_provider_keeps_model_checks_incomplete_without_calling_it(self) -> None:
        project = SimpleNamespace(
            platform_placement="In-stream skippable",
            creative_brief="Brand: Acme",
        )
        job = SimpleNamespace(workspace_id="workspace-a", rubric_version=1)
        ocr = {
            "status": "complete",
            "measured_values": {
                "text_blocks": [{"timestamp_seconds": 2.0, "text": "Acme"}],
            },
        }
        transcript = {
            "status": "complete",
            "measured_values": {
                "segments": [{"start_seconds": 3.0, "text": "Acme"}],
            },
        }
        with patch(
            "app.services.ai.youtube_abcd.get_ai_provider",
            side_effect=AssertionError("provider must not be constructed"),
        ):
            result = asyncio.run(
                run_youtube_abcd_review(
                    video_path=Path("unused.mp4"),
                    duration_seconds=10,
                    project=project,
                    job=job,
                    ocr_check=ocr,
                    transcript_check=transcript,
                    session=None,
                    settings=Settings(ai_provider="gemini", gemini_api_key=""),
                )
            )
        checks = result["measured_values"]["checks"]
        self.assertEqual([check["status"] for check in checks], [
            "not_verified",
            "pass",
            "not_verified",
            "not_verified",
        ])
        self.assertEqual(result["status"], "incomplete")

    def test_provider_evidence_must_reference_a_supplied_frame(self) -> None:
        response = YouTubeABCDResponse.model_validate(
            {
                "checks": [
                    {
                        "dimension": dimension,
                        "status": "pass",
                        "timestamp_seconds": 2.0,
                        "evidence_frame_seconds": 2.0,
                        "observation": "Observed in the supplied frame.",
                    }
                    for dimension in ("attract", "connect", "direct")
                ]
            }
        )
        frames = [TimestampedFrame(2.0, Path("frame.jpg"))]
        _validate_model_evidence(response, frames, 10.0)
        invalid = response.model_copy(
            update={
                "checks": [
                    response.checks[0].model_copy(update={"evidence_frame_seconds": 3.0}),
                    *response.checks[1:],
                ]
            }
        )
        with self.assertRaises(AIProviderInvalidResponse):
            _validate_model_evidence(invalid, frames, 10.0)


class YouTubeABCDProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_provider_rejects_invalid_abcd_schema(self) -> None:
        provider = LocalAIProvider(Settings(local_ai_base_url="http://127.0.0.1:8080", local_ai_model="fixture"))
        provider._complete = AsyncMock(return_value={"checks": []})
        with self.assertRaises(AIProviderInvalidResponse):
            await provider.generate_youtube_abcd("test prompt")

