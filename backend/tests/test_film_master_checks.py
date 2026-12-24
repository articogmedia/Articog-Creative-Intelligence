import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.services.media.ffmpeg import TimestampedFrame
from app.services.media.ocr import OCRTextBlock
from app.services.media.transcription import TranscriptSegment
from app.services.film_master_checks import (
    _flash_detection_check,
    _scan_ending_credits,
    _compare_subtitles_with_audio,
    _subtitle_alignment_metrics,
    _subtitle_format_check,
    _caption_format_check,
    _ending_credit_sample_times,
    parse_photosensitivity_metadata,
    parse_srt_cues,
    run_film_master_checks,
)


class FilmMasterChecksTests(unittest.TestCase):
    def test_photosensitivity_metadata_keeps_flag_timestamps(self) -> None:
        output = (
            "frame:0    pts:0       pts_time:0\n"
            "lavfi.photosensitivity.frame-badness=0.000000\n"
            "frame:1    pts:40000   pts_time:0.04\n"
            "lavfi.photosensitivity.frame-badness=3.187500\n"
        )

        flags = parse_photosensitivity_metadata(output)

        self.assertEqual(flags, [{"timestamp_seconds": 0.04, "frame_badness": 3.1875}])

    def test_final_master_checks_keep_unverified_items_incomplete(self) -> None:
        metadata = {
            "duration_seconds": 30.0,
            "has_audio": True,
            "subtitle_codecs": ["mov_text"],
            "subtitle_audio_start_offsets_ms": [40.0],
            "caption_format": "present",
            "caption_start_offsets_ms": [],
        }
        flash_check = {
            "check_id": "film_flash_detection",
            "status": "incomplete",
            "message": "Not verified: informational photosensitivity filter flagged 1 frame(s); this is not certification.",
            "measured_values": {"certification": False},
            "error_code": None,
        }
        with (
            patch("app.services.film_master_checks.probe_delivery_video", return_value=metadata),
            patch(
                "app.services.film_master_checks._credits_check",
                return_value={
                    "check_id": "film_credits_presence",
                    "status": "incomplete",
                    "message": "Not verified: human review is required.",
                    "measured_values": {},
                    "error_code": "CREDITS_REVIEW_REQUIRED",
                },
            ),
            patch(
                "app.services.film_master_checks._subtitle_sync_check",
                return_value={
                    "check_id": "film_subtitle_audio_sync",
                    "status": "incomplete",
                    "message": "Not verified: human review is required.",
                    "measured_values": {},
                    "error_code": "SUBTITLE_SYNC_REQUIRES_HUMAN_REVIEW",
                },
            ),
            patch("app.services.film_master_checks._flash_detection_check", return_value=flash_check),
        ):
            checks = run_film_master_checks(Path("master.mp4"))

        by_id = {check["check_id"]: check for check in checks}
        self.assertTrue(all(check["status"] == "incomplete" for check in checks))
        self.assertTrue(all(check["message"].startswith("Not verified:") for check in checks))
        self.assertEqual(by_id["film_subtitle_audio_sync"]["status"], "incomplete")
        self.assertEqual(by_id["film_caption_audio_sync"]["status"], "incomplete")
        self.assertEqual(by_id["film_credits_presence"]["status"], "incomplete")

    def test_measured_subtitle_and_caption_formats_are_not_buyer_compliance_passes(self) -> None:
        subtitle = _subtitle_format_check({"subtitle_codecs": ["mov_text"]})
        captions = _caption_format_check({"caption_format": "present"})

        self.assertEqual(subtitle["status"], "incomplete")
        self.assertEqual(captions["status"], "incomplete")
        self.assertTrue(subtitle["message"].startswith("Not verified:"))
        self.assertTrue(captions["message"].startswith("Not verified:"))

    def test_srt_parser_and_transcript_comparison_surface_candidate_mismatches(self) -> None:
        cues = parse_srt_cues(
            "1\n00:00:01,000 --> 00:00:02,000\nHello there\n\n"
            "2\n00:00:03.000 --> 00:00:04.000\nGoodbye now\n"
        )
        segments = [
            TranscriptSegment(1.1, 1.8, "Hello there"),
            TranscriptSegment(3.1, 3.7, "Farewell"),
        ]

        metrics = _subtitle_alignment_metrics(cues, segments, 0)

        self.assertEqual(len(cues), 2)
        self.assertEqual(metrics["cue_count"], 2)
        self.assertEqual(metrics["candidate_mismatch_count"], 1)
        self.assertFalse(_subtitle_format_check({"subtitle_codecs": []})["status"] == "complete")

    def test_malformed_subtitle_timestamp_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_srt_cues("1\n00:99:01,000 --> 00:99:02,000\nBad time\n")

    def test_subtitle_sync_without_embedded_tracks_is_not_verified(self) -> None:
        check = asyncio.run(
            _compare_subtitles_with_audio(
                Path("master.mp4"),
                {"has_audio": True, "subtitle_streams": []},
                None,
            )
        )

        self.assertEqual(check["status"], "incomplete")
        self.assertTrue(check["message"].startswith("Not verified:"))
        self.assertFalse(check["measured_values"]["alignment_verified"])

    def test_ending_credit_ocr_is_only_a_screening_not_a_pass(self) -> None:
        class FakeOCRService:
            async def extract_text(self, image_path, language_hint=None):
                del image_path, language_hint
                return [
                    OCRTextBlock(
                        text="Directed by Example",
                        confidence=0.98,
                        polygon=((0, 0), (1, 0), (1, 1), (0, 1)),
                    )
                ]

        timestamps = _ending_credit_sample_times(180)
        frames = [
            TimestampedFrame(timestamp_seconds=timestamp, path=Path(f"frame-{index}.jpg"))
            for index, timestamp in enumerate(timestamps)
        ]
        with patch(
            "app.services.film_master_checks.extract_timestamped_frames",
            return_value=frames,
        ):
            check = asyncio.run(
                _scan_ending_credits(
                    Path("master.mp4"),
                    180,
                    "English",
                    ocr_service=FakeOCRService(),
                )
            )

        self.assertEqual(check["status"], "incomplete")
        self.assertTrue(check["message"].startswith("Not verified:"))
        self.assertEqual(check["measured_values"]["text_detected_frame_count"], 6)
        self.assertFalse(check["measured_values"]["presence_verified"])

    def test_photosensitivity_probe_failure_is_not_reported_as_clear(self) -> None:
        settings = SimpleNamespace(ffmpeg_bin="missing-ffmpeg", media_timeout_seconds=1)
        with (
            patch("app.services.film_master_checks.get_settings", return_value=settings),
            patch("app.services.film_master_checks.shutil.which", return_value=None),
        ):
            check = _flash_detection_check(Path("master.mp4"))

        self.assertEqual(check["status"], "incomplete")
        self.assertFalse(check["measured_values"])
        self.assertIn("not certification", check["message"])


if __name__ == "__main__":
    unittest.main()
