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
    return _probe_video(path, include_delivery_metadata=False)


def probe_delivery_video(path: Path) -> dict:
    return _probe_video(path, include_delivery_metadata=True)


def _probe_video(path: Path, include_delivery_metadata: bool) -> dict:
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
                "format=duration,format_name:"
                "stream=index,codec_type,codec_name,width,height,display_aspect_ratio,"
                "avg_frame_rate,r_frame_rate,color_space,color_transfer,color_primaries,"
                "channels,channel_layout,start_time,duration,closed_captions:stream_tags=language:"
                "stream_side_data=side_data_type",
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
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    audio_stream = audio_streams[0] if audio_streams else None
    result = {
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "aspect_ratio": _parse_aspect_ratio(video_stream.get("display_aspect_ratio"), width / height),
        "frame_rate": frame_rate,
        "video_codec": str(video_stream.get("codec_name") or "unknown"),
        "audio_codec": audio_stream.get("codec_name") if audio_stream is not None else None,
        "has_audio": audio_stream is not None,
    }
    if not include_delivery_metadata:
        return result

    subtitle_streams = [stream for stream in streams if stream.get("codec_type") == "subtitle"]
    format_data = metadata.get("format", {})
    side_data = video_stream.get("side_data_list", [])
    if not isinstance(side_data, list):
        side_data = []
    subtitle_start_times = [
        float(stream["start_time"])
        for stream in subtitle_streams
        if _is_number(stream.get("start_time"))
    ]
    audio_start_time = (
        float(audio_stream["start_time"])
        if audio_stream is not None and _is_number(audio_stream.get("start_time"))
        else None
    )
    closed_captions = video_stream.get("closed_captions")
    if closed_captions == 0 or closed_captions == "0" or closed_captions is False:
        caption_format = "absent"
    elif closed_captions == 1 or closed_captions == "1" or closed_captions is True:
        caption_format = "present"
    else:
        caption_format = None
    video_start_time = (
        float(video_stream["start_time"])
        if _is_number(video_stream.get("start_time"))
        else None
    )
    subtitle_start_offsets_ms = (
        [
            round((value - video_start_time) * 1000, 3)
            for value in subtitle_start_times
        ]
        if video_start_time is not None
        else []
    )
    result.update(
        {
            "format_name": format_data.get("format_name") if isinstance(format_data, dict) else None,
            "frame_rate_ratio": (
                video_stream.get("avg_frame_rate")
                if _parse_frame_rate(video_stream.get("avg_frame_rate")) is not None
                else video_stream.get("r_frame_rate")
            ),
            "aspect_ratio_ratio": (
                video_stream.get("display_aspect_ratio")
                if isinstance(video_stream.get("display_aspect_ratio"), str)
                and video_stream.get("display_aspect_ratio") != "N/A"
                else f"{width}:{height}"
            ),
            "color_space": video_stream.get("color_space"),
            "color_primaries": video_stream.get("color_primaries"),
            "color_transfer": video_stream.get("color_transfer"),
            "hdr_metadata": (
                ", ".join(
                    item["side_data_type"]
                    for item in side_data
                    if isinstance(item, dict) and isinstance(item.get("side_data_type"), str)
                )
                or "none"
            ),
            "audio_channels": (
                int(audio_stream["channels"])
                if audio_stream is not None and _is_number(audio_stream.get("channels"))
                else None
            ),
            "subtitle_codecs": [
                str(stream["codec_name"])
                for stream in subtitle_streams
                if isinstance(stream.get("codec_name"), str)
            ],
            "subtitle_streams": [
                {
                    "index": stream.get("index"),
                    "codec_name": stream.get("codec_name"),
                    "start_time": (
                        float(stream["start_time"])
                        if _is_number(stream.get("start_time"))
                        else None
                    ),
                    "duration": (
                        float(stream["duration"])
                        if _is_number(stream.get("duration"))
                        else None
                    ),
                }
                for stream in subtitle_streams
            ],
            "subtitle_start_offsets_ms": subtitle_start_offsets_ms,
            "subtitle_audio_start_offsets_ms": (
                [round((value - audio_start_time) * 1000, 3) for value in subtitle_start_times]
                if audio_start_time is not None
                else None
            ),
            "audio_start_offset_seconds": (
                audio_start_time - video_start_time
                if audio_start_time is not None and video_start_time is not None
                else None
            ),
            "caption_format": caption_format,
            "caption_start_offsets_ms": [],
        }
    )
    return result


def _is_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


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
