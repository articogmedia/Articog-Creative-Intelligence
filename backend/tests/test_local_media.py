import unittest
from pathlib import Path

from app.services.media.ocr import OCRTextBlock, _parse_result, _recognition_models
from app.services.media.scenes import select_scene_frame_times


class _Timecode:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def get_seconds(self) -> float:
        return self.seconds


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


if __name__ == "__main__":
    unittest.main()
