import json
import unittest

from app.services.film_timecodes import split_film_source


class FilmTimecodeTests(unittest.TestCase):
    def test_edl_preserves_source_pts_and_record_timeline_offsets(self) -> None:
        segments = split_film_source(
            "edl",
            (
                "TITLE: Fixture\n"
                "FCM: NON-DROP FRAME\n"
                "001 AX V C 00:00:10:00 00:00:12:00 01:00:00:00 01:00:02:00\n"
            ),
            frame_rate=24,
            timecode_mode="non_drop_frame",
        )

        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["scene_id"], "edl-001")
        self.assertEqual(segments[0]["source_pts_start_seconds"], 10.0)
        self.assertEqual(segments[0]["source_pts_end_seconds"], 12.0)
        self.assertEqual(segments[0]["screen_time_start_seconds"], 3600.0)
        self.assertEqual(segments[0]["source_timecode_start"], "00:00:10:00")

    def test_edl_is_ordered_by_record_timeline_not_file_row_order(self) -> None:
        segments = split_film_source(
            "edl",
            (
                "001 AX V C 00:00:10:00 00:00:12:00 00:00:02:00 00:00:04:00\n"
                "002 AX V C 00:00:20:00 00:00:22:00 00:00:00:00 00:00:02:00\n"
            ),
            frame_rate=24,
            timecode_mode="non_drop_frame",
        )

        self.assertEqual([segment["scene_id"] for segment in segments], ["edl-002", "edl-001"])
        self.assertEqual([segment["timeline_order"] for segment in segments], [0, 1])

    def test_drop_frame_conversion_and_dropped_frame_validation(self) -> None:
        mapping = json.dumps(
            {
                "segments": [
                    {
                        "scene_id": "df-scene",
                        "source_in": "00:01:00;02",
                        "source_out": "00:01:01;02",
                        "record_in": "00:01:00;02",
                        "record_out": "00:01:01;02",
                    }
                ]
            }
        )

        segments = split_film_source(
            "timecode_mapping",
            mapping,
            frame_rate=29.97,
            timecode_mode="drop_frame",
        )
        self.assertAlmostEqual(segments[0]["source_pts_start_seconds"], 60.06, places=2)
        self.assertAlmostEqual(
            segments[0]["source_pts_end_seconds"] - segments[0]["source_pts_start_seconds"],
            1.001,
            places=2,
        )

        invalid = mapping.replace("00:01:00;02", "00:01:00;00", 1)
        with self.assertRaisesRegex(ValueError, "omitted by drop-frame"):
            split_film_source(
                "timecode_mapping",
                invalid,
                frame_rate=29.97,
                timecode_mode="drop_frame",
            )

    def test_otio_video_track_preserves_clip_pts_and_gaps(self) -> None:
        document = {
            "OTIO_SCHEMA": "Timeline.1",
            "tracks": {
                "children": [
                    {
                        "OTIO_SCHEMA": "Track.1",
                        "kind": "Video",
                        "children": [
                            {
                                "OTIO_SCHEMA": "Clip.2",
                                "name": "Opening scene",
                                "source_range": {
                                    "start_time": {"value": 24, "rate": 24},
                                    "duration": {"value": 24, "rate": 24},
                                },
                            },
                            {
                                "OTIO_SCHEMA": "Gap.1",
                                "source_range": {
                                    "duration": {"value": 12, "rate": 24},
                                },
                            },
                            {
                                "OTIO_SCHEMA": "Clip.2",
                                "name": "Return",
                                "source_range": {
                                    "start_time": {"value": 48, "rate": 24},
                                    "duration": {"value": 24, "rate": 24},
                                },
                            },
                        ],
                    }
                ]
            },
        }

        segments = split_film_source(
            "otio",
            json.dumps(document),
            frame_rate=24,
            timecode_mode="non_drop_frame",
        )

        self.assertEqual([segment["scene_id"] for segment in segments], [
            "otio-Opening-scene",
            "otio-Return",
        ])
        self.assertEqual(segments[0]["source_pts_start_seconds"], 1.0)
        self.assertEqual(segments[0]["screen_time_end_seconds"], 1.0)
        self.assertEqual(segments[1]["screen_time_start_seconds"], 1.5)
        self.assertIsNone(segments[1]["source_timecode_start"])

    def test_unsupported_drop_frame_rate_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires a 29.97 or 59.94"):
            split_film_source(
                "timecode_mapping",
                json.dumps(
                    {
                        "segments": [
                            {
                                "source_in": "00:00:00;00",
                                "source_out": "00:00:01;00",
                                "record_in": "00:00:00;00",
                                "record_out": "00:00:01;00",
                            }
                        ]
                    }
                ),
                frame_rate=24,
                timecode_mode="drop_frame",
            )

    def test_edl_declared_timecode_mode_must_match_selected_mode(self) -> None:
        with self.assertRaisesRegex(ValueError, "conflicts with the selected"):
            split_film_source(
                "edl",
                (
                    "FCM: DROP FRAME\n"
                    "001 AX V C 00:00:00:00 00:00:02:00 00:00:00:00 00:00:02:00\n"
                ),
                frame_rate=29.97,
                timecode_mode="non_drop_frame",
            )


if __name__ == "__main__":
    unittest.main()
