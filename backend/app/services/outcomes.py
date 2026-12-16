from __future__ import annotations

import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import json
import math
from pathlib import Path


OUTCOME_CSV_FIELDS = (
    "creative_version_hash",
    "platform_account",
    "goal",
    "metric_definition",
    "observation_horizon",
    "spend",
    "audience",
    "placements",
    "consent",
    "client_id",
    "media_hash",
    "version",
    "metric_name",
    "metric_value",
)


@dataclass(frozen=True)
class OutcomeCsvRow:
    creative_version_hash: str
    platform_account: str
    goal: str
    metric_definition: str
    observation_horizon: str
    spend: str
    audience: str
    placements: str
    consent: bool
    client_id: str
    media_hash: str
    version: int
    metric_name: str
    metric_value: dict[str, object]


def hash_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def creative_version_hash(media_hash: str, version: int) -> str:
    return sha256(f"{media_hash}:{version}".encode("utf-8")).hexdigest()


def parse_outcome_csv(
    csv_text: str,
    *,
    expected_client_id: str,
    expected_media_hash: str,
    expected_version: int,
    consent_granted: bool,
    project_goal: str | None = None,
    audience: str | None = None,
    placements: str | None = None,
    platform_account: str | None = None,
    observation_horizon: str | None = None,
) -> list[OutcomeCsvRow]:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if reader.fieldnames is None:
        raise ValueError("The CSV header is missing.")
    fieldnames = tuple(reader.fieldnames)
    if fieldnames != OUTCOME_CSV_FIELDS:
        return _parse_platform_export(
            reader,
            expected_client_id=expected_client_id,
            expected_media_hash=expected_media_hash,
            expected_version=expected_version,
            consent_granted=consent_granted,
            project_goal=project_goal,
            audience=audience,
            placements=placements,
            platform_account=platform_account,
            observation_horizon=observation_horizon,
        )

    rows: list[OutcomeCsvRow] = []
    for line_number, raw in enumerate(reader, start=2):
        if None in raw or any(value is None for value in raw.values()):
            raise ValueError(f"CSV row {line_number} has an invalid column count.")
        if not any(value.strip() for value in raw.values()):
            continue
        try:
            version = int(raw["version"])
        except ValueError as error:
            raise ValueError(f"CSV row {line_number} has an invalid version.") from error
        consent = raw["consent"].strip().lower()
        if consent not in {"true", "false"}:
            raise ValueError(f"CSV row {line_number} has an invalid consent value.")
        if consent != "true" or not consent_granted:
            raise ValueError("Every imported outcome requires consent.")
        if raw["client_id"].strip() != expected_client_id:
            raise ValueError(f"CSV row {line_number} has an unexpected client_id.")
        if raw["media_hash"].strip().lower() != expected_media_hash:
            raise ValueError(f"CSV row {line_number} does not match the selected media.")
        if version != expected_version:
            raise ValueError(f"CSV row {line_number} does not match the selected version.")
        expected_creative_hash = creative_version_hash(expected_media_hash, version)
        if raw["creative_version_hash"].strip().lower() != expected_creative_hash:
            raise ValueError(
                f"CSV row {line_number} does not match the exact creative version."
            )

        text_fields = (
            "platform_account",
            "goal",
            "metric_definition",
            "observation_horizon",
            "spend",
            "audience",
            "placements",
            "metric_name",
        )
        for field in text_fields:
            if not raw[field].strip():
                raise ValueError(f"CSV row {line_number} is missing {field}.")

        try:
            metric_value = json.loads(raw["metric_value"])
        except json.JSONDecodeError as error:
            raise ValueError(
                f"CSV row {line_number} has invalid metric_value JSON."
            ) from error
        if isinstance(metric_value, dict):
            value_json = metric_value
        else:
            value_json = {"value": metric_value}
        if "status" not in value_json and value_json.get("value") is None:
            value_json = {
                "status": "missing_metric",
                "reason": "null value in source CSV",
            }

        rows.append(
            OutcomeCsvRow(
                creative_version_hash=expected_creative_hash,
                platform_account=raw["platform_account"].strip(),
                goal=raw["goal"].strip(),
                metric_definition=raw["metric_definition"].strip(),
                observation_horizon=raw["observation_horizon"].strip(),
                spend=raw["spend"].strip(),
                audience=raw["audience"].strip(),
                placements=raw["placements"].strip(),
                consent=True,
                client_id=expected_client_id,
                media_hash=expected_media_hash,
                version=version,
                metric_name=raw["metric_name"].strip(),
                metric_value=value_json,
            )
        )
    if not rows:
        raise ValueError("The CSV contains no outcome rows.")
    return rows


_PLATFORM_METRICS: dict[str, dict[str, tuple[str, ...]]] = {
    "Meta Ads": {
        "impressions": ("impressions",),
        "reach": ("reach",),
        "spend": ("amountspentusd", "amountspent"),
        "link_clicks": ("linkclicks",),
        "thruplays": ("thruplays",),
        "video_3s_views": ("3secondvideoplays", "3secondvideoviews"),
        "video_25_percent_views": ("videoplaysat25", "videoplaysat25percent"),
        "video_50_percent_views": ("videoplaysat50", "videoplaysat50percent"),
        "video_75_percent_views": ("videoplaysat75", "videoplaysat75percent"),
        "video_95_percent_views": ("videoplaysat95", "videoplaysat95percent"),
        "video_100_percent_views": ("videoplaysat100", "videoplaysat100percent"),
    },
    "YouTube Studio": {
        "views": ("views",),
        "watch_time_hours": ("watchtimehours",),
        "average_view_duration": ("averageviewduration",),
        "impressions": ("impressions",),
        "impression_ctr_percent": (
            "impressionsclickthroughrate",
            "impressionsclickthroughratepercent",
        ),
        "subscribers_gained": ("subscribersgained",),
        "average_percentage_viewed": (
            "averagepercentageviewed",
            "averagepercentageviewedpercent",
        ),
    },
}


def _normalized_header(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def _parse_platform_export(
    reader: csv.DictReader,
    *,
    expected_client_id: str,
    expected_media_hash: str,
    expected_version: int,
    consent_granted: bool,
    project_goal: str | None,
    audience: str | None,
    placements: str | None,
    platform_account: str | None,
    observation_horizon: str | None,
) -> list[OutcomeCsvRow]:
    if not consent_granted:
        raise ValueError("Every imported outcome requires consent.")

    fieldnames = reader.fieldnames or []
    normalized_columns = {
        _normalized_header(column): column for column in fieldnames
    }
    detected_platforms = [
        platform
        for platform, metric_columns in _PLATFORM_METRICS.items()
        if any(
            alias in normalized_columns
            for aliases in metric_columns.values()
            for alias in aliases
            if alias != "impressions"
        )
    ]
    if len(detected_platforms) != 1:
        raise ValueError(
            "CSV headers must identify one supported Meta Ads or YouTube Studio export."
        )

    platform = detected_platforms[0]
    metrics = _PLATFORM_METRICS[platform]
    resolved_columns = {
        metric: next(
            (normalized_columns[alias] for alias in aliases if alias in normalized_columns),
            None,
        )
        for metric, aliases in metrics.items()
    }
    account_column = next(
        (
            normalized_columns[alias]
            for alias in ("accountname", "account", "channelname", "channel")
            if alias in normalized_columns
        ),
        None,
    )
    start_column = next(
        (
            normalized_columns[alias]
            for alias in ("reportingstarts", "startdate", "date")
            if alias in normalized_columns
        ),
        None,
    )
    end_column = next(
        (
            normalized_columns[alias]
            for alias in ("reportingends", "enddate")
            if alias in normalized_columns
        ),
        None,
    )

    rows: list[OutcomeCsvRow] = []
    for line_number, raw in enumerate(reader, start=2):
        if None in raw:
            raise ValueError(f"CSV row {line_number} has an invalid column count.")
        if not any(value and value.strip() for value in raw.values()):
            continue
        row_account = (raw.get(account_column) or "").strip() if account_column else ""
        account = row_account or (platform_account or "").strip()
        if not account:
            raise ValueError(
                f"CSV row {line_number} is missing the platform account; provide it with the import."
            )
        row_horizon = (observation_horizon or "").strip()
        if not row_horizon and start_column:
            start = (raw.get(start_column) or "").strip()
            end = (raw.get(end_column) or "").strip() if end_column else ""
            if start and end:
                row_horizon = f"{start} to {end}"
            elif start:
                row_horizon = start
        if not row_horizon:
            row_horizon = "not reported by export"

        spend_column = resolved_columns.get("spend")
        raw_spend = (raw.get(spend_column) or "").strip() if spend_column else ""
        for metric_name, source_column in resolved_columns.items():
            raw_value = (raw.get(source_column) or "").strip() if source_column else ""
            if source_column is None:
                metric_value: dict[str, object] = {
                    "status": "missing_metric",
                    "reason": "column absent from source CSV",
                }
            elif not raw_value or raw_value in {"-", "--", "—"}:
                metric_value = {
                    "status": "missing_metric",
                    "reason": "blank value in source CSV",
                }
            else:
                parsed_value = _parse_export_metric(
                    metric_name,
                    raw_value,
                    source_column,
                )
                if parsed_value is None:
                    metric_value = {
                        "status": "missing_metric",
                        "reason": "value format is not supported; original value was not interpreted",
                        "source_value": raw_value,
                    }
                else:
                    value, unit = parsed_value
                    metric_value = {
                        "value": value,
                        "unit": unit,
                        "source_value": raw_value,
                    }
            rows.append(
                OutcomeCsvRow(
                    creative_version_hash=creative_version_hash(
                        expected_media_hash, expected_version
                    ),
                    platform_account=account,
                    goal=(project_goal or "").strip() or "not reported by export",
                    metric_definition=(
                        f"{platform} export column: {source_column}"
                        if source_column
                        else f"{platform} export column unavailable: {metric_name}"
                    ),
                    observation_horizon=row_horizon,
                    spend=raw_spend or "not reported by export",
                    audience=(audience or "").strip() or "not reported by export",
                    placements=(placements or "").strip() or "not reported by export",
                    consent=True,
                    client_id=expected_client_id,
                    media_hash=expected_media_hash,
                    version=expected_version,
                    metric_name=metric_name,
                    metric_value=metric_value,
                )
            )
    if not rows:
        raise ValueError("The CSV contains no outcome rows.")
    return rows


def _parse_export_metric(
    metric_name: str,
    raw_value: str,
    source_column: str,
) -> tuple[float, str] | None:
    if metric_name == "average_view_duration":
        parts = raw_value.split(":")
        if len(parts) not in {2, 3}:
            return None
        try:
            seconds = sum(
                float(part) * (60 ** (len(parts) - index - 1))
                for index, part in enumerate(parts)
            )
        except ValueError:
            return None
        return seconds, "seconds"

    numeric = raw_value.replace(",", "").replace("$", "").replace("%", "").strip()
    try:
        value = float(numeric)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    unit = "percent" if "%" in raw_value else "count"
    if metric_name == "watch_time_hours":
        unit = "hours"
    elif metric_name in {"impression_ctr_percent", "average_percentage_viewed"}:
        unit = "percent"
    elif metric_name == "spend":
        unit = (
            "USD"
            if "usd" in source_column.casefold()
            else "currency not specified in source"
        )
    return value, unit
