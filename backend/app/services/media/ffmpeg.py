import json
from pathlib import Path
import shutil
import subprocess

from fastapi import HTTPException, status

from app.core.config import get_settings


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
                "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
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
    return {
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "video_codec": str(video_stream.get("codec_name", "unknown")),
        "audio_codec": next(
            (stream.get("codec_name") for stream in streams if stream.get("codec_type") == "audio"),
            None,
        ),
    }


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
