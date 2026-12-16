from __future__ import annotations

import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.core.config import get_settings
from app.services.media.ffmpeg import probe_delivery_video


_FRAME_LINE = re.compile(
    r"^frame:\d+\s+pts:\S+\s+pts_time:([-+]?\d+(?:\.\d+)?)\s*$"
)
_FRAME_BADNESS = re.compile(r"^lavfi\.photosensitivity\.frame-badness=([-+]?\d+(?:\.\d+)?)$")


def parse_photosensitivity_metadata(output: str) -> list[dict[str, float]]:
    measurements: list[dict[str, float]] = []
    timestamp: float | None = None
    for line in output.splitlines():
        frame_match = _FRAME_LINE.match(line.strip())
        if frame_match:
            timestamp = float(frame_match.group(1))
            continue
        badness_match = _FRAME_BADNESS.match(line.strip())
        if badness_match and timestamp is not None:
            badness = float(badness_match.group(1))
            if math.isfinite(timestamp) and math.isfinite(badness) and badness > 0:
                measurements.append(
                    {
                        "timestamp_seconds": round(timestamp, 3),
                        "frame_badness": round(badness, 6),
                    }
                )
            timestamp = None
    return measurements


def run_film_master_checks(video_path: Path) -> list[dict[str, Any]]:
    try:
        metadata = probe_delivery_video(video_path)
    except HTTPException as error:
        detail = error.detail if isinstance(error.detail, dict) else {}
        code = str(detail.get("code", "VIDEO_METADATA_UNAVAILABLE"))
        message = str(detail.get("message", "The final master metadata could not be read."))
        return [
            _incomplete(check_id, code, message)
            for check_id in (
                "film_credits_presence",
                "film_subtitle_format",
                "film_caption_format",
                "film_subtitle_audio_sync",
                "film_caption_audio_sync",
                "film_flash_detection",
            )
        ]
    return [
        _credits_check(),
        _subtitle_format_check(metadata),
        _caption_format_check(metadata),
        _subtitle_sync_check(metadata),
        _caption_sync_check(metadata),
        _flash_detection_check(video_path),
    ]


def _credits_check() -> dict[str, Any]:
    return _incomplete(
        "film_credits_presence",
        "CREDITS_REVIEW_REQUIRED",
        "Not verified: credits presence requires a person to inspect the final master.",
    )


def _subtitle_format_check(metadata: dict[str, Any]) -> dict[str, Any]:
    codecs = metadata.get("subtitle_codecs")
    if not isinstance(codecs, list):
        return _incomplete(
            "film_subtitle_format",
            "SUBTITLE_FORMAT_UNAVAILABLE",
            "Not verified: subtitle stream metadata is unavailable.",
        )
    return {
        "check_id": "film_subtitle_format",
        "status": "complete",
        "message": (
            "Measured subtitle stream codec(s); no buyer format requirement was supplied."
            if codecs
            else "No embedded subtitle stream was detected; external subtitle files were not checked."
        ),
        "measured_values": {"subtitle_codecs": codecs, "buyer_requirement": None},
        "error_code": None,
    }


def _caption_format_check(metadata: dict[str, Any]) -> dict[str, Any]:
    caption_format = metadata.get("caption_format")
    if caption_format not in {"present", "absent"}:
        return _incomplete(
            "film_caption_format",
            "CAPTION_FORMAT_UNAVAILABLE",
            "Not verified: closed-caption presence could not be determined.",
        )
    return {
        "check_id": "film_caption_format",
        "status": "complete",
        "message": f"Measured closed captions are {caption_format}; no buyer format requirement was supplied.",
        "measured_values": {"caption_format": caption_format, "buyer_requirement": None},
        "error_code": None,
    }


def _subtitle_sync_check(metadata: dict[str, Any]) -> dict[str, Any]:
    audio_offsets = metadata.get("subtitle_audio_start_offsets_ms")
    if not metadata.get("has_audio") or not isinstance(audio_offsets, list):
        return _incomplete(
            "film_subtitle_audio_sync",
            "SUBTITLE_AUDIO_TIMELINE_UNAVAILABLE",
            "Not verified: subtitle start times could not be compared with the audio stream.",
        )
    return _incomplete(
        "film_subtitle_audio_sync",
        "SUBTITLE_CONTENT_SYNC_REQUIRES_REVIEW",
        "Measured subtitle-to-audio stream start offsets are informational; dialogue synchronization is not verified.",
        {"subtitle_audio_start_offsets_ms": audio_offsets, "content_sync_verified": False},
    )


def _caption_sync_check(metadata: dict[str, Any]) -> dict[str, Any]:
    if not metadata.get("has_audio"):
        return _incomplete(
            "film_caption_audio_sync",
            "CAPTION_AUDIO_TIMELINE_UNAVAILABLE",
            "Not verified: no audio stream is available for caption synchronization checks.",
        )
    return _incomplete(
        "film_caption_audio_sync",
        "CAPTION_CONTENT_SYNC_REQUIRES_REVIEW",
        "Not verified: caption-to-dialogue synchronization requires timestamped caption content and human review.",
        {
            "caption_start_offsets_ms": metadata.get("caption_start_offsets_ms"),
            "content_sync_verified": False,
        },
    )


def _flash_detection_check(video_path: Path) -> dict[str, Any]:
    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        return _incomplete(
            "film_flash_detection",
            "FFMPEG_UNAVAILABLE",
            "Not verified: FFmpeg photosensitivity filter is unavailable; this is not certification.",
        )
    command = [
        binary,
        "-hide_banner",
        "-nostdin",
        "-v",
        "info",
        "-i",
        str(video_path),
        "-vf",
        "photosensitivity=threshold=1:frames=30:skip=1:bypass=1,metadata=print:file=-",
        "-an",
        "-f",
        "null",
        "-",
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
            "film_flash_detection",
            "MEDIA_CHECK_TIMEOUT",
            "Not verified: flash screening exceeded the configured time limit; this is not certification.",
        )
    except subprocess.CalledProcessError:
        return _incomplete(
            "film_flash_detection",
            "FLASH_FILTER_FAILED",
            "Not verified: FFmpeg could not complete flash screening; this is not certification.",
        )
    except OSError:
        return _incomplete(
            "film_flash_detection",
            "FFMPEG_EXECUTION_FAILED",
            "Not verified: FFmpeg could not run flash screening; this is not certification.",
        )

    flags = parse_photosensitivity_metadata(result.stderr)
    return {
        "check_id": "film_flash_detection",
        "status": "incomplete",
        "message": (
            f"Informational photosensitivity filter flagged {len(flags)} frame(s); "
            "this is not photosensitivity certification and requires human review."
        ),
        "measured_values": {
            "possible_flags": flags,
            "filter": "FFmpeg photosensitivity",
            "certification": False,
        },
        "error_code": None,
    }


def _incomplete(
    check_id: str,
    error_code: str,
    message: str,
    measured_values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": "incomplete",
        "message": message,
        "measured_values": measured_values or {},
        "error_code": error_code,
    }
