from __future__ import annotations

import re
from typing import Any


def final_annotation(annotation: dict[str, Any]) -> dict[str, Any]:
    adjudicated = annotation.get("adjudicated")
    if isinstance(adjudicated, dict):
        return adjudicated
    return annotation


def _finding_intervals(finding: dict[str, Any]) -> list[tuple[float, float]]:
    intervals: list[tuple[float, float]] = []
    for evidence in finding.get("evidence", []):
        start = evidence.get("start_seconds")
        end = evidence.get("end_seconds")
        if (
            isinstance(start, (int, float))
            and not isinstance(start, bool)
            and isinstance(end, (int, float))
            and not isinstance(end, bool)
            and end >= start
        ):
            intervals.append((float(start), float(end)))
    start = finding.get("start_seconds")
    end = finding.get("end_seconds")
    if (
        not intervals
        and isinstance(start, (int, float))
        and not isinstance(start, bool)
        and isinstance(end, (int, float))
        and not isinstance(end, bool)
        and end >= start
    ):
        intervals.append((float(start), float(end)))
    return intervals


def _normalized_category(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().casefold()).strip("_")


def categories_compatible(finding: dict[str, Any], annotation: dict[str, Any]) -> bool:
    annotation_category = _normalized_category(final_annotation(annotation).get("category", ""))
    finding_category = _normalized_category(finding.get("category", ""))
    if annotation_category in {"", "any", "all"}:
        return True
    if annotation_category == finding_category:
        return True
    finding_code = _normalized_category(finding.get("code", ""))
    return (
        finding_code == annotation_category
        or finding_code.startswith(f"{annotation_category}_")
        or annotation_category.startswith(f"{finding_category}_")
    )


def _overlaps_annotation(
    finding: dict[str, Any],
    annotation: dict[str, Any],
    tolerance_seconds: float,
) -> bool:
    if not categories_compatible(finding, annotation):
        return False
    annotation_label = final_annotation(annotation)
    start = annotation.get("start_ms")
    end = annotation.get("end_ms")
    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
        return False
    annotation_start = float(start) / 1000
    annotation_end = float(end) / 1000
    return any(
        finding_start <= annotation_end + tolerance_seconds
        and finding_end >= annotation_start - tolerance_seconds
        for finding_start, finding_end in _finding_intervals(finding)
    )


def match_findings_to_annotations(
    findings: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
    tolerance_seconds: float = 2.0,
) -> dict[int, int]:
    edges = {
        finding_index: [
            annotation_index
            for annotation_index, annotation in enumerate(annotations)
            if _overlaps_annotation(finding, annotation, tolerance_seconds)
        ]
        for finding_index, finding in enumerate(findings)
    }
    annotation_to_finding: dict[int, int] = {}

    def assign(finding_index: int, visited: set[int]) -> bool:
        for annotation_index in edges[finding_index]:
            if annotation_index in visited:
                continue
            visited.add(annotation_index)
            previous = annotation_to_finding.get(annotation_index)
            if previous is None or assign(previous, visited):
                annotation_to_finding[annotation_index] = finding_index
                return True
        return False

    for finding_index in range(len(findings)):
        assign(finding_index, set())
    return {
        finding_index: annotation_index
        for annotation_index, finding_index in annotation_to_finding.items()
    }


def score_findings(
    findings: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
    tolerance_seconds: float = 2.0,
) -> dict[str, int | float]:
    matches = match_findings_to_annotations(findings, annotations, tolerance_seconds)
    annotation_by_finding = {
        finding_index: final_annotation(annotations[annotation_index])
        for finding_index, annotation_index in matches.items()
    }
    must_fix_annotations = sum(
        final_annotation(annotation).get("severity") == "must_fix"
        for annotation in annotations
    )
    predicted_blockers = [
        index for index, finding in enumerate(findings)
        if finding.get("severity") == "must_fix"
    ]
    matched_blockers = sum(
        finding.get("severity") == "must_fix"
        and annotation_by_finding.get(index, {}).get("severity") == "must_fix"
        for index, finding in enumerate(findings)
    )
    recalled_must_fixes = sum(
        annotation.get("severity") == "must_fix"
        and any(
            finding.get("severity") == "must_fix"
            and annotation_by_finding.get(index) is annotation
            for index, finding in enumerate(findings)
        )
        for annotation in map(final_annotation, annotations)
    )

    false_alarms = sum(index not in matches for index in range(len(findings)))
    timestamp_total = 0
    timestamp_inside = 0
    for finding_index, finding in enumerate(findings):
        evidence = finding.get("evidence", [])
        if not evidence:
            timestamp_total += 1
            continue
        matched_annotation = (
            annotations[matches[finding_index]]
            if finding_index in matches
            else None
        )
        for item in evidence:
            timestamp_total += 2
            if matched_annotation is None or not categories_compatible(finding, matched_annotation):
                continue
            label = final_annotation(matched_annotation)
            start = label.get("start_ms", matched_annotation.get("start_ms"))
            end = label.get("end_ms", matched_annotation.get("end_ms"))
            if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
                continue
            lower = float(start) / 1000 - tolerance_seconds
            upper = float(end) / 1000 + tolerance_seconds
            for timestamp in (item.get("start_seconds"), item.get("end_seconds")):
                if isinstance(timestamp, (int, float)) and lower <= timestamp <= upper:
                    timestamp_inside += 1

    return {
        "must_fix_recalled": int(recalled_must_fixes),
        "must_fix_annotations": int(must_fix_annotations),
        "blockers_matched": int(matched_blockers),
        "blockers_predicted": len(predicted_blockers),
        "false_alarms": int(false_alarms),
        "finding_count": len(findings),
        "timestamps_inside": int(timestamp_inside),
        "timestamps_total": int(timestamp_total),
        "matched_findings": len(matches),
        "annotation_count": len(annotations),
    }


def inter_annotator_agreement(annotations: list[dict[str, Any]]) -> dict[str, int | float | None]:
    paired = 0
    agreed = 0
    for annotation in annotations:
        labels = annotation.get("annotator_labels", [])
        if len(labels) != 2:
            continue
        paired += 1
        first, second = labels
        agreed += (
            _normalized_category(first.get("category"))
            == _normalized_category(second.get("category"))
            and first.get("severity") == second.get("severity")
        )
    return {
        "paired_annotations": paired,
        "agreements": agreed,
        "agreement_percent": (agreed / paired * 100) if paired else None,
    }


def findings_agreement(
    first_run: list[dict[str, Any]],
    second_run: list[dict[str, Any]],
    tolerance_seconds: float,
) -> float:
    edges = {
        first_index: [
            second_index
            for second_index, second in enumerate(second_run)
            if first.get("severity") == second.get("severity")
            and _findings_overlap(first, second, tolerance_seconds)
        ]
        for first_index, first in enumerate(first_run)
    }
    second_to_first: dict[int, int] = {}

    def assign(first_index: int, visited: set[int]) -> bool:
        for second_index in edges[first_index]:
            if second_index in visited:
                continue
            visited.add(second_index)
            previous = second_to_first.get(second_index)
            if previous is None or assign(previous, visited):
                second_to_first[second_index] = first_index
                return True
        return False

    for first_index in range(len(first_run)):
        assign(first_index, set())
    denominator = max(len(first_run), len(second_run))
    if denominator == 0:
        return 1.0
    return len(second_to_first) / denominator


def _findings_overlap(
    first: dict[str, Any],
    second: dict[str, Any],
    tolerance_seconds: float,
) -> bool:
    if _normalized_category(first.get("category")) != _normalized_category(second.get("category")):
        if not (
            _normalized_category(first.get("code"))
            == _normalized_category(second.get("code"))
        ):
            return False
    first_intervals = _finding_intervals(first)
    second_intervals = _finding_intervals(second)
    return any(
        first_start <= second_end + tolerance_seconds
        and first_end >= second_start - tolerance_seconds
        for first_start, first_end in first_intervals
        for second_start, second_end in second_intervals
    )
