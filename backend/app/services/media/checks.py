from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import shutil
import subprocess
from pathlib import Path
import math
from typing import Callable

from fastapi import HTTPException

from app.core.config import get_settings
from app.schemas.reviews import FindingSeverity, VideoType
from app.services.media.checks_config import PILOT_THRESHOLDS, TechnicalThresholds
from app.services.media.ffmpeg import probe_video
from app.services.media.motion import MotionCutRhythmFailure, measure_motion_cut_rhythm


@dataclass(frozen=True)
class TechnicalFindingDraft:
    code: str
    severity: FindingSeverity
    title: str
    description: str
    suggested_fix: str
    evidence_type: str
    start_seconds: float
    end_seconds: float
    measured_evidence: str


@dataclass(frozen=True)
class TechnicalCheckResult:
    check_id: str
    status: str
    message: str
    measured_values: dict[str, object]
    error_code: str | None = None


@dataclass(frozen=True)
class TechnicalChecksReport:
    metadata: dict[str, object]
    findings: list[TechnicalFindingDraft]
    checks: list[TechnicalCheckResult]


class MediaCheckFailure(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


ProgressCallback = Callable[[str, int], None]


def run_technical_checks(
    video_path: Path,
    video_type: VideoType | str,
    on_stage: ProgressCallback,
) -> TechnicalChecksReport:
    profile = video_type.value if isinstance(video_type, VideoType) else video_type
    thresholds = PILOT_THRESHOLDS.get(profile)
    if thresholds is None:
        raise ValueError(f"Unsupported technical-check profile: {profile}")

    checks: list[TechnicalCheckResult] = []
    findings: list[TechnicalFindingDraft] = []
    metadata: dict[str, object] = {}

    on_stage("checking_metadata", 5)
    try:
        metadata = probe_video(video_path)
    except HTTPException as error:
        detail = error.detail if isinstance(error.detail, dict) else {}
        code = str(detail.get("code", "VIDEO_METADATA_UNAVAILABLE"))
        message = str(detail.get("message", "ffprobe could not extract video metadata."))
        checks.append(_incomplete("metadata", code, message))
        checks.extend(
            _incomplete(check_id, "METADATA_UNAVAILABLE", "This check requires video metadata.")
            for check_id in (
                "motion_cut_rhythm",
                "black_frames",
                "frozen_frames",
                "silence",
                "loudness",
            )
        )
        return TechnicalChecksReport(metadata={}, findings=[], checks=checks)

    findings.extend(_metadata_findings(metadata, thresholds))
    missing_fields = [
        key for key in ("frame_rate", "aspect_ratio")
        if metadata.get(key) is None
    ]
    if metadata.get("video_codec") in {None, "", "unknown"}:
        missing_fields.append("video_codec")
    if metadata.get("has_audio") and metadata.get("audio_codec") in {None, ""}:
        missing_fields.append("audio_codec")
    checks.append(
        TechnicalCheckResult(
            check_id="metadata",
            status="incomplete" if missing_fields else "complete",
            message=(
                f"Metadata measured; unavailable values: {', '.join(missing_fields)}."
                if missing_fields
                else "Metadata measured with ffprobe."
            ),
            measured_values=dict(metadata),
            error_code="METADATA_FIELDS_UNAVAILABLE" if missing_fields else None,
        )
    )

    on_stage("checking_motion_cut_rhythm", 20)
    checks.append(_motion_cut_rhythm_check(video_path))

    on_stage("checking_black_frames", 38)
    try:
        black_log = _run_filter(
            video_path,
            "video",
            (
                f"blackdetect=d={thresholds.black_minimum_duration_seconds}:"
                f"pix_th={thresholds.black_pixel_threshold}:"
                f"pic_th={thresholds.black_picture_threshold}"
            ),
        )
        intervals = _parse_intervals(
            black_log,
            start_key="black_start",
            end_key="black_end",
            duration=float(metadata["duration_seconds"]),
        )
        checks.append(
            TechnicalCheckResult(
                check_id="black_frames",
                status="complete",
                message=f"Black-frame check completed; {len(intervals)} intervals detected.",
                measured_values={"intervals": intervals},
            )
        )
        for interval in intervals:
            if interval["duration_seconds"] < thresholds.black_minimum_duration_seconds:
                continue
            findings.append(
                _finding(
                    code="VIDEO_BLACK_INTERVAL",
                    severity=_severity(thresholds.black_severity),
                    title="Sustained black frames detected",
                    description="FFmpeg detected a sustained black interval in the video.",
                    suggested_fix="Check whether this black interval is intentional for the creative.",
                    evidence_type="ffmpeg_blackdetect",
                    start_seconds=interval["start_seconds"],
                    end_seconds=interval["end_seconds"],
                    measured_evidence=(
                        f"Measured black interval: {interval['duration_seconds']:.3f}s "
                        f"from {interval['start_seconds']:.3f}s to {interval['end_seconds']:.3f}s."
                    ),
                )
            )
    except MediaCheckFailure as error:
        checks.append(_incomplete("black_frames", error.code, str(error)))

    on_stage("checking_frozen_frames", 50)
    try:
        freeze_log = _run_filter(
            video_path,
            "video",
            (
                f"freezedetect=n={thresholds.freeze_noise_db}dB:"
                f"d={thresholds.freeze_minimum_duration_seconds}"
            ),
        )
        intervals = _parse_intervals(
            freeze_log,
            start_key="freeze_start",
            end_key="freeze_end",
            duration=float(metadata["duration_seconds"]),
        )
        checks.append(
            TechnicalCheckResult(
                check_id="frozen_frames",
                status="complete",
                message=f"Frozen-frame check completed; {len(intervals)} intervals detected.",
                measured_values={"intervals": intervals},
            )
        )
        for interval in intervals:
            if interval["duration_seconds"] < thresholds.freeze_minimum_duration_seconds:
                continue
            findings.append(
                _finding(
                    code="VIDEO_FROZEN_INTERVAL",
                    severity=_severity(thresholds.freeze_severity),
                    title="Sustained still frames detected",
                    description="FFmpeg detected a sustained frozen-frame interval in the video.",
                    suggested_fix="Review this still interval in context; it may be an intentional creative choice.",
                    evidence_type="ffmpeg_freezedetect",
                    start_seconds=interval["start_seconds"],
                    end_seconds=interval["end_seconds"],
                    measured_evidence=(
                        f"Measured frozen interval: {interval['duration_seconds']:.3f}s "
                        f"from {interval['start_seconds']:.3f}s to {interval['end_seconds']:.3f}s."
                    ),
                )
            )
    except MediaCheckFailure as error:
        checks.append(_incomplete("frozen_frames", error.code, str(error)))

    duration = float(metadata["duration_seconds"])
    if not metadata.get("has_audio", bool(metadata.get("audio_codec"))):
        on_stage("checking_silence", 65)
        findings.append(
            _finding(
                code="AUDIO_STREAM_MISSING",
                severity=_severity(thresholds.missing_audio_severity),
                title="No audio stream found",
                description="ffprobe found no audio stream in the uploaded video.",
                suggested_fix="Confirm that the audio is intentionally absent or export the intended audio track.",
                evidence_type="ffprobe_stream_metadata",
                start_seconds=0.0,
                end_seconds=duration,
                measured_evidence="Measured audio stream count: 0.",
            )
        )
        checks.append(
            _incomplete("silence", "AUDIO_STREAM_MISSING", "No audio stream is available for silence checks.")
        )
        checks.append(
            _incomplete("loudness", "AUDIO_STREAM_MISSING", "No audio stream is available for loudness checks.")
        )
        on_stage("checking_loudness", 76)
    else:
        on_stage("checking_silence", 65)
        try:
            silence_log = _run_filter(
                video_path,
                "audio",
                (
                    f"silencedetect=noise={thresholds.silence_noise_db}dB:"
                    f"d={thresholds.silence_minimum_duration_seconds}"
                ),
            )
            intervals = _parse_intervals(
                silence_log,
                start_key="silence_start",
                end_key="silence_end",
                duration=duration,
            )
            checks.append(
                TechnicalCheckResult(
                    check_id="silence",
                    status="complete",
                    message=f"Silence check completed; {len(intervals)} intervals detected.",
                    measured_values={"intervals": intervals, "noise_threshold_db": thresholds.silence_noise_db},
                )
            )
            for interval in intervals:
                if interval["duration_seconds"] < thresholds.silence_minimum_duration_seconds:
                    continue
                findings.append(
                    _finding(
                        code="AUDIO_SILENCE_INTERVAL",
                        severity=_severity(thresholds.silence_severity),
                        title="Sustained silence detected",
                        description="FFmpeg detected an audio-silence interval.",
                        suggested_fix="Review whether the silent interval is intentional for this placement.",
                        evidence_type="ffmpeg_silencedetect",
                        start_seconds=interval["start_seconds"],
                        end_seconds=interval["end_seconds"],
                        measured_evidence=(
                            f"Measured silence interval: {interval['duration_seconds']:.3f}s "
                            f"from {interval['start_seconds']:.3f}s to {interval['end_seconds']:.3f}s "
                            f"at a {thresholds.silence_noise_db}dB noise threshold."
                        ),
                    )
                )
        except MediaCheckFailure as error:
            checks.append(_incomplete("silence", error.code, str(error)))

        on_stage("checking_loudness", 76)
        try:
            loudness_log = _run_filter(video_path, "audio", "ebur128=peak=true")
            integrated_loudness, true_peak = _parse_loudness(loudness_log)
            measured_loudness = {
                "integrated_loudness_lufs": integrated_loudness,
                "true_peak_dbfs": true_peak,
            }
            checks.append(
                TechnicalCheckResult(
                    check_id="loudness",
                    status="complete",
                    message="Integrated loudness and true peak measured with ebur128.",
                    measured_values=measured_loudness,
                )
            )
            loudness_low = thresholds.loudness_target_lufs - thresholds.loudness_tolerance_lu
            loudness_high = thresholds.loudness_target_lufs + thresholds.loudness_tolerance_lu
            if not loudness_low <= integrated_loudness <= loudness_high:
                findings.append(
                    _finding(
                        code="AUDIO_LOUDNESS_OUT_OF_RANGE",
                        severity=FindingSeverity.SHOULD_FIX,
                        title="Integrated loudness is outside the pilot range",
                        description=(
                            f"Measured integrated loudness is {integrated_loudness:.1f} LUFS; "
                            f"target is {thresholds.loudness_target_lufs:.1f} LUFS, with an "
                            f"allowed range of {loudness_low:.1f} to {loudness_high:.1f} LUFS."
                        ),
                        suggested_fix=(
                            f"Review the mix against the pilot target of "
                            f"{thresholds.loudness_target_lufs:.1f} LUFS."
                        ),
                        evidence_type="ffmpeg_ebur128",
                        start_seconds=0.0,
                        end_seconds=duration,
                        measured_evidence=(
                            f"Measured integrated loudness: {integrated_loudness:.1f} LUFS; "
                            f"target: {thresholds.loudness_target_lufs:.1f} LUFS; "
                            f"allowed range: {loudness_low:.1f} to {loudness_high:.1f} LUFS."
                        ),
                    )
                )
            if isinstance(true_peak, float) and true_peak > thresholds.true_peak_max_dbfs:
                findings.append(
                    _finding(
                        code="AUDIO_TRUE_PEAK_ABOVE_PILOT_LIMIT",
                        severity=FindingSeverity.SHOULD_FIX,
                        title="True peak exceeds the pilot limit",
                        description="Measured true peak is above the configured pilot limit.",
                        suggested_fix="Reduce the master true peak and recheck the rendered file.",
                        evidence_type="ffmpeg_ebur128",
                        start_seconds=0.0,
                        end_seconds=duration,
                        measured_evidence=(
                            f"Measured true peak: {true_peak:.1f} dBFS; "
                            f"pilot maximum: {thresholds.true_peak_max_dbfs:.1f} dBFS."
                        ),
                    )
                )
        except MediaCheckFailure as error:
            checks.append(_incomplete("loudness", error.code, str(error)))

    return TechnicalChecksReport(
        metadata=metadata,
        findings=findings,
        checks=checks,
    )


def serialize_check_results(checks: list[TechnicalCheckResult]) -> list[dict[str, object]]:
    return [asdict(check) for check in checks]


def _motion_cut_rhythm_check(video_path: Path) -> TechnicalCheckResult:
    try:
        rhythm = measure_motion_cut_rhythm(video_path)
    except MotionCutRhythmFailure as error:
        return _incomplete("motion_cut_rhythm", error.code, str(error))
    return TechnicalCheckResult(
        check_id="motion_cut_rhythm",
        status="complete",
        message=(
            f"Motion/cut-rhythm check completed; "
            f"{len(rhythm.cut_timestamps)} cut(s) and "
            f"{len(rhythm.motion_per_second)} sampled motion interval(s) measured."
        ),
        measured_values={
            "duration_seconds": rhythm.duration_seconds,
            "cut_timestamps": rhythm.cut_timestamps,
            "motion_per_second": rhythm.motion_per_second,
            "hook_motion_score": rhythm.hook_motion_score,
            "pacing_score": rhythm.pacing_score,
            "cut_rate_per_minute": rhythm.cut_rate_per_minute,
            "motion_discontinuities": [
                {
                    "frame_index_a": item.frame_index_a,
                    "frame_index_b": item.frame_index_b,
                    "diff": item.diff,
                    "baseline": item.baseline,
                    "ratio": item.ratio,
                }
                for item in rhythm.motion_discontinuities
            ],
        },
    )


def _metadata_findings(
    metadata: dict[str, object],
    thresholds: TechnicalThresholds,
) -> list[TechnicalFindingDraft]:
    duration = float(metadata["duration_seconds"])
    findings: list[TechnicalFindingDraft] = []
    if not thresholds.minimum_duration_seconds <= duration <= thresholds.maximum_duration_seconds:
        findings.append(
            _finding(
                code="VIDEO_DURATION_OUT_OF_PILOT_RANGE",
                severity=FindingSeverity.SHOULD_FIX,
                title="Video duration is outside the pilot range",
                description="Measured duration is outside the configured profile pilot range.",
                suggested_fix="Confirm the selected video profile and trim or extend the cut if needed.",
                evidence_type="ffprobe_format_metadata",
                start_seconds=0.0,
                end_seconds=duration,
                measured_evidence=(
                    f"Measured duration: {duration:.3f}s; pilot range: "
                    f"{thresholds.minimum_duration_seconds:.1f} to {thresholds.maximum_duration_seconds:.1f}s."
                ),
            )
        )

    width, height = int(metadata["width"]), int(metadata["height"])
    if min(width, height) < thresholds.minimum_short_dimension_pixels:
        findings.append(
            _finding(
                code="VIDEO_RESOLUTION_BELOW_PILOT_MINIMUM",
                severity=FindingSeverity.SHOULD_FIX,
                title="Video resolution is below the pilot minimum",
                description="The shorter encoded dimension is below the profile pilot minimum.",
                suggested_fix="Export at a higher resolution and validate the uploaded render again.",
                evidence_type="ffprobe_stream_metadata",
                start_seconds=0.0,
                end_seconds=duration,
                measured_evidence=(
                    f"Measured resolution: {width}x{height}; shorter dimension: {min(width, height)}px; "
                    f"pilot minimum: {thresholds.minimum_short_dimension_pixels}px."
                ),
            )
        )

    aspect_ratio = metadata.get("aspect_ratio")
    if aspect_ratio is not None and thresholds.acceptable_aspect_ratios:
        if min(abs(float(aspect_ratio) - allowed) for allowed in thresholds.acceptable_aspect_ratios) > thresholds.aspect_ratio_tolerance:
            findings.append(
                _finding(
                    code="VIDEO_ASPECT_RATIO_OUTSIDE_PILOT_PROFILES",
                    severity=FindingSeverity.SHOULD_FIX,
                    title="Aspect ratio is outside the pilot profile set",
                    description="The measured aspect ratio is not close to a configured Meta Ad pilot ratio.",
                    suggested_fix="Confirm the intended placement and export the corresponding aspect ratio.",
                    evidence_type="ffprobe_stream_metadata",
                    start_seconds=0.0,
                    end_seconds=duration,
                    measured_evidence=(
                        f"Measured aspect ratio: {float(aspect_ratio):.4f}; "
                        f"pilot ratios: {', '.join(f'{ratio:.4f}' for ratio in thresholds.acceptable_aspect_ratios)}."
                    ),
                )
            )

    frame_rate = metadata.get("frame_rate")
    if frame_rate is not None and not thresholds.minimum_frame_rate <= float(frame_rate) <= thresholds.maximum_frame_rate:
        findings.append(
            _finding(
                code="VIDEO_FRAME_RATE_OUT_OF_PILOT_RANGE",
                severity=FindingSeverity.SHOULD_FIX,
                title="Frame rate is outside the pilot range",
                description="Measured frame rate is outside the configured pilot range.",
                suggested_fix="Confirm the delivery specification and export using its intended frame rate.",
                evidence_type="ffprobe_stream_metadata",
                start_seconds=0.0,
                end_seconds=duration,
                measured_evidence=(
                    f"Measured frame rate: {float(frame_rate):.3f} fps; pilot range: "
                    f"{thresholds.minimum_frame_rate:.1f} to {thresholds.maximum_frame_rate:.1f} fps."
                ),
            )
        )
    return findings


def _run_filter(video_path: Path, stream: str, filter_value: str) -> str:
    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        raise MediaCheckFailure("FFMPEG_UNAVAILABLE", "FFmpeg is not installed or configured.")
    stream_option = "-vf" if stream == "video" else "-af"
    command = [
        binary,
        "-hide_banner",
        "-nostdin",
        "-v",
        "info",
        "-i",
        str(video_path),
        stream_option,
        filter_value,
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
    except subprocess.TimeoutExpired as error:
        raise MediaCheckFailure("MEDIA_CHECK_TIMEOUT", "FFmpeg check exceeded the configured time limit.") from error
    except subprocess.CalledProcessError as error:
        raise MediaCheckFailure("MEDIA_CHECK_FAILED", "FFmpeg could not complete this technical check.") from error
    except OSError as error:
        raise MediaCheckFailure("FFMPEG_EXECUTION_FAILED", "FFmpeg could not be started.") from error
    return result.stderr


def _parse_intervals(
    log: str,
    start_key: str,
    end_key: str,
    duration: float,
) -> list[dict[str, float]]:
    number = r"([-+]?\d+(?:\.\d+)?)"
    starts = [float(match.group(1)) for match in re.finditer(rf"{re.escape(start_key)}:\s*{number}", log)]
    ends = [float(match.group(1)) for match in re.finditer(rf"{re.escape(end_key)}:\s*{number}", log)]
    intervals: list[dict[str, float]] = []
    end_index = 0
    for start in starts:
        while end_index < len(ends) and ends[end_index] < start:
            end_index += 1
        end = ends[end_index] if end_index < len(ends) else duration
        if end_index < len(ends):
            end_index += 1
        start = max(0.0, min(start, duration))
        end = max(start, min(end, duration))
        intervals.append(
            {
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "duration_seconds": round(end - start, 3),
            }
        )
    return intervals


def _parse_loudness(log: str) -> tuple[float, float | str]:
    loudness_values = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS", log)
    peak_values = re.findall(r"\bPeak:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dBFS", log, re.IGNORECASE)
    if not loudness_values or not peak_values:
        raise MediaCheckFailure(
            "LOUDNESS_MEASUREMENT_UNAVAILABLE",
            "FFmpeg ebur128 output did not contain integrated loudness and true-peak measurements.",
        )
    peak_value = peak_values[-1].lower()
    true_peak: float | str = peak_value if "inf" in peak_value else float(peak_value)
    if isinstance(true_peak, float) and not math.isfinite(true_peak):
        raise MediaCheckFailure(
            "LOUDNESS_MEASUREMENT_INVALID",
            "FFmpeg ebur128 returned a non-finite true-peak measurement.",
        )
    return float(loudness_values[-1]), true_peak


def _finding(
    *,
    code: str,
    severity: FindingSeverity,
    title: str,
    description: str,
    suggested_fix: str,
    evidence_type: str,
    start_seconds: float,
    end_seconds: float,
    measured_evidence: str,
) -> TechnicalFindingDraft:
    start = max(0.0, round(start_seconds, 3))
    end = max(start, round(end_seconds, 3))
    return TechnicalFindingDraft(
        code=code,
        severity=severity,
        title=title,
        description=description,
        suggested_fix=suggested_fix,
        evidence_type=evidence_type,
        start_seconds=start,
        end_seconds=end,
        measured_evidence=measured_evidence,
    )


def _incomplete(check_id: str, error_code: str, message: str) -> TechnicalCheckResult:
    return TechnicalCheckResult(
        check_id=check_id,
        status="incomplete",
        message=message,
        measured_values={},
        error_code=error_code,
    )


def _severity(value: str) -> FindingSeverity:
    return FindingSeverity(value)
