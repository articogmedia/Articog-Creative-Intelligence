from __future__ import annotations

import json
import math
import re
from typing import Any, Literal


FilmSourceFormat = Literal["edl", "otio", "timecode_mapping"]
TimecodeMode = Literal["drop_frame", "non_drop_frame"]
_TIMECODE_PATTERN = re.compile(r"^(\d{2,6}):([0-5]\d):([0-5]\d)([:;])(\d{2})$")
_SCENE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_MAX_SPLIT_SEGMENTS = 500
_MAX_OTIO_TRACK_ITEMS = 2_000


def split_film_source(
    source_format: FilmSourceFormat,
    source_text: str,
    *,
    frame_rate: float | None,
    timecode_mode: TimecodeMode,
) -> list[dict[str, Any]]:
    if timecode_mode not in {"drop_frame", "non_drop_frame"}:
        raise ValueError("Timecode mode must be drop_frame or non_drop_frame.")
    if source_format == "edl":
        if frame_rate is None:
            raise ValueError("A frame rate is required to parse an EDL.")
        return _parse_edl(source_text, frame_rate, timecode_mode)
    if source_format == "otio":
        return _parse_otio(source_text, frame_rate, timecode_mode)
    if source_format == "timecode_mapping":
        if frame_rate is None:
            raise ValueError("A frame rate is required for a timecode mapping.")
        return _parse_timecode_mapping(source_text, frame_rate, timecode_mode)
    raise ValueError("The source format is not supported.")


def _validate_rate(frame_rate: float, timecode_mode: TimecodeMode) -> tuple[float, int, int]:
    if isinstance(frame_rate, bool):
        raise ValueError("Frame rate must be a finite value between 0 and 240.")
    try:
        frame_rate = float(frame_rate)
    except (OverflowError, TypeError, ValueError) as error:
        raise ValueError("Frame rate must be a finite value between 0 and 240.") from error
    if not math.isfinite(frame_rate) or frame_rate <= 0 or frame_rate > 240:
        raise ValueError("Frame rate must be a finite value between 0 and 240.")
    if abs(frame_rate - 29.97) < 0.01:
        actual_rate, nominal_rate, dropped_frames = 30000 / 1001, 30, 2
    elif abs(frame_rate - 59.94) < 0.01:
        actual_rate, nominal_rate, dropped_frames = 60000 / 1001, 60, 4
    elif abs(frame_rate - 23.976) < 0.01:
        actual_rate, nominal_rate, dropped_frames = 24000 / 1001, 24, 0
    else:
        nominal_rate = round(frame_rate)
        if abs(frame_rate - nominal_rate) > 0.001:
            raise ValueError("Only standard integer or 23.976/29.97/59.94 frame rates are supported.")
        actual_rate, dropped_frames = frame_rate, 0
    if timecode_mode == "drop_frame" and dropped_frames == 0:
        raise ValueError("Drop-frame timecode requires a 29.97 or 59.94 fps source.")
    return actual_rate, nominal_rate, dropped_frames


def _timecode_seconds(
    timecode: str,
    frame_rate: float,
    timecode_mode: TimecodeMode,
) -> float:
    match = _TIMECODE_PATTERN.fullmatch(timecode.strip())
    if match is None:
        raise ValueError(f"Invalid timecode {timecode!r}; expected HH:MM:SS:FF.")
    hours, minutes, seconds, separator, frames = match.groups()
    actual_rate, nominal_rate, dropped_frames = _validate_rate(frame_rate, timecode_mode)
    frame_number = int(frames)
    if frame_number >= nominal_rate:
        raise ValueError(f"Timecode frame number exceeds the frame rate: {timecode!r}.")
    if separator == ";" and timecode_mode != "drop_frame":
        raise ValueError("Semicolon timecodes require drop-frame mode.")
    if separator == ":" and timecode_mode == "drop_frame":
        raise ValueError("Drop-frame timecodes must use a semicolon frame separator.")
    if (
        timecode_mode == "drop_frame"
        and int(minutes) % 10 != 0
        and int(seconds) == 0
        and frame_number < dropped_frames
    ):
        raise ValueError(f"Timecode {timecode!r} uses a frame number omitted by drop-frame timecode.")
    total_minutes = int(hours) * 60 + int(minutes)
    total_frames = (
        ((int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * nominal_rate)
        + frame_number
    )
    if timecode_mode == "drop_frame":
        total_frames -= dropped_frames * (total_minutes - total_minutes // 10)
    return total_frames / actual_rate


def _format_timecode(
    seconds: float,
    frame_rate: float,
    timecode_mode: TimecodeMode,
) -> str:
    actual_rate, nominal_rate, dropped_frames = _validate_rate(frame_rate, timecode_mode)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("A non-negative finite time is required to format timecode.")
    elapsed_frames = round(seconds * actual_rate)
    timecode_frames = elapsed_frames
    separator = ":"
    if timecode_mode == "drop_frame":
        frames_per_ten_minutes = nominal_rate * 600 - dropped_frames * 9
        ten_minute_blocks, remainder = divmod(elapsed_frames, frames_per_ten_minutes)
        dropped_before_remainder = (
            dropped_frames
            * max(0, (remainder - dropped_frames) // (nominal_rate * 60 - dropped_frames))
        )
        timecode_frames += dropped_frames * 9 * ten_minute_blocks + dropped_before_remainder
        separator = ";"
    frames_per_hour = nominal_rate * 3600
    hours, remaining_frames = divmod(timecode_frames, frames_per_hour)
    minutes, remaining_frames = divmod(remaining_frames, nominal_rate * 60)
    whole_seconds, frame_number = divmod(remaining_frames, nominal_rate)
    return (
        f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}"
        f"{separator}{frame_number:02d}"
    )


def _segment(
    *,
    scene_id: str,
    timeline_order: int,
    screen_start: float,
    screen_end: float,
    source_start: float,
    source_end: float,
    frame_rate: float,
    timecode_mode: TimecodeMode,
    source_timecode_start: str | None,
    source_timecode_end: str | None,
) -> dict[str, Any]:
    if not _SCENE_ID_PATTERN.fullmatch(scene_id):
        raise ValueError(f"Invalid scene ID {scene_id!r}.")
    timestamps = (screen_start, screen_end, source_start, source_end, frame_rate)
    if not all(math.isfinite(value) for value in timestamps):
        raise ValueError(f"Scene segment {scene_id!r} contains a non-finite timestamp.")
    if min(screen_start, screen_end, source_start, source_end) < 0:
        raise ValueError(f"Scene segment {scene_id!r} contains a negative timestamp.")
    if screen_end <= screen_start or source_end <= source_start:
        raise ValueError(f"Scene segment {scene_id!r} has a non-positive duration.")
    return {
        "scene_id": scene_id,
        "timeline_order": timeline_order,
        "screen_time_start_seconds": screen_start,
        "screen_time_end_seconds": screen_end,
        "source_pts_start_seconds": source_start,
        "source_pts_end_seconds": source_end,
        "source_timecode_start": source_timecode_start,
        "source_timecode_end": source_timecode_end,
        "frame_rate": frame_rate,
        "timecode_mode": timecode_mode,
    }


def _timeline_ordered(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        segments,
        key=lambda segment: (
            segment["screen_time_start_seconds"],
            segment["screen_time_end_seconds"],
            segment["scene_id"],
        ),
    )
    for previous, current in zip(ordered, ordered[1:]):
        if current["screen_time_start_seconds"] < previous["screen_time_end_seconds"]:
            raise ValueError("Overlapping edit events cannot be split safely.")
    return [
        {**segment, "timeline_order": index}
        for index, segment in enumerate(ordered)
    ]


def _parse_edl(
    source_text: str,
    frame_rate: float,
    timecode_mode: TimecodeMode,
) -> list[dict[str, Any]]:
    _validate_rate(frame_rate, timecode_mode)
    segments: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    declared_mode_seen = False
    for line_number, line in enumerate(source_text.splitlines(), start=1):
        stripped = line.strip()
        if len(stripped) > 4_096:
            raise ValueError(f"EDL line {line_number} exceeds the supported line length.")
        if stripped.upper().startswith("FCM:"):
            if declared_mode_seen:
                raise ValueError("The EDL contains more than one FCM timecode-mode declaration.")
            declared_mode_seen = True
            declared_mode = stripped.split(":", maxsplit=1)[1].strip().upper()
            expected_mode = "DROP FRAME" if timecode_mode == "drop_frame" else "NON-DROP FRAME"
            if declared_mode != expected_mode:
                raise ValueError(
                    f"EDL timecode mode {declared_mode!r} conflicts with the selected {timecode_mode} mode."
                )
            continue
        if not stripped or stripped.startswith("*") or stripped.upper().startswith("TITLE:"):
            continue
        if not stripped[0].isdigit():
            raise ValueError(f"EDL line {line_number} has an unsupported header or event.")
        fields = stripped.split()
        if len(fields) < 8 or not fields[0].isdigit():
            raise ValueError(f"EDL line {line_number} is not a supported event.")
        if fields[2].upper() != "V" or fields[3].upper() != "C":
            raise ValueError(
                f"EDL line {line_number} uses an unsupported track or transition; only video cuts are supported."
            )
        event_id = fields[0]
        scene_id = f"edl-{event_id}"
        if scene_id in seen_ids:
            raise ValueError(f"EDL event ID {event_id!r} is duplicated.")
        seen_ids.add(scene_id)
        if len(segments) >= _MAX_SPLIT_SEGMENTS:
            raise ValueError(f"Edit-list splitting is limited to {_MAX_SPLIT_SEGMENTS} scenes.")
        source_in, source_out, record_in, record_out = fields[-4:]
        source_start = _timecode_seconds(source_in, frame_rate, timecode_mode)
        source_end = _timecode_seconds(source_out, frame_rate, timecode_mode)
        screen_start = _timecode_seconds(record_in, frame_rate, timecode_mode)
        screen_end = _timecode_seconds(record_out, frame_rate, timecode_mode)
        segments.append(
            _segment(
                scene_id=scene_id,
                timeline_order=len(segments),
                screen_start=screen_start,
                screen_end=screen_end,
                source_start=source_start,
                source_end=source_end,
                frame_rate=frame_rate,
                timecode_mode=timecode_mode,
                source_timecode_start=source_in,
                source_timecode_end=source_out,
            )
        )
    if not segments:
        raise ValueError("The EDL contains no supported edit events.")
    return _timeline_ordered(segments)


def _parse_timecode_mapping(
    source_text: str,
    frame_rate: float,
    timecode_mode: TimecodeMode,
) -> list[dict[str, Any]]:
    document = _parse_json_document(source_text, "The timecode mapping")
    if not isinstance(document, dict) or not isinstance(document.get("segments"), list):
        raise ValueError("The timecode mapping must contain a segments array.")
    segments: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(document["segments"]):
        if not isinstance(item, dict):
            raise ValueError(f"Timecode mapping segment {index + 1} must be an object.")
        scene_id = item.get("scene_id", f"map-{index + 1:04}")
        if not isinstance(scene_id, str):
            raise ValueError(f"Timecode mapping segment {index + 1} has an invalid scene_id.")
        if scene_id in seen_ids:
            raise ValueError(f"Timecode mapping scene ID {scene_id!r} is duplicated.")
        seen_ids.add(scene_id)
        if len(segments) >= _MAX_SPLIT_SEGMENTS:
            raise ValueError(f"Edit-list splitting is limited to {_MAX_SPLIT_SEGMENTS} scenes.")
        source_in = item.get("source_in")
        source_out = item.get("source_out")
        record_in = item.get("record_in")
        record_out = item.get("record_out")
        if not all(isinstance(value, str) for value in (source_in, source_out, record_in, record_out)):
            raise ValueError(
                f"Timecode mapping segment {index + 1} requires source_in, source_out, record_in, and record_out."
            )
        segments.append(
            _segment(
                scene_id=scene_id,
                timeline_order=index,
                screen_start=_timecode_seconds(record_in, frame_rate, timecode_mode),
                screen_end=_timecode_seconds(record_out, frame_rate, timecode_mode),
                source_start=_timecode_seconds(source_in, frame_rate, timecode_mode),
                source_end=_timecode_seconds(source_out, frame_rate, timecode_mode),
                frame_rate=frame_rate,
                timecode_mode=timecode_mode,
                source_timecode_start=source_in,
                source_timecode_end=source_out,
            )
        )
    if not segments:
        raise ValueError("The timecode mapping contains no segments.")
    return _timeline_ordered(segments)


def _rational_time_seconds(value: object, *, label: str) -> tuple[float, float]:
    if not isinstance(value, dict):
        raise ValueError(f"OTIO {label} must contain a value and rate.")
    raw_value, raw_rate = value.get("value"), value.get("rate")
    if (
        isinstance(raw_value, bool)
        or isinstance(raw_rate, bool)
        or not isinstance(raw_value, (int, float))
        or not isinstance(raw_rate, (int, float))
    ):
        raise ValueError(f"OTIO {label} has an invalid rational time.")
    try:
        numeric_value = float(raw_value)
        numeric_rate = float(raw_rate)
    except (OverflowError, ValueError) as error:
        raise ValueError(f"OTIO {label} has an invalid rational time.") from error
    if (
        not math.isfinite(numeric_value)
        or not math.isfinite(numeric_rate)
        or numeric_value < 0
        or numeric_rate <= 0
    ):
        raise ValueError(f"OTIO {label} has an invalid rational time.")
    seconds = numeric_value / numeric_rate
    if not math.isfinite(seconds):
        raise ValueError(f"OTIO {label} exceeds the supported time range.")
    return seconds, numeric_rate


def _parse_json_document(source_text: str, label: str) -> Any:
    def reject_constant(value: str) -> None:
        raise ValueError(f"{label} contains an invalid numeric constant {value}.")

    def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        document: dict[str, object] = {}
        for key, value in pairs:
            if key in document:
                raise ValueError(f"{label} contains a duplicate JSON key.")
            document[key] = value
        return document

    try:
        return json.loads(
            source_text,
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicate_keys,
        )
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"{label} must be valid JSON.") from error


def _parse_otio(
    source_text: str,
    requested_frame_rate: float | None,
    timecode_mode: TimecodeMode,
) -> list[dict[str, Any]]:
    if requested_frame_rate is not None:
        _validate_rate(requested_frame_rate, timecode_mode)
    timeline = _parse_json_document(source_text, "The OTIO document")
    if not isinstance(timeline, dict) or not isinstance(timeline.get("tracks"), dict):
        raise ValueError("OTIO JSON must contain a timeline tracks object.")
    children = timeline["tracks"].get("children")
    if not isinstance(children, list):
        raise ValueError("OTIO timeline tracks must contain a children array.")
    video_tracks = [
        track
        for track in children
        if isinstance(track, dict)
        and isinstance(track.get("OTIO_SCHEMA"), str)
        and track["OTIO_SCHEMA"].startswith("Track.")
        and track.get("kind") == "Video"
    ]
    if len(video_tracks) != 1:
        raise ValueError("OTIO splitting requires exactly one explicitly identified video track.")
    track_children = video_tracks[0].get("children")
    if not isinstance(track_children, list):
        raise ValueError("OTIO video track must contain a children array.")
    if len(track_children) > _MAX_OTIO_TRACK_ITEMS:
        raise ValueError(f"OTIO video track is limited to {_MAX_OTIO_TRACK_ITEMS} items.")

    segments: list[dict[str, Any]] = []
    screen_cursor = 0.0
    used_ids: set[str] = set()
    for item in track_children:
        if not isinstance(item, dict):
            raise ValueError("OTIO track items must be objects.")
        schema = item.get("OTIO_SCHEMA")
        if not isinstance(schema, str):
            raise ValueError("OTIO track items require a valid OTIO_SCHEMA.")
        if re.fullmatch(r"(?:Clip|Gap)\.\d+", schema) is None:
            raise ValueError("OTIO track item has an unsupported schema.")
        source_range = item.get("source_range")
        if schema.startswith("Gap."):
            if not isinstance(source_range, dict):
                raise ValueError("OTIO gaps require a source_range.")
            gap_seconds, _ = _rational_time_seconds(
                source_range.get("duration"),
                label="gap duration",
            )
            screen_cursor += gap_seconds
            continue
        if not schema.startswith("Clip."):
            raise ValueError("OTIO transitions and unsupported track items cannot be split safely.")
        if not isinstance(source_range, dict):
            raise ValueError("OTIO clips require a source_range.")
        effects = item.get("effects", [])
        if not isinstance(effects, list) or effects:
            raise ValueError("OTIO clip effects cannot be mapped safely.")
        source_start, source_rate = _rational_time_seconds(
            source_range.get("start_time"),
            label="clip start_time",
        )
        duration, _ = _rational_time_seconds(
            source_range.get("duration"),
            label="clip duration",
        )
        if requested_frame_rate is not None and abs(source_rate - requested_frame_rate) > 0.01:
            raise ValueError("The requested frame rate does not match the OTIO source rate.")
        _validate_rate(source_rate, timecode_mode)
        name = item.get("name")
        base_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()) if isinstance(name, str) else ""
        scene_id = f"otio-{base_name[:100]}" if base_name else f"otio-{len(segments) + 1:04}"
        if not _SCENE_ID_PATTERN.fullmatch(scene_id):
            scene_id = f"otio-{len(segments) + 1:04}"
        if scene_id in used_ids:
            raise ValueError(f"OTIO clip name {scene_id!r} is duplicated.")
        used_ids.add(scene_id)
        if len(segments) >= _MAX_SPLIT_SEGMENTS:
            raise ValueError(f"Edit-list splitting is limited to {_MAX_SPLIT_SEGMENTS} scenes.")
        segments.append(
            _segment(
                scene_id=scene_id,
                timeline_order=len(segments),
                screen_start=screen_cursor,
                screen_end=screen_cursor + duration,
                source_start=source_start,
                source_end=source_start + duration,
                frame_rate=source_rate,
                timecode_mode=timecode_mode,
                source_timecode_start=_format_timecode(
                    source_start,
                    source_rate,
                    timecode_mode,
                ),
                source_timecode_end=_format_timecode(
                    source_start + duration,
                    source_rate,
                    timecode_mode,
                ),
            )
        )
        screen_cursor += duration
    if not segments:
        raise ValueError("The OTIO video track contains no clips.")
    return _timeline_ordered(segments)
