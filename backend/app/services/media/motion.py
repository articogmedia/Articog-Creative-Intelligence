from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Callable, Protocol, Sequence

import cv2
import numpy as np
from scenedetect import ContentDetector, detect


@dataclass(frozen=True)
class MotionCutRhythm:
    duration_seconds: float
    cut_timestamps: list[float]
    motion_per_second: list[float]
    hook_motion_score: float
    pacing_score: float
    cut_rate_per_minute: float
    motion_discontinuities: list[MotionDiscontinuity]


@dataclass(frozen=True)
class MotionDiscontinuity:
    frame_index_a: int
    frame_index_b: int
    diff: float
    baseline: float
    ratio: float


class _VideoCapture(Protocol):
    def get(self, property_id: int) -> float:
        ...

    def set(self, property_id: int, value: float) -> bool:
        ...

    def read(self) -> tuple[bool, np.ndarray]:
        ...

    def release(self) -> None:
        ...


class MotionCutRhythmFailure(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# Adapted from admin-selka/video-ad-scorer (MIT, Copyright (c) 2026 Alex Vence), commit 0e05dc2.
def measure_motion_cut_rhythm(
    video_path: Path,
    *,
    scene_detector: Callable[[Path], Sequence[tuple[object, object]]] | None = None,
    capture_factory: Callable[[str], _VideoCapture] | None = None,
) -> MotionCutRhythm:
    detector = scene_detector or _detect_cuts
    scenes = detector(video_path)
    if not scenes:
        raise MotionCutRhythmFailure(
            "CUT_DETECTION_FAILED",
            "PySceneDetect did not return any scene boundaries.",
        )

    cut_timestamps = [round(_timecode_seconds(scene[0]), 2) for scene in scenes]
    try:
        capture = (capture_factory or cv2.VideoCapture)(str(video_path))
    except (cv2.error, OSError, RuntimeError) as error:
        raise MotionCutRhythmFailure(
            "MOTION_VIDEO_UNREADABLE",
            "OpenCV could not open the video.",
        ) from error
    try:
        try:
            fps = float(capture.get(cv2.CAP_PROP_FPS))
            frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        except (cv2.error, OSError, RuntimeError) as error:
            raise MotionCutRhythmFailure(
                "MOTION_VIDEO_METADATA_UNAVAILABLE",
                "OpenCV could not read video metadata.",
            ) from error
        if not math.isfinite(fps) or fps <= 0 or frame_count <= 0:
            raise MotionCutRhythmFailure(
                "MOTION_VIDEO_METADATA_UNAVAILABLE",
                "OpenCV could not read a positive frame rate and frame count.",
            )

        duration = frame_count / fps
        step = max(1, int(fps))
        motion: list[float] = []
        previous: np.ndarray | None = None
        for frame_index in range(0, frame_count, step):
            try:
                position_ok = (
                    frame_index == 0
                    or capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
                )
            except (cv2.error, OSError, RuntimeError) as error:
                raise MotionCutRhythmFailure(
                    "MOTION_FRAME_POSITION_FAILED",
                    "OpenCV could not seek to a sampled video frame.",
                ) from error
            if not position_ok:
                raise MotionCutRhythmFailure(
                    "MOTION_FRAME_POSITION_FAILED",
                    "OpenCV could not seek to a sampled video frame.",
                )
            try:
                success, frame = capture.read()
            except (cv2.error, OSError, RuntimeError) as error:
                raise MotionCutRhythmFailure(
                    "MOTION_FRAME_READ_FAILED",
                    "OpenCV could not read a sampled video frame.",
                ) from error
            if not success:
                raise MotionCutRhythmFailure(
                    "MOTION_FRAME_READ_FAILED",
                    "OpenCV could not read a sampled video frame.",
                )
            try:
                gray = cv2.GaussianBlur(
                    cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY),
                    (21, 21),
                    0,
                )
            except cv2.error as error:
                raise MotionCutRhythmFailure(
                    "MOTION_FRAME_PROCESSING_FAILED",
                    "OpenCV could not process a sampled video frame.",
                ) from error

            score = 0.0
            if previous is not None:
                moved = cv2.threshold(
                    cv2.absdiff(previous, gray),
                    25,
                    255,
                    cv2.THRESH_BINARY,
                )[1]
                score = min(round(float(np.sum(moved)) / 10000, 2), 100.0)
            motion.append(score)
            previous = gray
    finally:
        capture.release()

    hook_motion_score = float(np.mean(motion[:3])) if motion else 0.0
    cut_rate_per_minute = len(cut_timestamps) / duration * 60
    pacing_score = max(
        min(cut_rate_per_minute * 3.33, 100),
        float(np.mean(motion)) if motion else 0,
    )
    motion_diffs = [
        abs(current - previous)
        for previous, current in zip(motion, motion[1:])
    ]
    discontinuities = detect_motion_discontinuities(motion_diffs)
    return MotionCutRhythm(
        duration_seconds=round(duration, 2),
        cut_timestamps=cut_timestamps,
        motion_per_second=motion,
        hook_motion_score=round(hook_motion_score, 1),
        pacing_score=round(pacing_score, 1),
        cut_rate_per_minute=round(cut_rate_per_minute, 2),
        motion_discontinuities=discontinuities,
    )


def detect_motion_discontinuities(
    diffs: Sequence[float],
    *,
    multiplier: float = 3.0,
) -> list[MotionDiscontinuity]:
    """Adapted from ContinuityGuard's Apache-2.0 physics heuristic.

    Source: RudrenduPaul/ContinuityGuard at
    a433f9fa766d319e4d3ad144801d05d52ad51e79, src/score/physics.ts.
    This is a local motion-discontinuity proxy for human review, not a
    physics validator.
    """
    if not diffs:
        return []
    sorted_diffs = sorted(diffs)
    midpoint = len(sorted_diffs) // 2
    baseline = (
        (sorted_diffs[midpoint - 1] + sorted_diffs[midpoint]) / 2
        if len(sorted_diffs) % 2 == 0
        else sorted_diffs[midpoint]
    )
    found: list[MotionDiscontinuity] = []
    for index, diff in enumerate(diffs):
        if baseline == 0:
            if diff > 0:
                found.append(
                    MotionDiscontinuity(index, index + 1, diff, baseline, -1.0)
                )
            continue
        ratio = diff / baseline
        if ratio > multiplier:
            found.append(
                MotionDiscontinuity(index, index + 1, diff, baseline, ratio)
            )
    return found


def _detect_cuts(video_path: Path) -> Sequence[tuple[object, object]]:
    try:
        return detect(str(video_path), ContentDetector(threshold=20.0))
    except ImportError as error:
        raise MotionCutRhythmFailure(
            "PYSCENEDETECT_UNAVAILABLE",
            "PySceneDetect is not installed.",
        ) from error
    except (cv2.error, OSError, RuntimeError, ValueError) as error:
        raise MotionCutRhythmFailure(
            "CUT_DETECTION_FAILED",
            "PySceneDetect could not detect cut boundaries.",
        ) from error


def _timecode_seconds(timecode: object) -> float:
    seconds_value = getattr(timecode, "seconds", None)
    if seconds_value is not None:
        seconds = float(seconds_value)
    else:
        get_seconds = getattr(timecode, "get_seconds", None)
        if not callable(get_seconds):
            raise MotionCutRhythmFailure(
                "CUT_TIMECODE_UNSUPPORTED",
                "PySceneDetect returned an unsupported timecode.",
            )
        seconds = float(get_seconds())
    if not math.isfinite(seconds):
        raise MotionCutRhythmFailure(
            "CUT_TIMECODE_UNSUPPORTED",
            "PySceneDetect returned a non-finite timecode.",
        )
    return seconds
