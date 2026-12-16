from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.services.film_master_checks import (
    _flash_detection_check,
    parse_photosensitivity_metadata,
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

    def test_final_master_checks_report_formats_but_keep_sync_and_credits_incomplete(self) -> None:
        metadata = {
            "has_audio": True,
            "subtitle_codecs": ["mov_text"],
            "subtitle_audio_start_offsets_ms": [40.0],
            "caption_format": "present",
            "caption_start_offsets_ms": [],
        }
        flash_check = {
            "check_id": "film_flash_detection",
            "status": "incomplete",
            "message": "Informational photosensitivity filter flagged 1 frame(s); this is not certification.",
            "measured_values": {"certification": False},
            "error_code": None,
        }
        with (
            patch("app.services.film_master_checks.probe_delivery_video", return_value=metadata),
            patch("app.services.film_master_checks._flash_detection_check", return_value=flash_check),
        ):
            checks = run_film_master_checks(Path("master.mp4"))

        by_id = {check["check_id"]: check for check in checks}
        self.assertEqual(by_id["film_subtitle_format"]["status"], "complete")
        self.assertEqual(by_id["film_caption_format"]["status"], "complete")
        self.assertEqual(by_id["film_subtitle_audio_sync"]["status"], "incomplete")
        self.assertEqual(
            by_id["film_subtitle_audio_sync"]["measured_values"]["subtitle_audio_start_offsets_ms"],
            [40.0],
        )
        self.assertEqual(by_id["film_caption_audio_sync"]["status"], "incomplete")
        self.assertEqual(by_id["film_credits_presence"]["status"], "incomplete")
        self.assertIn("not certification", by_id["film_flash_detection"]["message"])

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
