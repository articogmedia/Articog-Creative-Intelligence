from dataclasses import dataclass
import math
from pathlib import Path
from typing import Callable, Sequence


@dataclass(frozen=True)
class SceneFramePlan:
    scene_count: int
    timestamps_seconds: list[float]


def select_scene_frame_times(
    video_path: Path,
    duration_seconds: float,
    *,
    max_frames: int = 8,
    scene_detector: Callable[[Path], Sequence[tuple[object, object]]] | None = None,
) -> SceneFramePlan:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0 or max_frames < 1:
        raise ValueError("A positive video duration and frame limit are required.")

    detector = scene_detector or _detect_scenes
    scenes = detector(video_path)
    if not scenes:
        raise RuntimeError("PySceneDetect returned no scene boundaries.")

    scene_midpoints: list[float] = []
    for start, end in scenes:
        start_seconds = _timecode_seconds(start)
        end_seconds = _timecode_seconds(end)
        midpoint = min(duration_seconds - 0.001, max(0.0, (start_seconds + end_seconds) / 2))
        if end_seconds <= start_seconds or midpoint < 0:
            continue
        scene_midpoints.append(midpoint)
    if not scene_midpoints:
        raise RuntimeError("PySceneDetect returned invalid scene boundaries.")

    if len(scene_midpoints) > max_frames:
        indexes = [
            min(
                len(scene_midpoints) - 1,
                int((index + 0.5) * len(scene_midpoints) / max_frames),
            )
            for index in range(max_frames)
        ]
        scene_midpoints = [scene_midpoints[index] for index in indexes]

    return SceneFramePlan(
        scene_count=len(scenes),
        timestamps_seconds=scene_midpoints,
    )


def _detect_scenes(video_path: Path) -> Sequence[tuple[object, object]]:
    try:
        from scenedetect import ContentDetector, detect
    except ImportError as error:
        raise RuntimeError("PySceneDetect is not installed.") from error
    return detect(str(video_path), ContentDetector(threshold=27.0))


def _timecode_seconds(timecode: object) -> float:
    get_seconds = getattr(timecode, "get_seconds", None)
    if not callable(get_seconds):
        raise RuntimeError("PySceneDetect returned an unsupported timecode.")
    seconds = float(get_seconds())
    if not math.isfinite(seconds):
        raise RuntimeError("PySceneDetect returned a non-finite scene boundary.")
    return seconds
