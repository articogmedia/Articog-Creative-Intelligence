from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
import logging
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Sequence

from fastapi import HTTPException

from app.core.config import get_settings
from app.services.media.ffmpeg import (
    extract_audio,
    extract_timestamped_frames,
    probe_delivery_video,
)
from app.services.media.ocr import OCRService, PaddleOCRService
from app.services.media.transcription import (
    SpeechTranscript,
    TranscriptSegment,
    WhisperTranscriber,
)


logger = logging.getLogger("articog.film_master_checks")
_FRAME_LINE = re.compile(
    r"^frame:\d+\s+pts:\S+\s+pts_time:([-+]?\d+(?:\.\d+)?)\s*$"
)
_FRAME_BADNESS = re.compile(r"^lavfi\.photosensitivity\.frame-badness=([-+]?\d+(?:\.\d+)?)$")
_SUBTITLE_TIMESTAMP = re.compile(
    r"^(?P<start>\d{2,}:\d{2}:\d{2}[,.]\d{3})\s+-->\s+"
    r"(?P<end>\d{2,}:\d{2}:\d{2}[,.]\d{3})(?:\s+.*)?$"
)
_MAX_SUBTITLE_FILE_BYTES = 10 * 1024 * 1024
_MAX_SUBTITLE_CUES = 20_000
_MAX_SUBTITLE_STREAMS = 8
_CREDITS_SAMPLE_FRAME_COUNT = 6
_CREDITS_SAMPLE_WINDOW_SECONDS = 120


@dataclass(frozen=True)
class SubtitleCue:
    start_seconds: float
    end_seconds: float
    text: str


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


def run_film_master_checks(
    video_path: Path,
    project_language: str | None = None,
) -> list[dict[str, Any]]:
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
    duration = metadata.get("duration_seconds")
    duration_seconds = (
        float(duration)
        if isinstance(duration, (int, float))
        and not isinstance(duration, bool)
        and math.isfinite(duration)
        else None
    )
    return [
        _credits_check(video_path, duration_seconds, project_language),
        _subtitle_format_check(metadata),
        _caption_format_check(metadata),
        _subtitle_sync_check(video_path, metadata, project_language),
        _caption_sync_check(metadata),
        _flash_detection_check(video_path),
    ]


def _credits_check(
    video_path: Path,
    duration_seconds: float | None,
    project_language: str | None,
) -> dict[str, Any]:
    try:
        return asyncio.run(
            _scan_ending_credits(
                video_path,
                duration_seconds,
                project_language,
            )
        )
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        logger.exception("Film credits OCR could not complete.")
        return _incomplete(
            "film_credits_presence",
            "CREDITS_OCR_UNAVAILABLE",
            f"Not verified: end-credit text screening could not complete ({type(error).__name__}).",
            {"presence_verified": False, "human_review_required": True},
        )


async def _scan_ending_credits(
    video_path: Path,
    duration_seconds: float | None,
    project_language: str | None,
    *,
    ocr_service: OCRService | None = None,
) -> dict[str, Any]:
    if (
        duration_seconds is None
        or not math.isfinite(duration_seconds)
        or duration_seconds <= 0
    ):
        return _incomplete(
            "film_credits_presence",
            "CREDITS_VIDEO_DURATION_UNAVAILABLE",
            "Not verified: a valid final-master duration is required to sample end credits.",
            {"presence_verified": False, "human_review_required": True},
        )

    sample_times = _ending_credit_sample_times(duration_seconds)
    with tempfile.TemporaryDirectory(prefix="articog-film-credits-") as directory:
        frames = await asyncio.to_thread(
            extract_timestamped_frames,
            video_path,
            Path(directory),
            duration_seconds,
            len(sample_times),
            sample_times,
        )
        if len(frames) != len(sample_times):
            raise RuntimeError("FFmpeg returned an incomplete set of end-credit samples.")
        service = ocr_service or PaddleOCRService()
        text_by_frame: list[dict[str, Any]] = []
        for frame in frames:
            detections = await service.extract_text(frame.path, project_language)
            if len(detections) > 100:
                raise RuntimeError("PaddleOCR returned too many blocks for an end-credit frame.")
            for detection in detections:
                if not detection.text.strip() or not math.isfinite(detection.confidence):
                    raise ValueError("PaddleOCR returned invalid end-credit text.")
                if not 0 <= detection.confidence <= 1:
                    raise ValueError("PaddleOCR returned an invalid end-credit confidence.")
            if detections:
                text_by_frame.append(
                    {
                        "timestamp_seconds": round(frame.timestamp_seconds, 3),
                        "text": [detection.text.strip()[:160] for detection in detections[:8]],
                    }
                )
    text_frame_count = len(text_by_frame)
    return _incomplete(
        "film_credits_presence",
        "CREDITS_REVIEW_REQUIRED",
        (
            f"Not verified: OCR detected text in {text_frame_count} of {len(frames)} "
            "sampled end-frame(s); a person must confirm credit presence and completeness."
            if text_frame_count
            else (
                f"Not verified: OCR detected no text in {len(frames)} sampled end-frame(s); "
                "this does not establish that credits are absent."
            )
        ),
        {
            "sample_timestamps_seconds": [
                round(frame.timestamp_seconds, 3) for frame in frames
            ],
            "text_detected_frame_count": text_frame_count,
            "text_samples": text_by_frame,
            "presence_verified": False,
            "human_review_required": True,
            "verification_status": "not_verified",
        },
    )


def _ending_credit_sample_times(duration_seconds: float) -> list[float]:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("A positive finite duration is required for end-credit sampling.")
    end = max(0.0, duration_seconds - min(0.1, duration_seconds / 2))
    start = max(0.0, end - _CREDITS_SAMPLE_WINDOW_SECONDS)
    if end <= start:
        return [round(duration_seconds / 2, 3)]
    return [
        round(start + (end - start) * index / (_CREDITS_SAMPLE_FRAME_COUNT - 1), 3)
        for index in range(_CREDITS_SAMPLE_FRAME_COUNT)
    ]


def _subtitle_format_check(metadata: dict[str, Any]) -> dict[str, Any]:
    codecs = metadata.get("subtitle_codecs")
    if not isinstance(codecs, list):
        return _incomplete(
            "film_subtitle_format",
            "SUBTITLE_FORMAT_UNAVAILABLE",
            "Not verified: subtitle stream metadata is unavailable.",
        )
    return _incomplete(
        "film_subtitle_format",
        "SUBTITLE_FORMAT_REQUIRES_BUYER_PROFILE",
        (
            "Not verified: subtitle codec(s) were measured, but no buyer format requirement "
            "was supplied."
            if codecs
            else (
                "Not verified: no embedded subtitle stream was detected; "
                "external subtitle files were not checked."
            )
        ),
        {
            "subtitle_codecs": codecs,
            "buyer_requirement": None,
            "verification_status": "not_verified",
        },
    )


def _caption_format_check(metadata: dict[str, Any]) -> dict[str, Any]:
    caption_format = metadata.get("caption_format")
    if caption_format not in {"present", "absent"}:
        return _incomplete(
            "film_caption_format",
            "CAPTION_FORMAT_UNAVAILABLE",
            "Not verified: closed-caption presence could not be determined.",
        )
    return _incomplete(
        "film_caption_format",
        "CAPTION_FORMAT_REQUIRES_BUYER_PROFILE",
        f"Not verified: closed-caption presence was measured as {caption_format}, but "
        "caption contents and buyer requirements were not checked.",
        {
            "caption_format": caption_format,
            "buyer_requirement": None,
            "verification_status": "not_verified",
        },
    )


def _subtitle_sync_check(
    video_path: Path,
    metadata: dict[str, Any],
    project_language: str | None,
) -> dict[str, Any]:
    try:
        return asyncio.run(
            _compare_subtitles_with_audio(
                video_path,
                metadata,
                project_language,
            )
        )
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        logger.exception("Film subtitle/audio comparison could not complete.")
        return _incomplete(
            "film_subtitle_audio_sync",
            "SUBTITLE_AUDIO_SYNC_UNAVAILABLE",
            f"Not verified: subtitle/audio comparison could not complete ({type(error).__name__}).",
            {"alignment_verified": False, "human_review_required": True},
        )


async def _compare_subtitles_with_audio(
    video_path: Path,
    metadata: dict[str, Any],
    project_language: str | None,
) -> dict[str, Any]:
    if not metadata.get("has_audio"):
        return _incomplete(
            "film_subtitle_audio_sync",
            "SUBTITLE_AUDIO_TIMELINE_UNAVAILABLE",
            "Not verified: the final master has no audio stream to compare with subtitles.",
            {"alignment_verified": False, "human_review_required": True},
        )
    streams = metadata.get("subtitle_streams")
    if not isinstance(streams, list) or not streams:
        return _incomplete(
            "film_subtitle_audio_sync",
            "SUBTITLE_TRACKS_UNAVAILABLE",
            "Not verified: no embedded text subtitle tracks were identified; external subtitle files were not checked.",
            {"alignment_verified": False, "human_review_required": True},
        )

    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        raise RuntimeError("FFmpeg subtitle decoding is unavailable.")
    parsed_streams: list[tuple[int, str, list[SubtitleCue]]] = []
    stream_errors: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="articog-film-subtitles-") as directory:
        output_directory = Path(directory)
        for stream in streams[:_MAX_SUBTITLE_STREAMS]:
            if not isinstance(stream, dict):
                stream_errors.append({"reason": "invalid_stream_metadata"})
                continue
            stream_index = stream.get("index")
            codec = stream.get("codec_name")
            if (
                not isinstance(stream_index, int)
                or isinstance(stream_index, bool)
                or stream_index < 0
                or not isinstance(codec, str)
            ):
                stream_errors.append({"reason": "invalid_stream_metadata"})
                continue
            try:
                cues = await asyncio.to_thread(
                    _extract_subtitle_cues,
                    video_path,
                    stream_index,
                    output_directory / f"stream-{stream_index}.srt",
                    binary,
                    settings.media_timeout_seconds,
                )
            except (
                OSError,
                RuntimeError,
                subprocess.SubprocessError,
                ValueError,
            ) as error:
                stream_errors.append(
                    {"stream_index": stream_index, "reason": type(error).__name__}
                )
                continue
            parsed_streams.append((stream_index, codec, cues))
        cue_count = sum(len(cues) for _, _, cues in parsed_streams)
        if cue_count == 0:
            return _incomplete(
                "film_subtitle_audio_sync",
                "SUBTITLE_CUES_UNAVAILABLE",
                "Not verified: embedded subtitle tracks did not yield readable timed text cues.",
                {
                    "stream_errors": stream_errors,
                    "alignment_verified": False,
                    "human_review_required": True,
                },
            )
        audio_path = output_directory / "audio.wav"
        await asyncio.to_thread(extract_audio, video_path, audio_path)
        transcript = await WhisperTranscriber().transcribe(
            audio_path,
            _whisper_language_hint(project_language),
        )

    duration_seconds = metadata.get("duration_seconds")
    if not isinstance(duration_seconds, (int, float)) or isinstance(duration_seconds, bool):
        raise ValueError("Final-master duration is unavailable for transcript validation.")
    _validate_speech_transcript(transcript, float(duration_seconds))
    raw_audio_offset = metadata.get("audio_start_offset_seconds")
    audio_offset_known = (
        isinstance(raw_audio_offset, (int, float))
        and not isinstance(raw_audio_offset, bool)
        and math.isfinite(raw_audio_offset)
    )
    audio_offset = (
        float(raw_audio_offset)
        if audio_offset_known
        else 0.0
    )
    stream_results = [
        {
            "stream_index": stream_index,
            "codec_name": codec,
            **_subtitle_alignment_metrics(cues, transcript.segments, audio_offset),
        }
        for stream_index, codec, cues in parsed_streams
    ]
    mismatch_count = sum(item["candidate_mismatch_count"] for item in stream_results)
    return _incomplete(
        "film_subtitle_audio_sync",
        "SUBTITLE_SYNC_REQUIRES_HUMAN_REVIEW",
        (
            "Not verified: local timestamped speech/subtitle comparison produced "
            f"{mismatch_count} candidate mismatch(es); transcript and synchronization "
            "accuracy require human review."
        ),
        {
            "subtitle_streams": stream_results,
            "stream_errors": stream_errors,
            "unprocessed_stream_count": max(0, len(streams) - _MAX_SUBTITLE_STREAMS),
            "audio_start_offset_seconds": audio_offset,
            "audio_start_offset_known": audio_offset_known,
            "alignment_verified": False,
            "human_review_required": True,
            "verification_status": "not_verified",
        },
    )


def _extract_subtitle_cues(
    video_path: Path,
    stream_index: int,
    output_path: Path,
    binary: str,
    timeout_seconds: int,
) -> list[SubtitleCue]:
    subprocess.run(
        [
            binary,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(video_path),
            "-map",
            f"0:{stream_index}",
            "-c:s",
            "srt",
            "-f",
            "srt",
            "-fs",
            str(_MAX_SUBTITLE_FILE_BYTES),
            str(output_path),
        ],
        check=True,
        capture_output=True,
        timeout=timeout_seconds,
    )
    if not output_path.is_file() or output_path.stat().st_size > _MAX_SUBTITLE_FILE_BYTES:
        raise ValueError("Subtitle text output is missing or exceeded the size limit.")
    return parse_srt_cues(output_path.read_text(encoding="utf-8-sig", errors="replace"))


def parse_srt_cues(contents: str) -> list[SubtitleCue]:
    cues: list[SubtitleCue] = []
    for block in re.split(r"\r?\n\s*\r?\n", contents.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        timestamp_index = 0 if _SUBTITLE_TIMESTAMP.match(lines[0]) else 1
        if timestamp_index >= len(lines):
            raise ValueError("Subtitle cue has no timestamp line.")
        match = _SUBTITLE_TIMESTAMP.match(lines[timestamp_index])
        if match is None:
            raise ValueError("Subtitle cue timestamp is malformed.")
        start = _parse_subtitle_timestamp(match.group("start"))
        end = _parse_subtitle_timestamp(match.group("end"))
        if end < start:
            raise ValueError("Subtitle cue ends before it starts.")
        text = " ".join(lines[timestamp_index + 1 :]).strip()
        if text:
            cues.append(SubtitleCue(start, end, text))
        if len(cues) > _MAX_SUBTITLE_CUES:
            raise ValueError("Subtitle file contains too many cues.")
    return cues


def _parse_subtitle_timestamp(value: str) -> float:
    hours, minutes, remainder = re.split(r"[:,]", value, maxsplit=2)
    seconds, milliseconds = re.split(r"[,.]", remainder, maxsplit=1)
    hour_value = int(hours)
    minute_value = int(minutes)
    second_value = int(seconds)
    if minute_value >= 60 or second_value >= 60:
        raise ValueError("Subtitle timestamp contains an invalid minute or second.")
    timestamp = (
        hour_value * 3600
        + minute_value * 60
        + second_value
        + int(milliseconds) / 1000
    )
    if not math.isfinite(timestamp):
        raise ValueError("Subtitle timestamp is not finite.")
    return timestamp


def _subtitle_alignment_metrics(
    cues: Sequence[SubtitleCue],
    transcript_segments: Sequence[TranscriptSegment],
    audio_offset_seconds: float,
) -> dict[str, Any]:
    similarities: list[float] = []
    candidate_mismatches: list[dict[str, float]] = []
    for cue in cues:
        subtitle_words = _normalized_words(cue.text)
        overlapping_segments = [
            segment
            for segment in transcript_segments
            if segment.end_seconds + audio_offset_seconds >= cue.start_seconds - 0.75
            and segment.start_seconds + audio_offset_seconds <= cue.end_seconds + 0.75
        ]
        transcript_words = _normalized_words(
            " ".join(segment.text for segment in overlapping_segments)
        )
        similarity = _word_similarity(subtitle_words, transcript_words)
        similarities.append(similarity)
        if similarity < 0.25:
            candidate_mismatches.append(
                {
                    "start_seconds": cue.start_seconds,
                    "end_seconds": cue.end_seconds,
                    "text_similarity": round(similarity, 3),
                }
            )
    return {
        "cue_count": len(cues),
        "candidate_mismatch_count": len(candidate_mismatches),
        "mean_text_similarity": (
            round(sum(similarities) / len(similarities), 3)
            if similarities
            else None
        ),
        "candidate_mismatch_ranges": candidate_mismatches[:50],
    }


def _normalized_words(text: str) -> list[str]:
    without_tags = re.sub(r"<[^>]*>", " ", text)
    return [
        token.casefold()
        for token in re.findall(r"[^\W_]+", without_tags, flags=re.UNICODE)
    ]


def _word_similarity(first: Sequence[str], second: Sequence[str]) -> float:
    if not first or not second:
        return 0.0
    common = sum((Counter(first) & Counter(second)).values())
    return (2 * common) / (len(first) + len(second))


def _validate_speech_transcript(
    transcript: SpeechTranscript,
    duration_seconds: float,
) -> None:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("Final-master duration is invalid for transcript validation.")
    previous_start = -1.0
    for segment in transcript.segments:
        if (
            not math.isfinite(segment.start_seconds)
            or not math.isfinite(segment.end_seconds)
            or segment.start_seconds < 0
            or segment.start_seconds < previous_start
            or segment.end_seconds < segment.start_seconds
            or segment.end_seconds > duration_seconds + 1
            or not segment.text.strip()
        ):
            raise ValueError("Whisper returned an invalid timestamped speech segment.")
        previous_start = segment.start_seconds


def _whisper_language_hint(project_language: str | None) -> str | None:
    language_codes = {
        "english": "en",
        "hindi": "hi",
        "telugu": "te",
    }
    return language_codes.get((project_language or "").strip().casefold())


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
        "Not verified: closed-caption cue text is unavailable for dialogue comparison; human review is required.",
        {
            "caption_start_offsets_ms": metadata.get("caption_start_offsets_ms"),
            "alignment_verified": False,
            "human_review_required": True,
            "verification_status": "not_verified",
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
            f"Not verified: informational photosensitivity filter flagged {len(flags)} frame(s); "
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
