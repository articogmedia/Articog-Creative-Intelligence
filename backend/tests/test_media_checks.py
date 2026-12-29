from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.services.media.checks import run_technical_checks
from video_fixtures import generate_video_fixtures


class FFmpegTechnicalChecksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ffmpeg = shutil.which("ffmpeg")
        cls.ffprobe = shutil.which("ffprobe")
        if cls.ffmpeg is None or cls.ffprobe is None:
            raise unittest.SkipTest("FFmpeg and ffprobe are required for generated-media checks.")
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="articog-technical-checks-")
        cls.root = Path(cls.temp_dir.name)
        cls.videos = generate_video_fixtures(cls.root, cls.ffmpeg)
        cls.settings = SimpleNamespace(
            ffmpeg_bin=cls.ffmpeg,
            ffprobe_bin=cls.ffprobe,
            media_timeout_seconds=30,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "temp_dir"):
            cls.temp_dir.cleanup()

    def _check(self, path: Path, profile: str = "meta_ad"):
        stages: list[tuple[str, int]] = []
        with (
            patch("app.services.media.checks.get_settings", return_value=self.settings),
            patch("app.services.media.ffmpeg.get_settings", return_value=self.settings),
        ):
            report = run_technical_checks(path, profile, lambda stage, progress: stages.append((stage, progress)))
        self.assertEqual(stages, sorted(stages, key=lambda stage: stage[1]))
        return report

    def test_black_section_is_measured_and_brand_film_never_marks_it_must_fix(self) -> None:
        report = self._check(self.videos["black"], "brand_film")
        black_findings = [finding for finding in report.findings if finding.code == "VIDEO_BLACK_INTERVAL"]

        self.assertTrue(black_findings)
        self.assertEqual(black_findings[0].severity.value, "can_accept")
        self.assertIn("Measured black interval:", black_findings[0].measured_evidence)
        self.assertGreater(black_findings[0].end_seconds, black_findings[0].start_seconds)
        self.assertFalse(
            any(
                finding.code in {"VIDEO_BLACK_INTERVAL", "VIDEO_FROZEN_INTERVAL"}
                and finding.severity.value == "must_fix"
                for finding in report.findings
            )
        )
        self.assertTrue(
            all(
                finding.human_verification_required
                for finding in report.findings
                if finding.code in {"VIDEO_BLACK_INTERVAL", "VIDEO_FROZEN_INTERVAL"}
            )
        )
        missing_audio = next(
            finding for finding in report.findings if finding.code == "AUDIO_STREAM_MISSING"
        )
        self.assertEqual(missing_audio.severity.value, "should_fix")

    def test_youtube_ad_uses_pilot_media_checks_without_delivery_claims(self) -> None:
        report = self._check(self.videos["clean"], "youtube_ad")
        self.assertIn("metadata", {check.check_id for check in report.checks})

    def test_silent_audio_is_reported_with_measured_interval_and_ebur128_status(self) -> None:
        report = self._check(self.videos["silent"])
        silence = [finding for finding in report.findings if finding.code == "AUDIO_SILENCE_INTERVAL"]
        checks = {check.check_id: check for check in report.checks}

        self.assertTrue(silence)
        self.assertIn("Measured silence interval:", silence[0].measured_evidence)
        self.assertGreater(silence[0].end_seconds, silence[0].start_seconds)
        self.assertEqual(checks["loudness"].status, "complete")
        self.assertIn("integrated_loudness_lufs", checks["loudness"].measured_values)
        self.assertIn("true_peak_dbfs", checks["loudness"].measured_values)
        loudness = next(
            finding
            for finding in report.findings
            if finding.code == "AUDIO_LOUDNESS_OUT_OF_RANGE"
        )
        self.assertIn("Measured integrated loudness:", loudness.measured_evidence)
        self.assertIn("target:", loudness.measured_evidence)
        self.assertIn("allowed range:", loudness.measured_evidence)

    def test_clean_video_reports_metadata_without_black_frozen_or_silence_findings(self) -> None:
        report = self._check(self.videos["clean"])
        finding_codes = {finding.code for finding in report.findings}
        checks = {check.check_id: check for check in report.checks}

        self.assertEqual(checks["metadata"].status, "complete")
        self.assertEqual(report.metadata["width"], 320)
        self.assertEqual(report.metadata["height"], 240)
        self.assertEqual(report.metadata["aspect_ratio"], 4 / 3)
        self.assertEqual(report.metadata["frame_rate"], 25.0)
        self.assertNotIn("VIDEO_BLACK_INTERVAL", finding_codes)
        self.assertNotIn("VIDEO_FROZEN_INTERVAL", finding_codes)
        self.assertNotIn("AUDIO_SILENCE_INTERVAL", finding_codes)
        self.assertNotIn("AUDIO_STREAM_MISSING", finding_codes)
        self.assertNotIn("VIDEO_EXPOSURE_CLIPPING_CANDIDATE", finding_codes)
        self.assertNotIn("VIDEO_REPEATED_FRAME_CADENCE_CANDIDATE", finding_codes)
        self.assertNotIn("VIDEO_FLICKER_CANDIDATE", finding_codes)

    def test_picture_signal_checks_flag_exposure_repeats_and_flicker_for_human_review(self) -> None:
        exposure = self._check(self.videos["exposure"])
        repeated = self._check(self.videos["repeated"])
        flicker = self._check(self.videos["flicker"])

        exposure_finding = next(
            finding for finding in exposure.findings
            if finding.code == "VIDEO_EXPOSURE_CLIPPING_CANDIDATE"
        )
        repeated_finding = next(
            finding for finding in repeated.findings
            if finding.code == "VIDEO_REPEATED_FRAME_CADENCE_CANDIDATE"
        )
        flicker_finding = next(
            finding for finding in flicker.findings
            if finding.code == "VIDEO_FLICKER_CANDIDATE"
        )
        for finding in (exposure_finding, repeated_finding, flicker_finding):
            self.assertTrue(finding.human_verification_required)
            self.assertGreater(finding.end_seconds, finding.start_seconds)
        self.assertIn("clipping threshold", exposure_finding.measured_evidence)
        self.assertIn("repeated adjacent frame", repeated_finding.measured_evidence)
        self.assertIn("luminance changes", flicker_finding.description)

    def test_audio_sample_peak_candidate_requires_human_listening_review(self) -> None:
        report = self._check(self.videos["clipped_audio"])
        checks = {check.check_id: check for check in report.checks}
        finding = next(
            finding for finding in report.findings
            if finding.code == "AUDIO_SAMPLE_CLIPPING_CANDIDATE"
        )

        self.assertEqual(checks["audio_sample_clipping"].status, "complete")
        self.assertGreaterEqual(
            checks["audio_sample_clipping"].measured_values["sample_peak_dbfs"],
            checks["audio_sample_clipping"].measured_values["sample_peak_threshold_dbfs"],
        )
        self.assertTrue(finding.human_verification_required)
        self.assertIn("human listening review", finding.description)

    def test_unavailable_ffmpeg_checks_are_reported_incomplete_without_findings(self) -> None:
        settings = SimpleNamespace(
            ffmpeg_bin=str(self.root / "missing-ffmpeg.exe"),
            ffprobe_bin=self.settings.ffprobe_bin,
            media_timeout_seconds=30,
        )
        with (
            patch("app.services.media.checks.get_settings", return_value=settings),
            patch("app.services.media.ffmpeg.get_settings", return_value=settings),
        ):
            report = run_technical_checks(self.videos["clean"], "meta_ad", Mock())

        checks = {check.check_id: check for check in report.checks}
        self.assertEqual(checks["metadata"].status, "complete")
        for check_id in ("black_frames", "frozen_frames", "silence", "loudness"):
            self.assertEqual(checks[check_id].status, "incomplete")
            self.assertEqual(checks[check_id].error_code, "FFMPEG_UNAVAILABLE")
        self.assertFalse(any(finding.code.startswith(("VIDEO_BLACK", "VIDEO_FROZEN", "AUDIO_SILENCE")) for finding in report.findings))


if __name__ == "__main__":
    unittest.main()
