import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Sequence

from fastapi import HTTPException, status

from app.core.config import get_settings


@dataclass(frozen=True)
class TimestampedFrame:
    timestamp_seconds: float
    path: Path


def probe_video(path: Path) -> dict:
    settings = get_settings()
    binary = shutil.which(settings.ffprobe_bin)
    if binary is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "FFPROBE_UNAVAILABLE", "message": "Video metadata validation is not configured."},
        )
    try:
        result = subprocess.run(
            [
                binary,
                "-v", "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,display_aspect_ratio,avg_frame_rate,r_frame_rate",
                "-of", "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=settings.media_timeout_seconds,
        )
        metadata = json.loads(result.stdout)
    except subprocess.TimeoutExpired as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "MEDIA_VALIDATION_TIMEOUT", "message": "Video validation exceeded the time limit."},
        ) from error
    except (subprocess.CalledProcessError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_VIDEO", "message": "The uploaded file could not be probed as a video."},
        ) from error

    streams = metadata.get("streams", [])
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if video_stream is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "VIDEO_STREAM_MISSING", "message": "The uploaded file has no video stream."},
        )
    try:
        duration = float(metadata["format"]["duration"])
        width, height = int(video_stream["width"]), int(video_stream["height"])
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "VIDEO_METADATA_INCOMPLETE", "message": "The video metadata is incomplete."},
        ) from error
    if duration <= 0 or width <= 0 or height <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "VIDEO_METADATA_INCOMPLETE", "message": "The video metadata is incomplete."},
        )
    frame_rate = _parse_frame_rate(video_stream.get("avg_frame_rate"))
    if frame_rate is None:
        frame_rate = _parse_frame_rate(video_stream.get("r_frame_rate"))
    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    return {
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "aspect_ratio": _parse_aspect_ratio(video_stream.get("display_aspect_ratio"), width / height),
        "frame_rate": frame_rate,
        "video_codec": str(video_stream.get("codec_name") or "unknown"),
        "audio_codec": audio_stream.get("codec_name") if audio_stream is not None else None,
        "has_audio": audio_stream is not None,
    }


def _parse_frame_rate(value: object) -> float | None:
    if not isinstance(value, str) or "/" not in value:
        return None
    numerator, denominator = value.split("/", maxsplit=1)
    try:
        numerator_value = float(numerator)
        denominator_value = float(denominator)
    except ValueError:
        return None
    if denominator_value == 0:
        return None
    result = numerator_value / denominator_value
    return result if math.isfinite(result) else None


def _parse_aspect_ratio(value: object, fallback: float) -> float:
    if not isinstance(value, str) or ":" not in value:
        return fallback
    numerator, denominator = value.split(":", maxsplit=1)
    try:
        numerator_value = float(numerator)
        denominator_value = float(denominator)
    except ValueError:
        return fallback
    if denominator_value == 0:
        return fallback
    result = numerator_value / denominator_value
    return result if math.isfinite(result) else fallback


def extract_keyframes(video_path: Path, output_directory: Path, interval_seconds: int = 5) -> list[Path]:
    return _run_extraction(
        [
            get_settings().ffmpeg_bin,
            "-nostdin", "-v", "error", "-i", str(video_path),
            "-vf", f"fps=1/{interval_seconds}",
            str(output_directory / "frame-%06d.jpg"),
        ],
        output_directory,
    )


def extract_timestamped_frames(
    video_path: Path,
    output_directory: Path,
    duration_seconds: float,
    max_frames: int = 8,
    timestamps_seconds: Sequence[float] | None = None,
) -> list[TimestampedFrame]:
    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        raise RuntimeError("FFmpeg is not installed or configured.")
    if not math.isfinite(duration_seconds) or duration_seconds <= 0 or max_frames < 1:
        raise ValueError("A positive video duration and frame limit are required.")

    output_directory.mkdir(parents=True, exist_ok=True)
    if timestamps_seconds is not None:
        if not timestamps_seconds or len(timestamps_seconds) > max_frames:
            raise ValueError("A valid list of scene timestamps is required.")
        requested_times = list(timestamps_seconds)
    else:
        frame_count = min(max_frames, max(3, math.ceil(duration_seconds / 5)))
        requested_times = [
            duration_seconds * (index + 0.5) / frame_count
            for index in range(frame_count)
        ]
    frames: list[TimestampedFrame] = []
    for index, requested_time in enumerate(requested_times):
        frames.append(
            _extract_frame_at_time(
                binary,
                video_path,
                output_directory / f"review-frame-{index + 1:02d}.jpg",
                requested_time,
                settings.media_timeout_seconds,
            )
        )
    return frames


def _extract_frame_at_time(
    binary: str,
    video_path: Path,
    output_path: Path,
    requested_time: float,
    timeout_seconds: int,
) -> TimestampedFrame:
    if not math.isfinite(requested_time) or requested_time < 0:
        raise ValueError("Frame timestamps must be non-negative finite values.")
    try:
        result = subprocess.run(
            [
                binary,
                "-nostdin",
                "-v", "info",
                "-copyts",
                "-ss", f"{requested_time:.6f}",
                "-i", str(video_path),
                "-map", "0:v:0",
                "-frames:v", "1",
                "-vf", "scale=960:-2:force_original_aspect_ratio=decrease,showinfo",
                "-q:v", "3",
                "-f", "image2",
                str(output_path),
            ],
            check=True,
            capture_output=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Timestamped frame extraction exceeded the configured time limit.") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Timestamped frame extraction failed.") from error

    log = result.stderr.decode("utf-8", errors="replace")
    timestamp_match = re.search(r"pts_time:([0-9]+(?:\.[0-9]+)?)", log)
    if timestamp_match is None or not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg did not return a timestamped video frame.")
    timestamp = float(timestamp_match.group(1))
    if not math.isfinite(timestamp) or timestamp < 0:
        raise RuntimeError("FFmpeg returned an invalid frame timestamp.")
    return TimestampedFrame(timestamp_seconds=timestamp, path=output_path)


def extract_audio(video_path: Path, output_path: Path) -> Path:
    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        raise RuntimeError("FFmpeg is not installed or configured.")
    try:
        subprocess.run(
            [binary, "-nostdin", "-v", "error", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(output_path)],
            check=True,
            capture_output=True,
            timeout=settings.media_timeout_seconds,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Audio extraction exceeded the configured time limit.") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Audio extraction failed.") from error
    return output_path


def _run_extraction(command: list[str], output_directory: Path) -> list[Path]:
    settings = get_settings()
    binary = shutil.which(command[0])
    if binary is None:
        raise RuntimeError("FFmpeg is not installed or configured.")
    command[0] = binary
    output_directory.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            timeout=settings.media_timeout_seconds,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Keyframe extraction exceeded the configured time limit.") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Keyframe extraction failed.") from error
    return sorted(output_directory.glob("frame-*.jpg"))
