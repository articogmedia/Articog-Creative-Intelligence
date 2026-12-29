"""Editable pilot thresholds for deterministic technical video checks."""

from dataclasses import dataclass


PILOT_VALUES_NOTICE = (
    "Pilot values only. Tune these thresholds with product, platform, and reviewer validation "
    "before production use."
)


@dataclass(frozen=True)
class TechnicalThresholds:
    minimum_duration_seconds: float
    maximum_duration_seconds: float
    minimum_short_dimension_pixels: int
    acceptable_aspect_ratios: tuple[float, ...]
    aspect_ratio_tolerance: float
    minimum_frame_rate: float
    maximum_frame_rate: float
    black_minimum_duration_seconds: float
    black_pixel_threshold: float
    black_picture_threshold: float
    black_severity: str
    freeze_minimum_duration_seconds: float
    freeze_noise_db: int
    freeze_severity: str
    silence_minimum_duration_seconds: float
    silence_noise_db: int
    silence_severity: str
    missing_audio_severity: str
    loudness_target_lufs: float
    loudness_tolerance_lu: float
    true_peak_max_dbfs: float
    audio_sample_peak_max_dbfs: float


PILOT_THRESHOLDS: dict[str, TechnicalThresholds] = {
    "meta_ad": TechnicalThresholds(
        minimum_duration_seconds=3.0,
        maximum_duration_seconds=90.0,
        minimum_short_dimension_pixels=720,
        acceptable_aspect_ratios=(9 / 16, 4 / 5, 1.0, 16 / 9),
        aspect_ratio_tolerance=0.06,
        minimum_frame_rate=20.0,
        maximum_frame_rate=60.0,
        black_minimum_duration_seconds=0.5,
        black_pixel_threshold=0.10,
        black_picture_threshold=0.98,
        black_severity="should_fix",
        freeze_minimum_duration_seconds=2.0,
        freeze_noise_db=-60,
        freeze_severity="should_fix",
        silence_minimum_duration_seconds=2.0,
        silence_noise_db=-50,
        silence_severity="should_fix",
        missing_audio_severity="must_fix",
        loudness_target_lufs=-16.0,
        loudness_tolerance_lu=3.0,
        true_peak_max_dbfs=-1.0,
        audio_sample_peak_max_dbfs=-0.1,
    ),
    "brand_film": TechnicalThresholds(
        minimum_duration_seconds=5.0,
        maximum_duration_seconds=900.0,
        minimum_short_dimension_pixels=720,
        acceptable_aspect_ratios=(),
        aspect_ratio_tolerance=0.06,
        minimum_frame_rate=20.0,
        maximum_frame_rate=60.0,
        black_minimum_duration_seconds=1.0,
        black_pixel_threshold=0.10,
        black_picture_threshold=0.98,
        black_severity="can_accept",
        freeze_minimum_duration_seconds=3.0,
        freeze_noise_db=-60,
        freeze_severity="can_accept",
        silence_minimum_duration_seconds=5.0,
        silence_noise_db=-50,
        silence_severity="can_accept",
        missing_audio_severity="should_fix",
        loudness_target_lufs=-23.0,
        loudness_tolerance_lu=4.0,
        true_peak_max_dbfs=-1.0,
        audio_sample_peak_max_dbfs=-0.1,
    ),
    # These are the existing short-ad pilot thresholds, not YouTube delivery requirements.
    # Buyer requirements remain a separate, pinned Delivery QC profile.
    "youtube_ad": TechnicalThresholds(
        minimum_duration_seconds=3.0,
        maximum_duration_seconds=90.0,
        minimum_short_dimension_pixels=720,
        acceptable_aspect_ratios=(9 / 16, 4 / 5, 1.0, 16 / 9),
        aspect_ratio_tolerance=0.06,
        minimum_frame_rate=20.0,
        maximum_frame_rate=60.0,
        black_minimum_duration_seconds=0.5,
        black_pixel_threshold=0.10,
        black_picture_threshold=0.98,
        black_severity="should_fix",
        freeze_minimum_duration_seconds=2.0,
        freeze_noise_db=-60,
        freeze_severity="should_fix",
        silence_minimum_duration_seconds=2.0,
        silence_noise_db=-50,
        silence_severity="should_fix",
        missing_audio_severity="must_fix",
        loudness_target_lufs=-16.0,
        loudness_tolerance_lu=3.0,
        true_peak_max_dbfs=-1.0,
        audio_sample_peak_max_dbfs=-0.1,
    ),
}
