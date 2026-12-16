import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app.services.delivery_qc import (
    DeliveryQCProfile,
    get_delivery_profile,
    list_delivery_profiles,
    run_delivery_qc,
    run_optional_vmaf_check,
    run_vmaf_check,
)


def _measured_master() -> dict[str, object]:
    return {
        "duration_seconds": 30.0,
        "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
        "width": 1920,
        "height": 1080,
        "aspect_ratio": 16 / 9,
        "aspect_ratio_ratio": "16:9",
        "frame_rate": 23.976,
        "video_codec": "h264",
        "color_space": "bt709",
        "color_primaries": "bt709",
        "color_transfer": "bt709",
        "hdr_metadata": "none",
        "audio_codec": "aac",
        "audio_channels": 2,
        "has_audio": True,
        "subtitle_codecs": ["mov_text"],
        "subtitle_start_offsets_ms": [0.0],
        "caption_format": "absent",
        "caption_start_offsets_ms": [],
    }


def _profile(*, example_only: bool) -> DeliveryQCProfile:
    return DeliveryQCProfile.model_validate_profile(
        {
            "profile_id": "test_buyer",
            "buyer": "Test buyer",
            "name": "Test checklist",
            "version": "fixture",
            "example_only": example_only,
            "video": {
                "container": "mp4",
                "codec": "h264",
                "frame_rate_fps": 23.976,
                "width_px": 1920,
                "height_px": 1080,
                "aspect_ratio": "16:9",
                "color_space": "bt709",
                "color_primaries": "bt709",
                "color_transfer": "bt709",
                "hdr_metadata": "none",
            },
            "audio": {
                "codec": "aac",
                "channels": 2,
                "integrated_loudness_lkfs": -27,
                "loudness_tolerance_lu": 2,
                "true_peak_max_db_tp": -2,
            },
            "subtitles": {"format": "mov_text", "sync_tolerance_ms": 100},
            "captions": {"format": "absent", "sync_tolerance_ms": 100},
            "tests": {
                "flashing_image_test_required": False,
                "photosensitivity_certification_required": False,
            },
            "delivery": {
                "credits_required": False,
                "localized_versions": [],
                "required_reports": [],
                "specialist_inspection_required": False,
            },
        }
    )


class DeliveryQCTests(unittest.TestCase):
    def test_example_profile_is_explicit_and_never_completes_checks(self) -> None:
        profiles = list_delivery_profiles()
        self.assertGreaterEqual(len(profiles), 2)
        profile = get_delivery_profile("example_only_netflix_excerpt")
        self.assertTrue(profile.example_only)
        self.assertIn("replace with the buyer's current sheet", profile.notice)
        self.assertEqual(profile.audio.integrated_loudness_lkfs, -27)
        self.assertEqual(profile.audio.loudness_tolerance_lu, 2)
        self.assertEqual(profile.audio.true_peak_max_db_tp, -2)

        with (
            patch("app.services.delivery_qc.probe_delivery_video", return_value=_measured_master()),
            patch(
                "app.services.delivery_qc._run_filter",
                return_value="I: -27.0 LUFS\nPeak: -2.0 dBFS",
            ),
        ):
            _, checks = run_delivery_qc(Path("master.mp4"), profile)

        by_id = {check.check_id: check for check in checks}
        self.assertTrue(checks)
        self.assertTrue(all(check.status == "incomplete" for check in checks))
        self.assertEqual(by_id["delivery_audio_loudness"].measured_values["example_profile_match"], True)
        self.assertIn("Not verified", by_id["delivery_audio_loudness"].message)

    def test_film_template_leaves_buyer_requirements_unknown(self) -> None:
        profile = get_delivery_profile("example_film_delivery")
        self.assertTrue(profile.example_only)
        self.assertIsNone(profile.video.frame_rate_fps)
        self.assertIsNone(profile.audio.channels)
        self.assertIsNone(profile.subtitles.format)
        self.assertIsNone(profile.delivery.localized_versions)
        self.assertIn("Example-only", profile.notice)

    def test_measured_constraints_compare_against_profile_and_missing_fields_stay_unverified(self) -> None:
        profile = _profile(example_only=False)
        with (
            patch("app.services.delivery_qc.probe_delivery_video", return_value=_measured_master()),
            patch(
                "app.services.delivery_qc._run_filter",
                return_value="I: -25.5 LUFS\nPeak: -2.0 dBFS",
            ),
        ):
            _, checks = run_delivery_qc(Path("master.mp4"), profile)

        by_id = {check.check_id: check for check in checks}
        for check_id in (
            "delivery_container",
            "delivery_video_codec",
            "delivery_frame_rate",
            "delivery_width",
            "delivery_height",
            "delivery_aspect_ratio",
            "delivery_audio_loudness",
            "delivery_audio_true_peak",
        ):
            with self.subTest(check=check_id):
                self.assertEqual(by_id[check_id].status, "complete")
        self.assertEqual(by_id["delivery_hdr_metadata"].status, "complete")
        self.assertEqual(by_id["delivery_subtitle_stream_start"].status, "complete")
        self.assertEqual(by_id["delivery_subtitle_content_sync"].status, "incomplete")
        self.assertEqual(by_id["delivery_black_frames"].status, "incomplete")

    def test_measured_mismatch_is_not_reported_as_pass(self) -> None:
        profile = _profile(example_only=False)
        metadata = _measured_master()
        metadata["video_codec"] = "hevc"
        with (
            patch("app.services.delivery_qc.probe_delivery_video", return_value=metadata),
            patch(
                "app.services.delivery_qc._run_filter",
                return_value="I: -24.0 LUFS\nPeak: -1.0 dBFS",
            ),
        ):
            _, checks = run_delivery_qc(Path("master.mp4"), profile)

        by_id = {check.check_id: check for check in checks}
        self.assertEqual(by_id["delivery_video_codec"].status, "incomplete")
        self.assertFalse(by_id["delivery_video_codec"].measured_values["conformant"])
        self.assertEqual(by_id["delivery_audio_loudness"].status, "incomplete")
        self.assertEqual(by_id["delivery_audio_true_peak"].status, "incomplete")

    def test_profile_file_identifier_must_match_filename(self) -> None:
        content = _profile(example_only=True).model_dump(mode="json")
        with tempfile.TemporaryDirectory(prefix="delivery-profile-test-") as directory:
            path = Path(directory) / "different_id.json"
            path.write_text(json.dumps(content), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "must match profile_id"):
                from app.services.delivery_qc import load_delivery_profile

                load_delivery_profile(path)

    def test_optional_vmaf_does_not_run_without_a_reference_master(self) -> None:
        with patch("app.services.delivery_qc.run_vmaf_check") as calculate:
            result = run_optional_vmaf_check(Path("master.mp4"), None, 10)
        self.assertIsNone(result)
        calculate.assert_not_called()

    def test_vmaf_result_is_informational_and_records_the_ffmpeg_build(self) -> None:
        responses = [
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="ffmpeg version test-build\nconfiguration: --enable-libvmaf",
                stderr="",
            ),
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="",
                stderr="VMAF score: 97.250000",
            ),
        ]
        with (
            patch("app.services.delivery_qc.get_settings", return_value=type("S", (), {"ffmpeg_bin": "ffmpeg"})()),
            patch("app.services.delivery_qc.shutil.which", return_value="ffmpeg.exe"),
            patch("app.services.delivery_qc.subprocess.run", side_effect=responses) as run,
        ):
            result = run_vmaf_check(Path("master.mp4"), Path("reference.mp4"), 30)

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.measured_values["score"], 97.25)
        self.assertIsNone(result.measured_values["conformant"])
        self.assertEqual(result.measured_values["ffmpeg_build"], "ffmpeg version test-build")
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
