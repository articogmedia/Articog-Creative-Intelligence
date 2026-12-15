import unittest
from unittest.mock import patch
from pathlib import Path

import cv2
import numpy as np

from app.services.media.ocr import OCRTextBlock, _parse_result, _recognition_models
from app.services.media.checks import _motion_cut_rhythm_check
from app.services.media.motion import (
    MotionCutRhythmFailure,
    detect_motion_discontinuities,
    measure_motion_cut_rhythm,
)
from app.services.media.scenes import select_scene_frame_times


class _Timecode:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def get_seconds(self) -> float:
        return self.seconds


class _FakeCapture:
    def __init__(self, frames: list[np.ndarray]) -> None:
        self.frames = frames
        self.position = 0

    def get(self, property_id: int) -> float:
        if property_id == cv2.CAP_PROP_FPS:
            return 1.0
        if property_id == cv2.CAP_PROP_FRAME_COUNT:
            return float(len(self.frames))
        return 0.0

    def set(self, property_id: int, value: float) -> bool:
        if property_id != cv2.CAP_PROP_POS_FRAMES:
            return False
        self.position = int(value)
        return True

    def read(self) -> tuple[bool, np.ndarray]:
        if self.position >= len(self.frames):
            return False, np.empty((0, 0, 3), dtype=np.uint8)
        frame = self.frames[self.position]
        self.position += 1
        return True, frame

    def release(self) -> None:
        return None


class LocalMediaTests(unittest.TestCase):
    def test_scene_selection_samples_midpoints_and_caps_frame_count(self) -> None:
        scenes = [
            (_Timecode(index * 2), _Timecode(index * 2 + 1))
            for index in range(10)
        ]
        plan = select_scene_frame_times(
            Path("video.mp4"),
            20,
            max_frames=3,
            scene_detector=lambda _path: scenes,
        )

        self.assertEqual(plan.scene_count, 10)
        self.assertEqual(plan.timestamps_seconds, [2.5, 10.5, 16.5])

    def test_paddle_ocr_result_preserves_text_position_and_confidence(self) -> None:
        result = _parse_result(
            {
                "res": {
                    "dt_polys": [[[1, 2], [11, 2], [11, 8], [1, 8]]],
                    "rec_texts": [" Offer "],
                    "rec_scores": [0.93],
                }
            }
        )

        self.assertEqual(
            result,
            [OCRTextBlock("Offer", 0.93, ((1.0, 2.0), (11.0, 2.0), (11.0, 8.0), (1.0, 8.0)))],
        )

    def test_ocr_selects_indic_recognizer_and_default_recognizer(self) -> None:
        self.assertEqual(
            _recognition_models("Hindi"),
            ("devanagari_PP-OCRv5_mobile_rec", "PP-OCRv5_mobile_rec"),
        )
        self.assertEqual(
            _recognition_models("Telugu"),
            ("te_PP-OCRv5_mobile_rec", "PP-OCRv5_mobile_rec"),
        )

    def test_motion_cut_rhythm_measures_seconds_cuts_and_pacing(self) -> None:
        black = np.zeros((100, 100, 3), dtype=np.uint8)
        white = np.full((100, 100, 3), 255, dtype=np.uint8)
        capture = _FakeCapture([black, white, white])
        scenes = [
            (_Timecode(0), _Timecode(1)),
            (_Timecode(1), _Timecode(2)),
            (_Timecode(2), _Timecode(3)),
        ]

        result = measure_motion_cut_rhythm(
            Path("video.mp4"),
            scene_detector=lambda _path: scenes,
            capture_factory=lambda _path: capture,
        )

        self.assertEqual(result.cut_timestamps, [0.0, 1.0, 2.0])
        self.assertEqual(result.motion_per_second, [0.0, 100.0, 0.0])
        self.assertEqual(result.hook_motion_score, 33.3)
        self.assertEqual(result.pacing_score, 100.0)
        self.assertEqual(result.cut_rate_per_minute, 60.0)

    def test_motion_cut_rhythm_failure_is_explicit(self) -> None:
        capture = _FakeCapture([])

        with self.assertRaises(MotionCutRhythmFailure) as context:
            measure_motion_cut_rhythm(
                Path("video.mp4"),
                scene_detector=lambda _path: [(_Timecode(0), _Timecode(1))],
                capture_factory=lambda _path: capture,
            )

        self.assertEqual(context.exception.code, "MOTION_VIDEO_METADATA_UNAVAILABLE")

    def test_motion_cut_rhythm_failure_is_recorded_as_incomplete(self) -> None:
        with patch(
            "app.services.media.checks.measure_motion_cut_rhythm",
            side_effect=MotionCutRhythmFailure(
                "MOTION_FRAME_READ_FAILED",
                "OpenCV could not read a sampled video frame.",
            ),
        ):
            check = _motion_cut_rhythm_check(Path("video.mp4"))

        self.assertEqual(check.status, "incomplete")
        self.assertEqual(check.error_code, "MOTION_FRAME_READ_FAILED")

    def test_motion_discontinuity_heuristic_flags_outliers_for_human_review(self) -> None:
        discontinuities = detect_motion_discontinuities([1.0, 1.1, 1.0, 4.0])

        self.assertEqual(len(discontinuities), 1)
        self.assertEqual(discontinuities[0].frame_index_a, 3)
        self.assertEqual(discontinuities[0].frame_index_b, 4)
        self.assertGreater(discontinuities[0].ratio, 3.0)


if __name__ == "__main__":
    unittest.main()
