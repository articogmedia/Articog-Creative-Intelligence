from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.services.film_edit_checks import (
    build_cut_continuity_check,
    parse_audio_packet_timeline,
    run_film_edit_checks,
)


class FilmEditChecksTests(unittest.TestCase):
    def test_audio_packet_timeline_detects_gaps_and_overlaps(self) -> None:
        discontinuities, packet_count = parse_audio_packet_timeline(
            "0.000,0.020\n"
            "0.020,0.020\n"
            "0.500,0.020\n"
            "0.300,0.020\n"
            "N/A,N/A\n"
        )

        self.assertEqual(packet_count, 4)
        self.assertEqual([item["kind"] for item in discontinuities], ["gap", "overlap_or_jump"])
        self.assertAlmostEqual(float(discontinuities[0]["delta_seconds"]), 0.46)
        self.assertAlmostEqual(float(discontinuities[1]["delta_seconds"]), -0.22)

    def test_cut_continuity_flags_are_incomplete_heuristic_observations(self) -> None:
        result = build_cut_continuity_check(
            [0.0, 4.5, 8.0],
            [{"frame_index_a": 2, "frame_index_b": 3, "diff": 4.0, "baseline": 1.0, "ratio": 4.0}],
        )

        self.assertEqual(result["status"], "incomplete")
        self.assertTrue(result["measured_values"]["heuristic_only"])
        self.assertEqual(
            result["measured_values"]["possible_flags"],
            [{"cut_time_seconds": 4.5, "estimated_change_time_seconds": 4.0}],
        )

    def test_run_film_edit_checks_reports_gap_and_keeps_unavailable_checks_incomplete(self) -> None:
        settings = SimpleNamespace(ffprobe_bin="ffprobe", media_timeout_seconds=5)
        rhythm = SimpleNamespace(
            cut_timestamps=[0.0, 4.5],
            motion_discontinuities=[
                SimpleNamespace(
                    frame_index_a=2,
                    frame_index_b=3,
                    diff=4.0,
                    baseline=1.0,
                    ratio=4.0,
                )
            ],
        )
        with (
            patch(
                "app.services.film_edit_checks.probe_video",
                return_value={"has_audio": True, "audio_codec": "aac", "duration_seconds": 10.0},
            ),
            patch(
                "app.services.film_edit_checks._run_filter",
                return_value="silence_start: 2.0\nsilence_end: 2.5\n",
            ),
            patch("app.services.film_edit_checks.get_settings", return_value=settings),
            patch("app.services.film_edit_checks.shutil.which", return_value=None),
            patch("app.services.film_edit_checks.measure_motion_cut_rhythm", return_value=rhythm),
        ):
            checks = run_film_edit_checks(Path("fixture.mp4"))

        by_id = {check["check_id"]: check for check in checks}
        self.assertEqual(by_id["film_audio_gaps"]["status"], "complete")
        self.assertEqual(by_id["film_audio_gaps"]["measured_values"]["intervals"][0]["duration_seconds"], 0.5)
        self.assertEqual(by_id["film_audio_timestamps"]["status"], "incomplete")
        self.assertEqual(by_id["film_cut_continuity"]["status"], "incomplete")
        self.assertTrue(by_id["film_cut_continuity"]["measured_values"]["possible_flags"])


if __name__ == "__main__":
    unittest.main()
