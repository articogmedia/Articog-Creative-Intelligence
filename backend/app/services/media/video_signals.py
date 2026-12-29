from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import cv2
import numpy as np


MAX_ANALYZED_FRAMES = 100_000
FRAME_WIDTH = 64
FRAME_HEIGHT = 36
CLIPPED_LUMA_LOW = 2
CLIPPED_LUMA_HIGH = 253
CLIPPED_PIXEL_RATIO = 0.05
REPEATED_FRAME_MEAN_DELTA = 0.5
FLICKER_MEAN_LUMA_DELTA = 40.0
FLICKER_TRANSITIONS_PER_SECOND = 3


@dataclass(frozen=True)
class VideoSignalSummary:
    frame_rate: float
    frame_count: int
    exposure_intervals: list[dict[str, float | int | str]]
    repeated_frame_count: int
    repeated_frame_ratio: float
    repeated_frame_intervals: list[dict[str, float]]
    flicker_intervals: list[dict[str, float]]


class VideoSignalFailure(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def analyze_video_signals(video_path: Path) -> VideoSignalSummary:
    try:
        capture = cv2.VideoCapture(str(video_path))
    except (cv2.error, OSError, RuntimeError) as error:
        raise VideoSignalFailure(
            "VIDEO_SIGNAL_OPEN_FAILED",
            "OpenCV could not open the video for picture-signal checks.",
        ) from error

    try:
        if not capture.isOpened():
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_OPEN_FAILED",
                "OpenCV could not open the video for picture-signal checks.",
            )
        try:
            frame_rate = float(capture.get(cv2.CAP_PROP_FPS))
            declared_frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        except (cv2.error, OSError, RuntimeError) as error:
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_METADATA_UNAVAILABLE",
                "OpenCV could not read video frame-rate metadata.",
            ) from error
        if not math.isfinite(frame_rate) or frame_rate <= 0:
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_METADATA_UNAVAILABLE",
                "OpenCV did not report a positive frame rate.",
            )
        if declared_frame_count > MAX_ANALYZED_FRAMES:
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_FRAME_LIMIT",
                f"Picture-signal checks are limited to {MAX_ANALYZED_FRAMES} decoded frames.",
            )

        exposure_flags: list[tuple[int, str, float]] = []
        repeated_flags: list[bool] = []
        luma_deltas: list[float] = []
        previous_gray: np.ndarray | None = None
        frame_count = 0
        while True:
            try:
                success, frame = capture.read()
            except (cv2.error, OSError, RuntimeError) as error:
                raise VideoSignalFailure(
                    "VIDEO_SIGNAL_FRAME_READ_FAILED",
                    "OpenCV could not decode a frame for picture-signal checks.",
                ) from error
            if not success:
                break
            if frame_count >= MAX_ANALYZED_FRAMES:
                raise VideoSignalFailure(
                    "VIDEO_SIGNAL_FRAME_LIMIT",
                    f"Picture-signal checks are limited to {MAX_ANALYZED_FRAMES} decoded frames.",
                )
            try:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.resize(
                    gray,
                    (FRAME_WIDTH, FRAME_HEIGHT),
                    interpolation=cv2.INTER_AREA,
                )
            except cv2.error as error:
                raise VideoSignalFailure(
                    "VIDEO_SIGNAL_FRAME_PROCESSING_FAILED",
                    "OpenCV could not process a decoded frame for picture-signal checks.",
                ) from error

            pixel_count = gray.size
            black_ratio = float(np.count_nonzero(gray <= CLIPPED_LUMA_LOW)) / pixel_count
            white_ratio = float(np.count_nonzero(gray >= CLIPPED_LUMA_HIGH)) / pixel_count
            if black_ratio >= CLIPPED_PIXEL_RATIO:
                exposure_flags.append((frame_count, "shadow", black_ratio))
            if white_ratio >= CLIPPED_PIXEL_RATIO:
                exposure_flags.append((frame_count, "highlight", white_ratio))

            if previous_gray is not None:
                delta = float(cv2.absdiff(gray, previous_gray).mean())
                luma_deltas.append(delta)
                repeated_flags.append(delta <= REPEATED_FRAME_MEAN_DELTA)
            previous_gray = gray
            frame_count += 1
        if frame_count == 0:
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_NO_FRAMES",
                "OpenCV did not decode any frames for picture-signal checks.",
            )
        if declared_frame_count and abs(declared_frame_count - frame_count) > 1:
            raise VideoSignalFailure(
                "VIDEO_SIGNAL_FRAME_COUNT_MISMATCH",
                "OpenCV decoded a different number of frames than the video metadata reported.",
            )
    finally:
        capture.release()

    flicker_flags = _flicker_flags(luma_deltas, frame_rate)
    repeat_count = sum(repeated_flags)
    return VideoSignalSummary(
        frame_rate=frame_rate,
        frame_count=frame_count,
        exposure_intervals=_exposure_intervals(exposure_flags, frame_rate),
        repeated_frame_count=repeat_count,
        repeated_frame_ratio=round(repeat_count / max(frame_count - 1, 1), 6),
        repeated_frame_intervals=_boolean_intervals(repeated_flags, frame_rate, offset=1),
        flicker_intervals=_boolean_intervals(flicker_flags, frame_rate, offset=1),
    )


def _exposure_intervals(
    flags: list[tuple[int, str, float]],
    frame_rate: float,
) -> list[dict[str, float | int | str]]:
    intervals: list[dict[str, float | int | str]] = []
    for kind in ("shadow", "highlight"):
        kind_frames = [(index, ratio) for index, flag_kind, ratio in flags if flag_kind == kind]
        if not kind_frames:
            continue
        first_index, max_ratio = kind_frames[0]
        previous_index = first_index
        count = 1
        for index, ratio in kind_frames[1:]:
            if index != previous_index + 1:
                intervals.append(
                    {
                        "kind": kind,
                        "start_seconds": round(first_index / frame_rate, 3),
                        "end_seconds": round((previous_index + 1) / frame_rate, 3),
                        "max_clipped_pixel_ratio": round(max_ratio, 4),
                        "flagged_frame_count": count,
                    }
                )
                first_index = index
                max_ratio = ratio
                count = 0
            max_ratio = max(max_ratio, ratio)
            previous_index = index
            count += 1
        intervals.append(
            {
                "kind": kind,
                "start_seconds": round(first_index / frame_rate, 3),
                "end_seconds": round((previous_index + 1) / frame_rate, 3),
                "max_clipped_pixel_ratio": round(max_ratio, 4),
                "flagged_frame_count": count,
            }
        )
    return intervals


def _flicker_flags(deltas: list[float], frame_rate: float) -> list[bool]:
    transitions_per_window = max(1, round(frame_rate))
    high_delta = [delta >= FLICKER_MEAN_LUMA_DELTA for delta in deltas]
    flags = [False] * len(deltas)
    for index in range(len(deltas)):
        start = max(0, index - transitions_per_window + 1)
        if sum(high_delta[start : index + 1]) >= FLICKER_TRANSITIONS_PER_SECOND:
            flags[index] = True
    return flags


def _boolean_intervals(
    flags: list[bool],
    frame_rate: float,
    *,
    offset: int = 0,
) -> list[dict[str, float]]:
    intervals: list[dict[str, float]] = []
    first: int | None = None
    last: int | None = None
    for index, flag in enumerate(flags):
        frame_index = index + offset
        if flag:
            if first is None:
                first = frame_index
            last = frame_index
        elif first is not None and last is not None:
            intervals.append(
                {
                    "start_seconds": round(first / frame_rate, 3),
                    "end_seconds": round((last + 1) / frame_rate, 3),
                }
            )
            first = None
            last = None
    if first is not None and last is not None:
        intervals.append(
            {
                "start_seconds": round(first / frame_rate, 3),
                "end_seconds": round((last + 1) / frame_rate, 3),
            }
        )
    return intervals
