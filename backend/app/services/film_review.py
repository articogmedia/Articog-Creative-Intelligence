from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FilmScene, ReviewJob


def film_scene_content_hash(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _overlapping_chunks(scene_ids: Sequence[str], size: int = 10, overlap: int = 1) -> list[list[str]]:
    if size < 1 or overlap < 0 or overlap >= size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than the chunk.")
    if not scene_ids:
        return []
    step = size - overlap
    chunks = [list(scene_ids[start : start + size]) for start in range(0, len(scene_ids), step)]
    return chunks


def plan_film_passes(scenes: Sequence[FilmScene]) -> dict[str, Any]:
    ordered = sorted(scenes, key=lambda scene: (scene.story_order, scene.scene_id))
    scene_ids = [scene.scene_id for scene in ordered]
    changed_story = {
        scene.scene_id
        for scene in ordered
        if scene.story_pass_hash != scene.content_hash
    }
    story_chunks = [
        chunk
        for chunk in _overlapping_chunks(scene_ids)
        if changed_story.intersection(chunk)
    ]
    changed_shots = {
        scene.scene_id
        for scene in ordered
        if scene.shot_pass_hash != scene.content_hash
    }
    return {
        "story_chunks": story_chunks,
        "changed_story_scene_ids": sorted(changed_story),
        "shot_chunks": [
            chunk
            for chunk in _overlapping_chunks(scene_ids)
            if changed_shots.intersection(chunk)
        ],
        "changed_shot_scene_ids": sorted(changed_shots),
    }


def film_continuity_conflicts(scenes: Sequence[FilmScene]) -> list[dict[str, str]]:
    ordered = sorted(scenes, key=lambda scene: (scene.story_order, scene.scene_id))
    conflicts: list[dict[str, str]] = []
    for previous, current in zip(ordered, ordered[1:]):
        previous_end = previous.data_json.get("continuity_end", {})
        current_start = current.data_json.get("continuity_start", {})
        if not isinstance(previous_end, dict) or not isinstance(current_start, dict):
            continue
        for key in sorted(previous_end.keys() & current_start.keys()):
            if previous_end[key] != current_start[key]:
                conflicts.append(
                    {
                        "continuity_key": str(key),
                        "previous_scene_id": previous.scene_id,
                        "current_scene_id": current.scene_id,
                        "previous_end_state": str(previous_end[key]),
                        "current_start_state": str(current_start[key]),
                    }
                )
    return conflicts


def process_film_story_pass(session: Session, job: ReviewJob) -> list[dict[str, Any]]:
    scenes = session.scalars(
        select(FilmScene)
        .where(
            FilmScene.workspace_id == job.workspace_id,
            FilmScene.project_id == job.project_id,
        )
        .order_by(FilmScene.story_order, FilmScene.scene_id)
    ).all()
    if not scenes:
        return [
            {
                "check_id": "film_story_pass",
                "status": "incomplete",
                "message": "Not run: add a scene list and scene summaries.",
                "measured_values": {"scene_count": 0, "chunks": []},
                "error_code": "FILM_SCENES_UNAVAILABLE",
            },
            {
                "check_id": "film_scene_shot_pass",
                "status": "incomplete",
                "message": "Not run: original-frame scene and shot review requires scene evidence.",
                "measured_values": {"scene_count": 0},
                "error_code": "FILM_EVIDENCE_UNAVAILABLE",
            },
        ]

    plan = plan_film_passes(scenes)
    has_summaries = all(
        isinstance(scene.data_json.get("summary"), str)
        and bool(scene.data_json["summary"].strip())
        for scene in scenes
    )
    conflicts = film_continuity_conflicts(scenes)
    return [
        {
            "check_id": "film_story_pass",
            "status": "incomplete",
            "message": (
                "Scene summaries are indexed, but narrative setup/payoff review has not run; "
                "a director or writer must adjudicate narrative findings."
                if has_summaries
                else "Not run: every scene needs a written summary before narrative review."
            ),
            "measured_values": {
                "scene_count": len(scenes),
                "chunks": plan["story_chunks"],
                "changed_scene_ids": plan["changed_story_scene_ids"],
                "summary_count": sum(
                    isinstance(scene.data_json.get("summary"), str)
                    and bool(scene.data_json["summary"].strip())
                    for scene in scenes
                ),
                "continuity_conflict_count": len(conflicts),
                "score": None,
            },
            "error_code": (
                "FILM_STORY_PASS_NOT_RUN"
                if has_summaries
                else "FILM_SCENE_SUMMARIES_INCOMPLETE"
            ),
        },
        {
            "check_id": "film_scene_shot_pass",
            "status": "incomplete",
            "message": "Not run: original-frame scene and shot review requires a human or configured review pass.",
            "measured_values": {
                "scene_count": len(scenes),
                "chunks": plan["shot_chunks"],
                "changed_scene_ids": plan["changed_shot_scene_ids"],
                "score": None,
            },
            "error_code": "FILM_HIGH_DETAIL_PASS_NOT_RUN",
        },
    ]
