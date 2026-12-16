from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from math import floor
from pathlib import Path
from typing import Iterable


_WATCH_TIME_NAMES = {"watch_time", "avg_watch_time", "average_watch_time"}
_RETENTION_NAMES = {"retention", "retention_rate", "completion_rate"}


@dataclass(frozen=True)
class LearningRecord:
    creative_version_hash: str
    client_id: str
    platform_account: str
    goal: str
    observation_horizon: str
    spend: str
    audience: str
    metric_name: str
    value_json: dict[str, object]
    observed_at: datetime
    consent: bool = True


@dataclass(frozen=True)
class LearningReport:
    independent_outcomes: int
    prediction_available: bool
    markdown: str


def _metric_value(value_json: dict[str, object]) -> float | None:
    for key in ("actual", "value", "metric_value"):
        value = value_json.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _held_out_groups(records: list[LearningRecord]) -> set[tuple[str, str, str]]:
    groups = {
        (
            record.client_id,
            record.goal,
            record.observed_at.date().isoformat(),
        )
        for record in records
    }
    if len(groups) < 2:
        return set()
    ordered = sorted(
        groups,
        key=lambda group: sha256("|".join(group).encode("utf-8")).hexdigest(),
    )
    return set(ordered[-max(1, floor(len(ordered) * 0.2)):])


def _baseline_key(record: LearningRecord) -> tuple[str, int, str, str]:
    duration = record.value_json.get("duration_seconds")
    duration_bucket = int(float(duration) // 15) if isinstance(duration, (int, float)) else -1
    niche = str(record.value_json.get("niche") or record.audience).strip().casefold()
    return record.platform_account.casefold(), duration_bucket, niche, record.spend.casefold()


def _pr_auc(labels: list[bool], scores: list[float]) -> float | None:
    positives = sum(labels)
    if not labels or positives == 0:
        return None
    ranked = sorted(zip(scores, labels), key=lambda item: item[0], reverse=True)
    true_positives = 0
    precision_sum = 0.0
    for index, (_, positive) in enumerate(ranked, start=1):
        if positive:
            true_positives += 1
            precision_sum += true_positives / index
    return precision_sum / positives


def _evaluate_metric(
    records: list[LearningRecord],
    metric_names: set[str],
) -> tuple[int, float | None, float | None, float | None, list[tuple[float, float, int]]]:
    usable = [
        (record, _metric_value(record.value_json))
        for record in records
        if record.metric_name.casefold() in metric_names
    ]
    usable = [(record, value) for record, value in usable if value is not None]
    if len(usable) < 2:
        return len(usable), None, None, None, []
    metric_records = [record for record, _ in usable]
    held_out = _held_out_groups(metric_records)
    training = [
        (record, value)
        for record, value in usable
        if (
            record.client_id,
            record.goal,
            record.observed_at.date().isoformat(),
        ) not in held_out
    ]
    testing = [
        (record, value)
        for record, value in usable
        if (
            record.client_id,
            record.goal,
            record.observed_at.date().isoformat(),
        ) in held_out
    ]
    if not training or not testing:
        return len(usable), None, None, None, []

    global_mean = sum(value for _, value in training) / len(training)
    grouped: dict[tuple[str, int, str, str], list[float]] = defaultdict(list)
    positive_threshold = sorted(value for _, value in training)[len(training) // 2]
    positive_rates: dict[tuple[str, int, str, str], list[bool]] = defaultdict(list)
    for record, value in training:
        key = _baseline_key(record)
        grouped[key].append(value)
        positive_rates[key].append(value > positive_threshold)
    global_positive_rate = sum(value > positive_threshold for _, value in training) / len(training)
    predictions: list[tuple[float, float, int]] = []
    for record, actual in testing:
        key = _baseline_key(record)
        predicted = sum(grouped[key]) / len(grouped[key]) if key in grouped else global_mean
        predicted_positive_rate = (
            sum(positive_rates[key]) / len(positive_rates[key])
            if key in positive_rates
            else global_positive_rate
        )
        predictions.append((actual, predicted, int(predicted_positive_rate * 1000)))

    mae = sum(abs(actual - predicted) for actual, predicted, _ in predictions) / len(predictions)
    labels = [actual > positive_threshold for actual, _, _ in predictions]
    probabilities = [probability / 1000 for _, _, probability in predictions]
    pr_auc = _pr_auc(labels, probabilities)
    brier = (
        sum((probability - int(label)) ** 2 for probability, label in zip(probabilities, labels))
        / len(labels)
        if labels
        else None
    )
    return len(usable), mae, pr_auc, brier, predictions


def build_learning_report(
    records: Iterable[LearningRecord],
    *,
    minimum_independent_outcomes: int = 100,
) -> LearningReport:
    if minimum_independent_outcomes < 1:
        raise ValueError("minimum_independent_outcomes must be at least 1")
    consented = [record for record in records if record.consent]
    independent = {
        (record.client_id, record.creative_version_hash)
        for record in consented
    }
    count = len(independent)
    if count < minimum_independent_outcomes:
        return LearningReport(
            independent_outcomes=count,
            prediction_available=False,
            markdown=(
                "# Offline learning report\n\n"
                f"Independent consented creative outcomes: {count}.\n\n"
                f"Prediction unavailable: at least {minimum_independent_outcomes} "
                "independent consented outcomes are required.\n\n"
                "No forecast or rubric change was produced."
            ),
        )

    sections: list[str] = []
    spend_groups: dict[str, list[LearningRecord]] = defaultdict(list)
    for record in consented:
        spend_groups[record.spend.strip() or "unspecified"].append(record)
    for spend, group in sorted(spend_groups.items()):
        watch_count, watch_mae, _, _, watch_predictions = _evaluate_metric(group, _WATCH_TIME_NAMES)
        retention_count, retention_mae, pr_auc, brier, retention_predictions = _evaluate_metric(
            group,
            _RETENTION_NAMES,
        )
        reliability: dict[int, list[tuple[float, float]]] = defaultdict(list)
        if retention_predictions:
            for actual, _, probability_milli in retention_predictions:
                probability = probability_milli / 1000
                reliability[min(9, int(probability * 10))].append((probability, actual))
        reliability_rows = [
            f"| {bucket / 10:.1f}-{(bucket + 1) / 10:.1f} | {len(values)} | "
            f"{sum(item[0] for item in values) / len(values):.3f} | "
            f"{sum(item[1] for item in values) / len(values):.3f} |"
            for bucket, values in sorted(reliability.items())
        ]
        sections.extend(
            [
                f"## Spend stratum: {spend}",
                f"- Independent consented outcomes: {len({item.creative_version_hash for item in group})}",
                f"- Watch-time records: {watch_count}; held-out MAE: "
                f"{watch_mae if watch_mae is not None else 'unavailable'}",
                f"- Retention records: {retention_count}; held-out MAE: "
                f"{retention_mae if retention_mae is not None else 'unavailable'}",
                f"- Retention PR-AUC: {pr_auc if pr_auc is not None else 'unavailable'}",
                f"- Retention Brier score: {brier if brier is not None else 'unavailable'}",
                "- Retention label is above the training-split median; predicted values "
                "are grouped historical baselines, not a virality or success probability.",
                "| Predicted-retention bin | Held-out count | Mean predicted | Mean observed |",
                "|---|---:|---:|---:|",
                *(reliability_rows or ["| unavailable | 0 | unavailable | unavailable |"]),
                "",
            ]
        )

    has_held_out_metrics = any(
        _evaluate_metric(group, _WATCH_TIME_NAMES)[1] is not None
        or _evaluate_metric(group, _RETENTION_NAMES)[1] is not None
        for group in spend_groups.values()
    )
    markdown = (
        "# Offline learning report\n\n"
        f"Independent consented creative outcomes: {count}.\n\n"
        "Evaluation uses a deterministic held-out split grouped by client, campaign goal, "
        "and observation date. Baselines compare platform account, duration bucket, and niche; "
        "spend strata remain separate.\n\n"
        + "\n".join(sections)
        + "\n## Rubric weight suggestions\n\n"
        "No weight diff was generated: outcome rows do not contain a validated, attributable "
        "mapping from reviewer decisions to rubric criteria. A creative lead must review any "
        "future proposed diff; no weights are applied automatically.\n"
    )
    return LearningReport(count, has_held_out_metrics, markdown)


def write_learning_report(report: LearningReport, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(report.markdown, encoding="utf-8")
