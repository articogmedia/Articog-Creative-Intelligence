from __future__ import annotations

from fractions import Fraction
import json
import logging
import math
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import get_settings
from app.services.media.checks import (
    MediaCheckFailure,
    TechnicalCheckResult,
    _parse_intervals,
    _parse_loudness,
    _run_filter,
)
from app.services.media.ffmpeg import probe_delivery_video


logger = logging.getLogger("articog.delivery_qc")
_PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_PROFILE_DIRECTORY = Path(__file__).resolve().parents[1] / "delivery_profiles"


class VideoDeliveryRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    container: str | None = None
    codec: str | None = None
    frame_rate_fps: float | None = Field(default=None, gt=0)
    width_px: int | None = Field(default=None, gt=0)
    height_px: int | None = Field(default=None, gt=0)
    aspect_ratio: str | None = None
    color_space: str | None = None
    color_primaries: str | None = None
    color_transfer: str | None = None
    hdr_metadata: str | None = None


class AudioDeliveryRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codec: str | None = None
    channels: int | None = Field(default=None, gt=0)
    integrated_loudness_lkfs: float | None = None
    loudness_tolerance_lu: float | None = Field(default=None, ge=0)
    true_peak_max_db_tp: float | None = None


class TimedTrackRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str | None = None
    sync_tolerance_ms: float | None = Field(default=None, ge=0)


class BlackFrameRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    maximum_interval_seconds: float | None = Field(default=None, ge=0)
    pixel_threshold: float | None = Field(default=None, ge=0, le=1)
    picture_threshold: float | None = Field(default=None, ge=0, le=1)


class FreezeFrameRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    maximum_interval_seconds: float | None = Field(default=None, ge=0)
    minimum_detection_seconds: float | None = Field(default=None, ge=0)
    noise_db: float | None = None


class DeliveryTestRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    black_frames: BlackFrameRequirements = Field(default_factory=BlackFrameRequirements)
    freeze_frames: FreezeFrameRequirements = Field(default_factory=FreezeFrameRequirements)
    flashing_image_test_required: bool | None = None
    photosensitivity_certification_required: bool | None = None


class ManualDeliveryRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credits_required: bool | None = None
    localized_versions: list[str] | None = None
    required_reports: list[str] | None = None
    specialist_inspection_required: bool | None = None


class DeliveryQCProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str
    buyer: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=160)
    version: str | None = None
    profile_version: int | None = Field(default=None, ge=1)
    workspace_managed: bool = False
    example_only: bool = False
    notice: str | None = None
    video: VideoDeliveryRequirements = Field(default_factory=VideoDeliveryRequirements)
    audio: AudioDeliveryRequirements = Field(default_factory=AudioDeliveryRequirements)
    subtitles: TimedTrackRequirements = Field(default_factory=TimedTrackRequirements)
    captions: TimedTrackRequirements = Field(default_factory=TimedTrackRequirements)
    tests: DeliveryTestRequirements = Field(default_factory=DeliveryTestRequirements)
    delivery: ManualDeliveryRequirements = Field(default_factory=ManualDeliveryRequirements)

    @classmethod
    def model_validate_profile(cls, data: Any) -> "DeliveryQCProfile":
        profile = cls.model_validate(data)
        if not _PROFILE_ID.fullmatch(profile.profile_id):
            raise ValueError("profile_id must be a lowercase file-safe identifier.")
        return profile


class DeliveryQCConfigurationError(RuntimeError):
    pass


def load_delivery_profile(path: Path) -> DeliveryQCProfile:
    try:
        profile = DeliveryQCProfile.model_validate_profile(
            json.loads(path.read_text(encoding="utf-8"))
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError, ValueError) as error:
        raise DeliveryQCConfigurationError(
            f"Invalid delivery profile {path.name}: {error}"
        ) from error
    if path.stem != profile.profile_id:
        raise DeliveryQCConfigurationError(
            f"Delivery profile filename {path.name} must match profile_id {profile.profile_id!r}."
        )
    return profile


def list_delivery_profiles() -> list[DeliveryQCProfile]:
    try:
        paths = sorted(_PROFILE_DIRECTORY.glob("*.json"))
    except OSError as error:
        raise DeliveryQCConfigurationError("Delivery profile directory is unavailable.") from error
    profiles = [load_delivery_profile(path) for path in paths]
    profile_ids = [profile.profile_id for profile in profiles]
    if len(profile_ids) != len(set(profile_ids)):
        raise DeliveryQCConfigurationError("Delivery profile IDs must be unique.")
    return profiles


def get_delivery_profile(profile_id: str) -> DeliveryQCProfile:
    if not _PROFILE_ID.fullmatch(profile_id):
        raise DeliveryQCConfigurationError("Delivery profile ID is invalid.")
    profile_path = _PROFILE_DIRECTORY / f"{profile_id}.json"
    if not profile_path.is_file():
        raise FileNotFoundError(profile_id)
    return load_delivery_profile(profile_path)


def run_delivery_qc(
    video_path: Path,
    profile: DeliveryQCProfile,
) -> tuple[dict[str, object], list[TechnicalCheckResult]]:
    try:
        metadata = probe_delivery_video(video_path)
    except HTTPException as error:
        detail = error.detail if isinstance(error.detail, dict) else {}
        return {}, _all_unverified_checks(
            profile,
            f"Not verified: ffprobe could not measure the master ({detail.get('code', 'VIDEO_METADATA_UNAVAILABLE')}).",
            "DELIVERY_METADATA_UNAVAILABLE",
        )

    checks: list[TechnicalCheckResult] = []
    video = profile.video
    checks.extend(
        [
            _compare(
                profile,
                "delivery_container",
                "Container",
                video.container,
                metadata.get("format_name"),
                _container_matches,
            ),
            _compare(
                profile,
                "delivery_video_codec",
                "Video codec",
                video.codec,
                metadata.get("video_codec"),
                _casefold_equal,
            ),
            _compare(
                profile,
                "delivery_frame_rate",
                "Frame rate",
                video.frame_rate_fps,
                metadata.get("frame_rate"),
                _decimal_precision_equal,
            ),
            _compare(
                profile,
                "delivery_width",
                "Width",
                video.width_px,
                metadata.get("width"),
                _equal,
            ),
            _compare(
                profile,
                "delivery_height",
                "Height",
                video.height_px,
                metadata.get("height"),
                _equal,
            ),
            _compare(
                profile,
                "delivery_aspect_ratio",
                "Aspect ratio",
                video.aspect_ratio,
                metadata.get("aspect_ratio_ratio"),
                _aspect_ratio_equal,
            ),
            _compare(
                profile,
                "delivery_color_space",
                "Colour space",
                video.color_space,
                metadata.get("color_space"),
                _casefold_equal,
            ),
            _compare(
                profile,
                "delivery_color_primaries",
                "Colour primaries",
                video.color_primaries,
                metadata.get("color_primaries"),
                _casefold_equal,
            ),
            _compare(
                profile,
                "delivery_color_transfer",
                "Colour transfer / HDR transfer",
                video.color_transfer,
                metadata.get("color_transfer"),
                _casefold_equal,
            ),
            _compare(
                profile,
                "delivery_hdr_metadata",
                "HDR metadata",
                video.hdr_metadata,
                metadata.get("hdr_metadata"),
                _casefold_equal,
            ),
        ]
    )
    checks.extend(
        [
            _incomplete_result(
                "delivery_subtitle_content_sync",
                "Not verified: ffprobe stream timing does not certify dialogue-to-subtitle synchronization.",
                "DELIVERY_SYNC_REQUIRES_INSPECTION",
            ),
            _incomplete_result(
                "delivery_caption_content_sync",
                "Not verified: caption synchronization requires buyer-accepted inspection.",
                "DELIVERY_SYNC_REQUIRES_INSPECTION",
            ),
        ]
    )

    audio = profile.audio
    audio_codec = metadata.get("audio_codec")
    audio_channels = metadata.get("audio_channels")
    if metadata.get("has_audio") is False:
        audio_codec = "no_audio_stream"
        audio_channels = 0
    checks.extend(
        [
            _compare(
                profile,
                "delivery_audio_codec",
                "Audio codec",
                audio.codec,
                audio_codec,
                _casefold_equal,
            ),
            _compare(
                profile,
                "delivery_audio_channels",
                "Audio channels",
                audio.channels,
                audio_channels,
                _equal,
            ),
        ]
    )
    loudness, true_peak = _measure_audio(video_path, audio, metadata)
    checks.extend(
        [
            _compare(
                profile,
                "delivery_audio_loudness",
                "Integrated audio loudness",
                _target_with_tolerance(
                    audio.integrated_loudness_lkfs,
                    audio.loudness_tolerance_lu,
                ),
                loudness,
                _range_match,
            ),
            _compare(
                profile,
                "delivery_audio_true_peak",
                "Audio true peak",
                audio.true_peak_max_db_tp,
                true_peak,
                _maximum_match,
            ),
        ]
    )

    subtitle_codecs = metadata.get("subtitle_codecs")
    subtitle_start_offsets = metadata.get("subtitle_start_offsets_ms")
    checks.extend(
        [
            _compare(
                profile,
                "delivery_subtitle_format",
                "Subtitle format",
                profile.subtitles.format,
                subtitle_codecs,
                _list_contains,
            ),
            _track_start_check(
                profile,
                "delivery_subtitle_stream_start",
                "Subtitle stream start offset",
                profile.subtitles.sync_tolerance_ms,
                subtitle_start_offsets,
            ),
            _compare(
                profile,
                "delivery_caption_format",
                "Caption format",
                profile.captions.format,
                (
                    metadata.get("caption_format")
                    if profile.captions.format is not None
                    and profile.captions.format.casefold() in {"present", "absent"}
                    else None
                ),
                _casefold_equal,
            ),
            _track_start_check(
                profile,
                "delivery_caption_stream_start",
                "Caption stream start offset",
                profile.captions.sync_tolerance_ms,
                metadata.get("caption_start_offsets_ms"),
            ),
        ]
    )
    checks.extend(_test_checks(video_path, profile, float(metadata["duration_seconds"])))
    checks.extend(_manual_checks(profile))
    return metadata, checks


def run_vmaf_check(
    master_path: Path,
    reference_path: Path,
    timeout_seconds: int,
) -> TechnicalCheckResult:
    settings = get_settings()
    binary = shutil.which(settings.ffmpeg_bin)
    if binary is None:
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: FFmpeg is unavailable; VMAF was not run.",
            "LIBVMAF_UNAVAILABLE",
        )
    try:
        version_result = subprocess.run(
            [binary, "-version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        build_line = version_result.stdout.splitlines()[0] if version_result.stdout else None
        configuration_line = next(
            (line for line in version_result.stdout.splitlines() if line.startswith("configuration:")),
            "",
        )
        if "--enable-libvmaf" not in configuration_line:
            return _incomplete_result(
                "delivery_vmaf",
                "Not verified: the configured FFmpeg build does not report libvmaf support.",
                "LIBVMAF_UNAVAILABLE",
                {"ffmpeg_build": build_line},
            )
        result = subprocess.run(
            [
                binary,
                "-hide_banner",
                "-nostdin",
                "-v",
                "info",
                "-i",
                str(master_path),
                "-i",
                str(reference_path),
                "-lavfi",
                "[0:v]setpts=PTS-STARTPTS[master];"
                "[1:v]setpts=PTS-STARTPTS[reference];"
                "[master][reference]libvmaf",
                "-f",
                "null",
                "-",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: VMAF exceeded the configured media time limit.",
            "LIBVMAF_TIMEOUT",
        )
    except subprocess.CalledProcessError:
        logger.exception("FFmpeg VMAF comparison failed.")
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: FFmpeg could not compute VMAF for the supplied reference master.",
            "LIBVMAF_FAILED",
        )
    except OSError:
        logger.exception("Could not run FFmpeg VMAF comparison.")
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: FFmpeg could not run the VMAF comparison.",
            "LIBVMAF_FAILED",
        )

    matches = re.findall(r"VMAF score:\s*(-?(?:\d+(?:\.\d+)?|inf))", result.stderr)
    if not matches or matches[-1].lower() == "inf":
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: FFmpeg did not return a finite VMAF score.",
            "LIBVMAF_RESULT_UNAVAILABLE",
            {"ffmpeg_build": build_line},
        )
    score = float(matches[-1])
    if not math.isfinite(score):
        return _incomplete_result(
            "delivery_vmaf",
            "Not verified: FFmpeg returned a non-finite VMAF score.",
            "LIBVMAF_RESULT_INVALID",
            {"ffmpeg_build": build_line},
        )
    return TechnicalCheckResult(
        check_id="delivery_vmaf",
        status="complete",
        message=(
            "VMAF comparison was measured against the supplied reference master. "
            "No buyer acceptance threshold was supplied; the score is informational, not a pass."
        ),
        measured_values={
            "score": score,
            "ffmpeg_build": build_line,
            "conformant": None,
            "reference_supplied": True,
        },
    )


def run_optional_vmaf_check(
    master_path: Path,
    reference_path: Path | None,
    timeout_seconds: int,
) -> TechnicalCheckResult | None:
    if reference_path is None:
        return None
    return run_vmaf_check(master_path, reference_path, timeout_seconds)


def _all_unverified_checks(
    profile: DeliveryQCProfile,
    message: str,
    error_code: str,
) -> list[TechnicalCheckResult]:
    base = [
        ("delivery_container", "Container", profile.video.container),
        ("delivery_video_codec", "Video codec", profile.video.codec),
        ("delivery_frame_rate", "Frame rate", profile.video.frame_rate_fps),
        ("delivery_width", "Width", profile.video.width_px),
        ("delivery_height", "Height", profile.video.height_px),
        ("delivery_aspect_ratio", "Aspect ratio", profile.video.aspect_ratio),
        ("delivery_color_space", "Colour space", profile.video.color_space),
        ("delivery_color_primaries", "Colour primaries", profile.video.color_primaries),
        ("delivery_color_transfer", "Colour transfer / HDR transfer", profile.video.color_transfer),
        ("delivery_hdr_metadata", "HDR metadata", profile.video.hdr_metadata),
        ("delivery_audio_codec", "Audio codec", profile.audio.codec),
        ("delivery_audio_channels", "Audio channels", profile.audio.channels),
        ("delivery_audio_loudness", "Integrated audio loudness", profile.audio.integrated_loudness_lkfs),
        ("delivery_audio_true_peak", "Audio true peak", profile.audio.true_peak_max_db_tp),
        ("delivery_subtitle_format", "Subtitle format", profile.subtitles.format),
        ("delivery_subtitle_stream_start", "Subtitle stream start offset", profile.subtitles.sync_tolerance_ms),
        ("delivery_caption_format", "Caption format", profile.captions.format),
        ("delivery_caption_stream_start", "Caption stream start offset", profile.captions.sync_tolerance_ms),
        ("delivery_subtitle_content_sync", "Subtitle dialogue synchronization", None),
        ("delivery_caption_content_sync", "Caption synchronization", None),
    ]
    checks = [
        _incomplete_result(
            check_id,
            f"Not verified: {message}",
            error_code,
            {"expected": expected, "actual": None, "conformant": None},
        )
        for check_id, _label, expected in base
    ]
    checks.extend(
        _incomplete_result(
            check_id,
            f"Not verified: {message}",
            error_code,
            {"conformant": None},
        )
        for check_id in (
            "delivery_black_frames",
            "delivery_freeze_frames",
            "delivery_flashing_image_test",
            "delivery_photosensitivity_certification",
            "delivery_credits",
            "delivery_localized_versions",
            "delivery_required_reports",
            "delivery_specialist_inspection",
        )
    )
    return checks


def _measure_audio(
    video_path: Path,
    requirements: AudioDeliveryRequirements,
    metadata: dict[str, object],
) -> tuple[float | None, float | None]:
    needs_loudness = requirements.integrated_loudness_lkfs is not None
    needs_peak = requirements.true_peak_max_db_tp is not None
    if not needs_loudness and not needs_peak:
        return None, None
    if metadata.get("has_audio") is not True:
        return None, None
    try:
        log = _run_filter(video_path, "audio", "ebur128=peak=true")
        loudness, peak = _parse_loudness(log)
    except MediaCheckFailure:
        logger.exception("Delivery QC loudness measurement failed.")
        return None, None
    return loudness, peak if isinstance(peak, float) else None


def _test_checks(
    video_path: Path,
    profile: DeliveryQCProfile,
    duration_seconds: float,
) -> list[TechnicalCheckResult]:
    results: list[TechnicalCheckResult] = []
    black = profile.tests.black_frames
    if (
        black.maximum_interval_seconds is None
        or black.pixel_threshold is None
        or black.picture_threshold is None
    ):
        results.append(
            _unconfigured_test("delivery_black_frames", profile)
        )
    else:
        try:
            log = _run_filter(
                video_path,
                "video",
                f"blackdetect=d=0:pix_th={black.pixel_threshold}:pic_th={black.picture_threshold}",
            )
            intervals = _parse_intervals(log, "black_start", "black_end", duration_seconds)
            results.append(
                _test_threshold_result(
                    profile,
                    "delivery_black_frames",
                    "Black-frame test",
                    intervals,
                    black.maximum_interval_seconds,
                )
            )
        except MediaCheckFailure as error:
            results.append(_incomplete_result("delivery_black_frames", f"Not verified: {error}", error.code))

    freeze = profile.tests.freeze_frames
    if (
        freeze.maximum_interval_seconds is None
        or freeze.minimum_detection_seconds is None
        or freeze.noise_db is None
    ):
        results.append(
            _unconfigured_test("delivery_freeze_frames", profile)
        )
    else:
        try:
            log = _run_filter(
                video_path,
                "video",
                f"freezedetect=n={freeze.noise_db}dB:d={freeze.minimum_detection_seconds}",
            )
            intervals = _parse_intervals(log, "freeze_start", "freeze_end", duration_seconds)
            results.append(
                _test_threshold_result(
                    profile,
                    "delivery_freeze_frames",
                    "Freeze-frame test",
                    intervals,
                    freeze.maximum_interval_seconds,
                )
            )
        except MediaCheckFailure as error:
            results.append(_incomplete_result("delivery_freeze_frames", f"Not verified: {error}", error.code))

    results.extend(
        [
            _certification_requirement(
                profile,
                "delivery_flashing_image_test",
                "Flashing-image test",
                profile.tests.flashing_image_test_required,
                "A VLM flag is not a certified photosensitivity test.",
            ),
            _certification_requirement(
                profile,
                "delivery_photosensitivity_certification",
                "Photosensitivity certification",
                profile.tests.photosensitivity_certification_required,
                "Certification requires a buyer-accepted test report or specialist inspection.",
            ),
        ]
    )
    return results


def _manual_checks(profile: DeliveryQCProfile) -> list[TechnicalCheckResult]:
    delivery = profile.delivery
    return [
        _manual_requirement(profile, "delivery_credits", "Credits", delivery.credits_required),
        _manual_list(profile, "delivery_localized_versions", "Localized versions", delivery.localized_versions),
        _manual_list(profile, "delivery_required_reports", "Required reports", delivery.required_reports),
        _manual_requirement(
            profile,
            "delivery_specialist_inspection",
            "Specialist delivery inspection",
            delivery.specialist_inspection_required,
        ),
    ]


def _track_start_check(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    tolerance_ms: float | None,
    start_offsets_ms: object,
) -> TechnicalCheckResult:
    if tolerance_ms is None:
        return _compare(profile, check_id, label, None, None, _maximum_match)
    if not isinstance(start_offsets_ms, list) or not start_offsets_ms:
        return _compare(profile, check_id, label, tolerance_ms, None, _maximum_match)
    parsed_starts = [
        abs(float(value))
        for value in start_offsets_ms
        if isinstance(value, (int, float)) and math.isfinite(float(value))
    ]
    if not parsed_starts:
        return _compare(profile, check_id, label, tolerance_ms, None, _maximum_match)
    actual = min(parsed_starts)
    return _compare(
        profile,
        check_id,
        label,
        tolerance_ms,
        actual,
        _maximum_match,
        note="Track-start offset only; dialogue/caption synchronization remains not verified.",
    )


def _compare(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    expected: object,
    actual: object,
    comparator: Callable[[object, object], bool],
    note: str | None = None,
) -> TechnicalCheckResult:
    values = {"expected": expected, "actual": actual, "conformant": None}
    if expected is None:
        message = f"Not verified: the buyer profile does not specify {label.lower()}."
        return _incomplete_result(check_id, message, "DELIVERY_REQUIREMENT_UNKNOWN", values)
    if actual is None:
        message = f"Not verified: {label.lower()} could not be measured from the master."
        return _incomplete_result(check_id, message, "DELIVERY_MEASUREMENT_UNAVAILABLE", values)
    matches = comparator(expected, actual)
    values["conformant"] = matches
    if profile.example_only:
        values["example_profile_match"] = matches
        message = (
            "Not verified: this profile is example only; replace it with the buyer's current sheet."
        )
        return _incomplete_result(check_id, message, "DELIVERY_PROFILE_EXAMPLE_ONLY", values)
    if not matches:
        message = f"Measured {label.lower()} does not match the buyer profile."
        return _incomplete_result(check_id, message, "DELIVERY_REQUIREMENT_MISMATCH", values)
    if note:
        message = note
    else:
        message = f"Measured {label.lower()} matches the buyer profile."
    return TechnicalCheckResult(check_id, "complete", message, values)


def _target_with_tolerance(
    target: float | None,
    tolerance: float | None,
) -> dict[str, float] | None:
    if target is None or tolerance is None:
        return None
    return {"minimum": target - tolerance, "maximum": target + tolerance}


def _range_match(expected: object, actual: object) -> bool:
    if not isinstance(expected, dict) or not isinstance(actual, (float, int)):
        return False
    low, high = expected.get("minimum"), expected.get("maximum")
    return isinstance(low, (float, int)) and isinstance(high, (float, int)) and low <= actual <= high


def _maximum_match(expected: object, actual: object) -> bool:
    return isinstance(expected, (float, int)) and isinstance(actual, (float, int)) and actual <= expected


def _equal(expected: object, actual: object) -> bool:
    return expected == actual


def _casefold_equal(expected: object, actual: object) -> bool:
    return (
        isinstance(expected, str)
        and isinstance(actual, str)
        and expected.strip().casefold() == actual.strip().casefold()
    )


def _container_matches(expected: object, actual: object) -> bool:
    return (
        isinstance(expected, str)
        and isinstance(actual, str)
        and expected.strip().casefold()
        in {item.strip().casefold() for item in actual.split(",")}
    )


def _decimal_precision_equal(expected: object, actual: object) -> bool:
    if not isinstance(expected, (float, int)) or not isinstance(actual, (float, int)):
        return False
    precision = max(0, len(str(expected).partition(".")[2]))
    return round(float(actual), precision) == float(expected)


def _aspect_ratio_equal(expected: object, actual: object) -> bool:
    if not isinstance(expected, str) or not isinstance(actual, str):
        return False
    try:
        expected_fraction = Fraction(expected.replace(":", "/"))
        actual_fraction = Fraction(actual.replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        return False
    return expected_fraction == actual_fraction


def _list_contains(expected: object, actual: object) -> bool:
    return (
        isinstance(expected, str)
        and isinstance(actual, list)
        and any(isinstance(item, str) and item.casefold() == expected.casefold() for item in actual)
    )


def _unconfigured_test(
    check_id: str,
    profile: DeliveryQCProfile,
) -> TechnicalCheckResult:
    message = (
        "Not verified: the buyer's current sheet must provide the test thresholds."
    )
    if profile.example_only:
        message = "Not verified: this profile is example only; replace it with the buyer's current sheet."
    return _incomplete_result(check_id, message, "DELIVERY_TEST_REQUIREMENTS_UNKNOWN")


def _test_threshold_result(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    intervals: list[dict[str, float]],
    maximum_interval: float,
) -> TechnicalCheckResult:
    conforms = all(item["duration_seconds"] <= maximum_interval for item in intervals)
    values = {
        "intervals": intervals,
        "maximum_interval_seconds": maximum_interval,
        "conformant": conforms,
    }
    if profile.example_only:
        return _incomplete_result(
            check_id,
            "Not verified: this profile is example only; replace it with the buyer's current sheet.",
            "DELIVERY_PROFILE_EXAMPLE_ONLY",
            values,
        )
    if not conforms:
        return _incomplete_result(
            check_id,
            f"Measured {label.lower()} exceeds the buyer profile threshold.",
            "DELIVERY_REQUIREMENT_MISMATCH",
            values,
        )
    return TechnicalCheckResult(
        check_id,
        "complete",
        f"{label} was measured against the buyer profile.",
        values,
    )


def _certification_requirement(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    required: bool | None,
    note: str,
) -> TechnicalCheckResult:
    if required is False and not profile.example_only:
        return TechnicalCheckResult(
            check_id,
            "complete",
            f"The buyer profile explicitly marks {label.lower()} as not required.",
            {"required": False, "conformant": True},
        )
    if required is None:
        return _unconfigured_test(check_id, profile)
    return _incomplete_result(
        check_id,
        f"Not verified: {note}",
        "DELIVERY_CERTIFICATION_NOT_PROVIDED",
        {"required": True, "conformant": None},
    )


def _manual_requirement(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    required: bool | None,
) -> TechnicalCheckResult:
    if required is None:
        return _incomplete_result(
            check_id,
            f"Not verified: the buyer profile does not specify whether {label.lower()} is required.",
            "DELIVERY_REQUIREMENT_UNKNOWN",
            {"required": None, "conformant": None},
        )
    if required is False and not profile.example_only:
        return TechnicalCheckResult(
            check_id,
            "complete",
            f"The buyer profile explicitly marks {label.lower()} as not required.",
            {"required": False, "conformant": True},
        )
    return _incomplete_result(
        check_id,
        f"Not verified: {label} requires manual evidence; an automated media probe cannot confirm it.",
        "DELIVERY_MANUAL_EVIDENCE_REQUIRED",
        {"required": True, "conformant": None},
    )


def _manual_list(
    profile: DeliveryQCProfile,
    check_id: str,
    label: str,
    expected: list[str] | None,
) -> TechnicalCheckResult:
    if expected is None:
        return _incomplete_result(
            check_id,
            f"Not verified: the buyer profile does not specify {label.lower()}.",
            "DELIVERY_REQUIREMENT_UNKNOWN",
            {"expected": None, "conformant": None},
        )
    if not expected and not profile.example_only:
        return TechnicalCheckResult(
            check_id,
            "complete",
            f"The buyer profile lists no required {label.lower()}.",
            {"expected": [], "conformant": True},
        )
    return _incomplete_result(
        check_id,
        f"Not verified: required {label.lower()} need manual delivery evidence.",
        "DELIVERY_MANUAL_EVIDENCE_REQUIRED",
        {"expected": expected, "conformant": None},
    )


def _incomplete_result(
    check_id: str,
    message: str,
    error_code: str,
    measured_values: dict[str, object] | None = None,
) -> TechnicalCheckResult:
    return TechnicalCheckResult(
        check_id,
        "incomplete",
        message,
        measured_values or {},
        error_code,
    )
