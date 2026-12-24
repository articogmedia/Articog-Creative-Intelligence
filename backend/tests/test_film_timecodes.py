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
        self.assertEqual(segments[0]["source_timecode_start"], "00:00:01:00")
        self.assertEqual(segments[0]["source_timecode_end"], "00:00:02:00")
        self.assertEqual(segments[1]["source_timecode_start"], "00:00:02:00")
        self.assertEqual(segments[1]["source_timecode_end"], "00:00:03:00")

    def test_otio_source_ranges_preserve_drop_frame_timecodes(self) -> None:
        rate = 30_000 / 1_001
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
                                "name": "Drop frame scene",
                                "source_range": {
                                    "start_time": {"value": 1800, "rate": rate},
                                    "duration": {"value": 30, "rate": rate},
                                },
                            }
                        ],
                    }
                ]
            },
        }

        segments = split_film_source(
            "otio",
            json.dumps(document),
            frame_rate=rate,
            timecode_mode="drop_frame",
        )

        self.assertEqual(segments[0]["source_timecode_start"], "00:01:00;02")
        self.assertEqual(segments[0]["source_timecode_end"], "00:01:01;02")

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

    def test_timecode_separator_must_match_selected_mode(self) -> None:
        edl = "001 AX V C 00:00:10:00 00:00:12:00 00:00:00:00 00:00:02:00\n"
        with self.assertRaisesRegex(ValueError, "must use a semicolon"):
            split_film_source(
                "edl",
                edl,
                frame_rate=29.97,
                timecode_mode="drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "Semicolon timecodes"):
            split_film_source(
                "edl",
                edl.replace("00:00:10:00", "00:00:10;00"),
                frame_rate=29.97,
                timecode_mode="non_drop_frame",
            )

    def test_invalid_edl_lines_transitions_and_overlapping_events_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unsupported header or event"):
            split_film_source(
                "edl",
                "not an EDL record\n001 AX V C 00:00:00:00 00:00:01:00 00:00:00:00 00:00:01:00\n",
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "only video cuts"):
            split_film_source(
                "edl",
                "001 AX V D 00:00:00:00 00:00:01:00 00:00:00:00 00:00:01:00\n",
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            split_film_source(
                "edl",
                (
                    "001 AX V C 00:00:00:00 00:00:02:00 00:00:00:00 00:00:02:00\n"
                    "002 AX V C 00:00:02:00 00:00:04:00 00:00:01:00 00:00:03:00\n"
                ),
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )

    def test_otio_effects_and_duplicate_json_keys_are_rejected(self) -> None:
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
                                "name": "Effected clip",
                                "effects": [{"OTIO_SCHEMA": "LinearTimeWarp.1"}],
                                "source_range": {
                                    "start_time": {"value": 0, "rate": 24},
                                    "duration": {"value": 24, "rate": 24},
                                },
                            }
                        ],
                    }
                ]
            },
        }
        with self.assertRaisesRegex(ValueError, "effects cannot be mapped"):
            split_film_source(
                "otio",
                json.dumps(document),
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            split_film_source(
                "otio",
                '{"OTIO_SCHEMA":"Timeline.1","OTIO_SCHEMA":"Timeline.1","tracks":{"children":[]}}',
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "invalid numeric constant"):
            split_film_source(
                "otio",
                '{"OTIO_SCHEMA":"Timeline.1","tracks":{"children":[]},"duration":NaN}',
                frame_rate=24,
                timecode_mode="non_drop_frame",
            )

    def test_otio_rejects_nonfinite_requested_rates_and_rational_overflow(self) -> None:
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
                                "source_range": {
                                    "start_time": {"value": 1e308, "rate": 1e-308},
                                    "duration": {"value": 24, "rate": 24},
                                },
                            }
                        ],
                    }
                ]
            },
        }
        source_text = json.dumps(document)
        with self.assertRaisesRegex(ValueError, "finite value"):
            split_film_source(
                "otio",
                source_text,
                frame_rate=float("nan"),
                timecode_mode="non_drop_frame",
            )
        with self.assertRaisesRegex(ValueError, "exceeds the supported time range"):
            split_film_source(
                "otio",
                source_text,
                frame_rate=None,
                timecode_mode="non_drop_frame",
            )


if __name__ == "__main__":
    unittest.main()
