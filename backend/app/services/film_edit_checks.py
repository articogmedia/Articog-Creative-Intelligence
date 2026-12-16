from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.core.config import get_settings
from app.services.media.checks import MediaCheckFailure, _parse_intervals, _run_filter
from app.services.media.ffmpeg import probe_video
from app.services.media.motion import MotionCutRhythmFailure, measure_motion_cut_rhythm


def parse_audio_packet_timeline(
    output: str,
    *,
    tolerance_seconds: float = 0.1,
) -> tuple[list[dict[str, float | str]], int]:
    discontinuities: list[dict[str, float | str]] = []
    previous: tuple[float, float] | None = None
    valid_packets = 0
    for line in output.splitlines():
        fields = line.strip().split(",")
        if not fields or not fields[0]:
            continue
        try:
            pts = float(fields[0])
            duration = float(fields[1])
        except (IndexError, ValueError):
            continue
        if not math.isfinite(pts) or not math.isfinite(duration) or duration <= 0:
            continue
        valid_packets += 1
        if previous is not None:
            previous_end = previous[0] + previous[1]
            delta = pts - previous_end
            if delta > tolerance_seconds:
                discontinuities.append(
                    {
                        "kind": "gap",
                        "start_seconds": round(previous_end, 6),
                        "end_seconds": round(pts, 6),
                        "delta_seconds": round(delta, 6),
                    }
                )
            elif delta < -tolerance_seconds:
                discontinuities.append(
                    {
                        "kind": "overlap_or_jump",
                        "start_seconds": round(pts, 6),
                        "end_seconds": round(previous_end, 6),
                        "delta_seconds": round(delta, 6),
                    }
                )
        previous = (pts, duration)
    return discontinuities, valid_packets


def build_cut_continuity_check(
    cut_timestamps: list[float],
    motion_discontinuities: list[dict[str, Any]],
    *,
    matching_window_seconds: float = 1.0,
) -> dict[str, Any]:
    flags: list[dict[str, float]] = []
    for discontinuity in motion_discontinuities:
        frame_index = discontinuity.get("frame_index_b")
        if not isinstance(frame_index, int) or frame_index < 0:
            continue
        estimated_time = float(frame_index + 1)
        candidate = min(
            (timestamp for timestamp in cut_timestamps if timestamp > 0),
            key=lambda timestamp: abs(timestamp - estimated_time),
            default=None,
        )
        if candidate is not None and abs(candidate - estimated_time) <= matching_window_seconds:
            flags.append(
                {
                    "cut_time_seconds": round(candidate, 3),
                    "estimated_change_time_seconds": round(estimated_time, 3),
                }
            )
    return {
        "check_id": "film_cut_continuity",
        "status": "incomplete",
        "message": (
            f"{len(flags)} possible cut-continuity flag(s) from a motion heuristic; "
            "a person must review the cuts."
        ),
        "measured_values": {
            "cut_timestamps": cut_timestamps,
            "possible_flags": flags,
            "heuristic_only": True,
        },
        "error_code": None,
    }


def run_film_edit_checks(video_path: Path) -> list[dict[str, Any]]:
    try:
        metadata = probe_video(video_path)
    except HTTPException as error:
        detail = error.detail if isinstance(error.detail, dict) else {}
        message = str(detail.get("message", "Video metadata could not be read."))
        code = str(detail.get("code", "VIDEO_METADATA_UNAVAILABLE"))
        return [
            _incomplete("film_audio_gaps", code, message),
            _incomplete("film_audio_timestamps", code, message),
            _incomplete("film_cut_continuity", code, message),
        ]

    checks = [
        _audio_gap_check(video_path, metadata),
        _audio_timestamp_check(video_path, metadata),
        _cut_continuity_check(video_path),
    ]
    return checks


def _audio_gap_check(video_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
    if not metadata.get("has_audio", bool(metadata.get("audio_codec"))):
        return _incomplete(
            "film_audio_gaps",
            "AUDIO_STREAM_MISSING",
            "Not verified: no audio stream is available for gap checks.",
        )
    duration = metadata.get("duration_seconds")
    if not isinstance(duration, (int, float)) or not math.isfinite(float(duration)) or duration <= 0:
        return _incomplete(
            "film_audio_gaps",
            "VIDEO_DURATION_UNAVAILABLE",
            "Not verified: a valid duration is required for audio-gap checks.",
        )
    try:
        log = _run_filter(
            video_path,
            "audio",
            "silencedetect=noise=-50dB:d=0.1",
        )
    except MediaCheckFailure as error:
        return _incomplete("film_audio_gaps", error.code, str(error))
    intervals = _parse_intervals(
        log,
        start_key="silence_start",
        end_key="silence_end",
        duration=float(duration),
    )
    return {
        "check_id": "film_audio_gaps",
        "status": "complete",
        "message": (
            f"FFmpeg measured {len(intervals)} audio-silence interval(s); "
            "review whether each gap is intentional."
        ),
        "measured_values": {
            "intervals": intervals,
            "noise_threshold_db": -50,
            "minimum_duration_seconds": 0.1,
        },
        "error_code": None,
    }


def _audio_timestamp_check(video_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
    if not metadata.get("has_audio", bool(metadata.get("audio_codec"))):
        return _incomplete(
            "film_audio_timestamps",
            "AUDIO_STREAM_MISSING",
            "Not verified: no audio stream is available for timestamp checks.",
        )
    settings = get_settings()
    binary = shutil.which(settings.ffprobe_bin)
    if binary is None:
        return _incomplete(
            "film_audio_timestamps",
            "FFPROBE_UNAVAILABLE",
            "Not verified: ffprobe is not installed or configured.",
        )
    command = [
        binary,
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "packet=pts_time,duration_time",
        "-of",
        "csv=p=0",
        str(video_path),
    ]
    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            timeout=settings.media_timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return _incomplete(
            "film_audio_timestamps",
            "MEDIA_CHECK_TIMEOUT",
            "Not verified: ffprobe exceeded the configured time limit.",
        )
    except subprocess.CalledProcessError:
        return _incomplete(
            "film_audio_timestamps",
            "AUDIO_PACKET_PROBE_FAILED",
            "Not verified: ffprobe could not inspect audio packet timestamps.",
        )
    except OSError:
        return _incomplete(
            "film_audio_timestamps",
            "FFPROBE_EXECUTION_FAILED",
            "Not verified: ffprobe could not be started.",
        )

    discontinuities, valid_packets = parse_audio_packet_timeline(result.stdout)
    if valid_packets == 0:
        return _incomplete(
            "film_audio_timestamps",
            "AUDIO_PACKET_TIMESTAMPS_UNAVAILABLE",
            "Not verified: no valid audio packet timestamps were returned.",
        )
    return {
        "check_id": "film_audio_timestamps",
        "status": "complete",
        "message": (
            f"Inspected {valid_packets} audio packets; "
            f"{len(discontinuities)} timestamp discontinuity/discontinuities detected."
        ),
        "measured_values": {
            "packet_count": valid_packets,
            "discontinuities": discontinuities,
            "tolerance_seconds": 0.1,
        },
        "error_code": None,
    }


def _cut_continuity_check(video_path: Path) -> dict[str, Any]:
    try:
        rhythm = measure_motion_cut_rhythm(video_path)
    except MotionCutRhythmFailure as error:
        return _incomplete("film_cut_continuity", error.code, str(error))
    discontinuities = [
        {
            "frame_index_a": item.frame_index_a,
            "frame_index_b": item.frame_index_b,
            "diff": item.diff,
            "baseline": item.baseline,
            "ratio": item.ratio,
        }
        for item in rhythm.motion_discontinuities
    ]
    return build_cut_continuity_check(rhythm.cut_timestamps, discontinuities)


def _incomplete(check_id: str, error_code: str, message: str) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": "incomplete",
        "message": message,
        "measured_values": {},
        "error_code": error_code,
    }
