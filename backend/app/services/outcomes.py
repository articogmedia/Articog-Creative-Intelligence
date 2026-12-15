from __future__ import annotations

import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import json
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
) -> list[OutcomeCsvRow]:
    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames is None:
        raise ValueError("The CSV header is missing.")
    fieldnames = tuple(reader.fieldnames)
    if fieldnames != OUTCOME_CSV_FIELDS:
        raise ValueError(
            "The CSV columns must exactly match the outcome record fields."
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
