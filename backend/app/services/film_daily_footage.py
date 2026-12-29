from __future__ import annotations

from typing import Any

from app.schemas.reviews import (
    FilmTakeCheck,
    FilmTakeDifference,
    FilmTakeRead,
    FilmTakeVisualReviewRead,
    TechnicalCheckStatus,
)

_FIELDS = ("props", "hair", "costume", "eye_line", "screen_direction", "dialogue")
_VISUAL_FIELDS = {"props", "hair", "costume", "eye_line", "screen_direction"}


def _normalized_value(field: str, value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        normalized = sorted(item.strip().casefold() for item in value if isinstance(item, str) and item.strip())
        return ", ".join(normalized) if normalized else None
    if isinstance(value, str) and value.strip():
        return value.strip().casefold()
    return None


def compare_film_takes(
    scene_id: str,
    ledger: dict[str, Any],
    takes: list[FilmTakeRead],
    visual_reviews: list[FilmTakeVisualReviewRead] | None = None,
) -> tuple[list[FilmTakeDifference], list[FilmTakeCheck]]:
    ordered = sorted(takes, key=lambda take: (take.take_number, str(take.asset_id)))
    differences: list[FilmTakeDifference] = []
    checks: list[FilmTakeCheck] = []

    action_state = ledger.get("action_state", {})
    if not isinstance(action_state, dict):
        action_state = {}
    ledger_values: dict[str, Any] = {
        "props": ledger.get("props"),
        "hair": action_state.get("hair"),
        "costume": ledger.get("costume"),
        "eye_line": action_state.get("eye_line"),
        "screen_direction": ledger.get("screen_direction"),
        "dialogue": action_state.get("dialogue"),
    }

    comparisons: list[tuple[int | None, dict[str, Any], FilmTakeRead]] = []
    for take in ordered:
        comparisons.append((None, ledger_values, take))
    for previous, current in zip(ordered, ordered[1:]):
        comparisons.append((previous.take_number, previous.observations.model_dump(), current))

    reviews_by_pair = {
        (review.previous_take_number, review.take_number): review
        for review in visual_reviews or []
    }

    for previous_take_number, previous_values, current in comparisons:
        current_values = current.observations.model_dump()
        take_number = current.take_number
        review = reviews_by_pair.get((previous_take_number, take_number))
        reviewed_fields = (
            {assessment.field: assessment for assessment in review.assessments}
            if review is not None
            else {}
        )
        for field in _FIELDS:
            visual_assessment = reviewed_fields.get(field)
            if field in _VISUAL_FIELDS and visual_assessment is not None:
                details = (
                    f" Reviewer note: {visual_assessment.note}"
                    if visual_assessment.note
                    else ""
                )
                checks.append(
                    FilmTakeCheck(
                        field=field,
                        status=TechnicalCheckStatus.COMPLETE,
                        message=(
                            f"Human visual review recorded as "
                            f"{visual_assessment.decision} by "
                            f"{review.reviewer_name}."
                            f"{details}"
                        ),
                    )
                )
                continue
            expected = _normalized_value(field, previous_values.get(field))
            actual = _normalized_value(field, current_values.get(field))
            if expected is None or actual is None:
                checks.append(
                    FilmTakeCheck(
                        field=field,
                        status=TechnicalCheckStatus.INCOMPLETE,
                        message=f"Scene {scene_id}: {field.replace('_', ' ').title()} comparison is incomplete because one or both observations are missing.",
                    )
                )
                continue
            needs_visual_review = field in _VISUAL_FIELDS
            if expected == actual:
                checks.append(
                    FilmTakeCheck(
                        field=field,
                        status=(
                            TechnicalCheckStatus.INCOMPLETE
                            if needs_visual_review
                            else TechnicalCheckStatus.COMPLETE
                        ),
                        message=(
                            f"Scene {scene_id}: text notes match; visual continuity is not verified."
                            if needs_visual_review
                            else f"Scene {scene_id}: supplied dialogue notes match."
                        ),
                    )
                )
                continue
            differences.append(
                FilmTakeDifference(
                    field=field,
                    previous_take_number=previous_take_number,
                    take_number=take_number,
                    previous_value=expected,
                    current_value=actual,
                    status=(
                        TechnicalCheckStatus.INCOMPLETE
                        if needs_visual_review
                        else TechnicalCheckStatus.COMPLETE
                    ),
                    needs_visual_review=needs_visual_review,
                    decision="discuss",
                )
            )
            if needs_visual_review:
                checks.append(
                    FilmTakeCheck(
                        field=field,
                        status=TechnicalCheckStatus.INCOMPLETE,
                        message=f"Scene {scene_id}: a text difference was found; visual judgment remains incomplete until provider-backed review.",
                    )
                )

    if not ordered:
        checks.append(
            FilmTakeCheck(
                field="props",
                status=TechnicalCheckStatus.INCOMPLETE,
                message="No takes are available for comparison.",
            )
        )
    return differences, checks
