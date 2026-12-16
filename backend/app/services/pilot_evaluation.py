from __future__ import annotations

import asyncio
import csv
import json
import logging
import math
import mimetypes
import os
from pathlib import Path
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Asset, Project, ReviewJob
from app.schemas.reviews import AssetCategory, VideoType
from app.services.ai.costs import (
    ReviewJobCostTracker,
    estimate_review_cost,
    reset_cost_tracker,
    set_cost_tracker,
)
from app.services.ai.full_video_review import (
    _FULL_VIDEO_PROMPT_VERSION,
    run_full_video_assessments,
)
from app.services.ai.visual_review import (
    _VISUAL_PROMPT_VERSION,
    VisualReviewReference,
    load_approved_script,
    run_visual_review,
)
from app.services.media.checks import run_technical_checks, serialize_check_results
from app.services.pilot_metrics import (
    categories_compatible,
    final_annotation,
    findings_agreement,
    inter_annotator_agreement,
    score_findings,
)
from app.services.rubrics import get_rubric_profile

logger = logging.getLogger("articog.pilot_evaluation")
_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$"
_PASS_MARKS = {
    "must_fix_recall": (0.70, ">=", "70%"),
    "blocker_precision": (0.80, ">=", "80%"),
    "false_alarms_per_30_seconds": (3.0, "<=", "3 per 30 seconds"),
    "timestamps_within_tolerance": (0.90, ">=", "90%"),
    "editor_actionable_notes": (0.50, ">=", "50%"),
}
_SECRET_PATTERNS = (
    re.compile(r"(?i)\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|token)\s*[:=]\s*"
        r"(['\"]?)[^\s,;'\"]+"
    ),
)
_REFERENCE_CATEGORIES = {category.value for category in AssetCategory}


class PilotEvaluationError(ValueError):
    pass


class PilotLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=80)
    severity: Literal["must_fix", "should_fix", "can_accept"]
    description: str = Field(min_length=1, max_length=2000)


class PilotAnnotation(PilotLabel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    annotator_ids: list[str] = Field(min_length=1, max_length=2)
    annotator_labels: list[dict[str, Any]] = Field(default_factory=list, max_length=2)
    adjudicated: PilotLabel | None = None

    @model_validator(mode="after")
    def validate_annotators(self) -> "PilotAnnotation":
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms must be greater than or equal to start_ms")
        if len(set(self.annotator_ids)) != len(self.annotator_ids):
            raise ValueError("annotator_ids must be unique")
        if self.annotator_labels:
            if len(self.annotator_ids) != 2 or len(self.annotator_labels) != 2:
                raise ValueError("annotator_labels requires exactly two annotator_ids and labels")
            label_ids = [label.get("annotator_id") for label in self.annotator_labels]
            if set(label_ids) != set(self.annotator_ids) or len(set(label_ids)) != 2:
                raise ValueError("annotator_labels must contain one label for each annotator_id")
            for label in self.annotator_labels:
                PilotLabel.model_validate(
                    {
                        "category": label.get("category"),
                        "severity": label.get("severity"),
                        "description": label.get("description"),
                    }
                )
        return self


class PilotReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=2048)
    category: str = "other_supporting_materials"

    @model_validator(mode="before")
    @classmethod
    def accept_reference_path(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"path": value}
        return value

    @model_validator(mode="after")
    def validate_category(self) -> "PilotReference":
        if (
            self.category not in _REFERENCE_CATEGORIES
            or self.category == AssetCategory.MAIN_VIDEO.value
        ):
            raise ValueError("category must be a supported asset category")
        return self


class PostedMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str | None = Field(default=None, min_length=1, max_length=100)
    skip_rate: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    avg_watch_time: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    shares: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_a_metric(self) -> "PostedMetrics":
        if all(value is None for value in (self.skip_rate, self.avg_watch_time, self.shares)):
            raise ValueError("posted_metrics must include at least one metric")
        return self


class AccountDurationBaseline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=1, max_length=100)
    min_duration_seconds: float = Field(ge=0, allow_inf_nan=False)
    max_duration_seconds: float = Field(gt=0, allow_inf_nan=False)
    skip_rate: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    avg_watch_time: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    shares: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_duration_range(self) -> "AccountDurationBaseline":
        if self.max_duration_seconds < self.min_duration_seconds:
            raise ValueError("max_duration_seconds must be >= min_duration_seconds")
        if all(value is None for value in (self.skip_rate, self.avg_watch_time, self.shares)):
            raise ValueError("a baseline must include at least one metric")
        return self


class PilotVideo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_ID_PATTERN)
    path: str = Field(min_length=1, max_length=2048)
    video_type: VideoType
    objective: str = Field(min_length=1, max_length=500)
    placement: str = Field(min_length=1, max_length=240)
    duration_seconds: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["posted_ad", "brand_film", "ai_made"]
    language: str | None = Field(default=None, min_length=1, max_length=120)
    approved_script: str | None = Field(default=None, min_length=1, max_length=2048)
    references: list[PilotReference] = Field(default_factory=list, max_length=30)
    posted_metrics: PostedMetrics | None = None
    annotations: list[PilotAnnotation] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def validate_annotation_durations(self) -> "PilotVideo":
        maximum_ms = self.duration_seconds * 1000
        if any(annotation.end_ms > maximum_ms for annotation in self.annotations):
            raise ValueError("annotation end_ms cannot exceed duration_seconds")
        if self.posted_metrics is not None and self.source != "posted_ad":
            raise ValueError("posted_metrics is only valid when source is posted_ad")
        return self


class PilotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    videos: list[PilotVideo] = Field(min_length=1, max_length=500)
    account_baselines: list[AccountDurationBaseline] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_video_ids(self) -> "PilotManifest":
        ids = [video.id for video in self.videos]
        if len(set(ids)) != len(ids):
            raise ValueError("video ids must be unique")
        return self


@dataclass(frozen=True)
class ResolvedReference:
    path: Path
    category: str


@dataclass(frozen=True)
class ResolvedPilotVideo:
    manifest: PilotVideo
    path: Path
    approved_script: Path | None
    references: tuple[ResolvedReference, ...]


def load_pilot_manifest(manifest_path: Path) -> tuple[PilotManifest, list[ResolvedPilotVideo]]:
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PilotEvaluationError("Pilot manifest file was not found.") from error
    except (OSError, UnicodeError) as error:
        raise PilotEvaluationError("Pilot manifest could not be read as UTF-8 JSON.") from error
    except json.JSONDecodeError as error:
        raise PilotEvaluationError(
            f"Pilot manifest is invalid JSON at line {error.lineno}, column {error.colno}."
        ) from error
    try:
        manifest = PilotManifest.model_validate(raw)
    except ValidationError as error:
        details = [
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors(include_url=False, include_input=False)
        ]
        raise PilotEvaluationError("Invalid pilot manifest:\n- " + "\n- ".join(details)) from error

    base = manifest_path.resolve().parent
    resolved: list[ResolvedPilotVideo] = []
    for index, video in enumerate(manifest.videos):
        video_path = _resolve_input_path(video.path, base, f"videos[{index}].path")
        script_path = (
            _resolve_input_path(
                video.approved_script,
                base,
                f"videos[{index}].approved_script",
            )
            if video.approved_script
            else None
        )
        references = tuple(
            ResolvedReference(
                path=_resolve_input_path(
                    reference.path,
                    base,
                    f"videos[{index}].references[{reference_index}].path",
                ),
                category=reference.category,
            )
            for reference_index, reference in enumerate(video.references)
        )
        resolved.append(
            ResolvedPilotVideo(
                manifest=video,
                path=video_path,
                approved_script=script_path,
                references=references,
            )
        )
    return manifest, resolved


def _resolve_input_path(raw_path: str, base: Path, field_name: str) -> Path:
    input_path = Path(raw_path)
    resolved = input_path.resolve() if input_path.is_absolute() else (base / input_path).resolve()
    if not resolved.is_file():
        raise PilotEvaluationError(f"{field_name}: referenced file does not exist or is not a file.")
    return resolved


def evaluate_pilot(
    manifest_path: Path,
    *,
    runs: int,
    output_dir: Path,
    tolerance_seconds: float = 2.0,
    dry_run: bool = False,
    feedback_path: Path | None = None,
    pipeline_runner: Callable[[ResolvedPilotVideo, int, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if runs < 1:
        raise PilotEvaluationError("--runs must be at least 1")
    if not math.isfinite(tolerance_seconds) or tolerance_seconds < 0:
        raise PilotEvaluationError("--tolerance-seconds must be a finite value >= 0")
    manifest, videos = load_pilot_manifest(manifest_path)
    try:
        estimates = [
            estimate_review_cost(video.manifest.duration_seconds)
            for video in videos
        ]
    except ValueError as error:
        raise PilotEvaluationError(str(error)) from error
    settings = get_settings()

    if dry_run:
        estimate_rows = [
            {
                "video_id": video.manifest.id,
                "video_type": video.manifest.video_type,
                "duration_seconds": video.manifest.duration_seconds,
                "estimated_cost_usd_per_run": estimate.estimated_cost_micros / 1_000_000,
                "estimated_duration_seconds": estimate.estimated_duration_seconds,
            }
            for video, estimate in zip(videos, estimates, strict=True)
        ]
        return _sanitize_output(
            {
                "mode": "dry-run",
                "model_id": settings.ai_model_label,
                "runs": runs,
                "video_count": len(videos),
                "planned_run_count": runs * len(videos),
                "planned_stages": [
                    "technical_checks",
                    "visual_review",
                    "full_video_assessments",
                ],
                "tolerance_seconds": tolerance_seconds,
                "videos": estimate_rows,
                "total_estimated_duration_seconds": (
                    sum(item["estimated_duration_seconds"] for item in estimate_rows) * runs
                ),
                "total_estimated_cost_usd": (
                    sum(item["estimated_cost_usd_per_run"] for item in estimate_rows) * runs
                ),
                "model_calls_made": False,
                "output_written": False,
            }
        )

    feedback = _read_feedback(feedback_path) if feedback_path else {}
    runner = pipeline_runner or _run_video_pipeline
    run_records: list[dict[str, Any]] = []
    by_video: dict[str, list[dict[str, Any]]] = {}
    rubric_versions: dict[str, int | None] = {}
    for video in videos:
        rubric_version = get_rubric_profile(video.manifest.video_type).version
        rubric_versions[video.manifest.id] = rubric_version
        video_runs: list[dict[str, Any]] = []
        by_video[video.manifest.id] = video_runs
        for run_number in range(1, runs + 1):
            started = time.perf_counter()
            try:
                result = runner(video, run_number, rubric_version)
                run_status = (
                    "complete"
                    if result.get("checks")
                    and all(check.get("status") == "complete" for check in result["checks"])
                    else "incomplete"
                )
                record = {
                    "video_id": video.manifest.id,
                    "run_number": run_number,
                    "run_status": run_status,
                    "model_id": result.get("model_id", settings.ai_model_label),
                    "prompt_versions": result.get(
                        "prompt_versions",
                        {
                            "visual": _VISUAL_PROMPT_VERSION,
                            "full_video": _FULL_VIDEO_PROMPT_VERSION,
                        },
                    ),
                    "rubric_version": result.get("rubric_version", rubric_version),
                    "cost_micros": result.get("cost_micros"),
                    "cost_currency": result.get("cost_currency", "USD"),
                    "latency_ms": result.get(
                        "latency_ms",
                        round((time.perf_counter() - started) * 1000),
                    ),
                    "checks": result.get("checks", []),
                    "ai_usage": result.get("ai_usage", []),
                    "raw_findings": _assign_finding_ids(
                        video.manifest.id,
                        run_number,
                        result.get("raw_findings", []),
                    ),
                    "failure_type": None,
                }
            except Exception as error:
                logger.exception(
                    "Pilot pipeline failed for video %s run %d.",
                    video.manifest.id,
                    run_number,
                )
                record = {
                    "video_id": video.manifest.id,
                    "run_number": run_number,
                    "run_status": "failed",
                    "model_id": settings.ai_model_label,
                    "prompt_versions": {
                        "visual": _VISUAL_PROMPT_VERSION,
                        "full_video": _FULL_VIDEO_PROMPT_VERSION,
                    },
                    "rubric_version": rubric_version,
                    "cost_micros": None,
                    "cost_currency": "USD",
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "checks": [],
                    "ai_usage": [],
                    "raw_findings": [],
                    "failure_type": type(error).__name__,
                }
            safe_record = _sanitize_output(record)
            video_runs.append(safe_record)
            run_records.append(safe_record)

    feedback_ids = {
        finding["finding_id"]
        for run in run_records
        for finding in run["raw_findings"]
    }
    unknown_feedback_ids = sorted(set(feedback) - feedback_ids)

    summary = _build_summary(
        manifest,
        by_video,
        runs,
        tolerance_seconds,
        feedback,
        rubric_versions,
        len(unknown_feedback_ids),
    )
    output = {
        "format_version": 1,
        "model_id": settings.ai_model_label,
        "requested_runs_per_video": runs,
        "tolerance_seconds": tolerance_seconds,
        "summary": summary,
        "runs": run_records,
    }
    safe_output = _sanitize_output(output)
    _write_results(output_dir, safe_output)
    return {
        "mode": "evaluation",
        "output_dir": str(output_dir),
        "runs_recorded": len(run_records),
        "complete_runs": sum(item["run_status"] == "complete" for item in run_records),
        "incomplete_runs": sum(item["run_status"] == "incomplete" for item in run_records),
        "failed_runs": sum(item["run_status"] == "failed" for item in run_records),
        "files": ["pilot_results.csv", "summary.md", "runs.json"],
    }


def compare_pilot_providers(
    manifest_path: Path,
    *,
    runs: int,
    output_dir: Path,
    tolerance_seconds: float = 2.0,
    feedback_path: Path | None = None,
) -> dict[str, Any]:
    from app.core.config import get_settings

    comparisons: dict[str, dict[str, Any]] = {}
    prior_provider = os.environ.get("AI_PROVIDER")
    try:
        for provider in ("gemini", "local"):
            os.environ["AI_PROVIDER"] = provider
            get_settings.cache_clear()
            result = evaluate_pilot(
                manifest_path,
                runs=runs,
                output_dir=output_dir / provider,
                tolerance_seconds=tolerance_seconds,
                feedback_path=feedback_path,
            )
            detail_file = output_dir / provider / "runs.json"
            summary_document = json.loads(detail_file.read_text(encoding="utf-8"))
            summary = summary_document["summary"]
            marks = summary["pass_marks"]
            latency_cost = summary["cost_latency"]
            comparisons[provider] = {
                "model_id": get_settings().ai_model_label,
                "must_fix_recall": marks["must_fix_recall"]["value"],
                "false_alarms_per_30_seconds": marks[
                    "false_alarms_per_30_seconds"
                ]["value"],
                "latency_ms_average": latency_cost["latency_ms_average"],
                "known_cost_usd_total": latency_cost["known_cost_usd_total"],
                "cost_unknown_runs": latency_cost["cost_unknown_runs"],
            }
    finally:
        if prior_provider is None:
            os.environ.pop("AI_PROVIDER", None)
        else:
            os.environ["AI_PROVIDER"] = prior_provider
        get_settings.cache_clear()

    table = [
        "| Provider | Recall | False alarms / 30s | Avg latency (ms) | Known cost (USD) | Unknown-cost runs |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for provider, values in comparisons.items():
        table.append(
            f"| {provider} ({values['model_id']}) | {values['must_fix_recall']} | "
            f"{values['false_alarms_per_30_seconds']} | {values['latency_ms_average']} | "
            f"{values['known_cost_usd_total']} | {values['cost_unknown_runs']} |"
        )
    report = {
        "mode": "provider_comparison",
        "providers": comparisons,
        "model_calls_made": True,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "provider_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "provider_comparison.md").write_text(
        "# AI provider comparison\n\n"
        "The same manifest was evaluated separately with Gemini and the configured local endpoint. "
        "Incomplete runs do not count as passing metrics.\n\n"
        + "\n".join(table)
        + "\n",
        encoding="utf-8",
    )
    return report


def _run_video_pipeline(
    video: ResolvedPilotVideo,
    run_number: int,
    rubric_version: int,
) -> dict[str, Any]:
    del run_number
    started = time.perf_counter()
    settings = get_settings()
    estimate = estimate_review_cost(video.manifest.duration_seconds)
    workspace_id = f"pilot-{uuid4()}"
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with factory() as session:
            project, asset, job = _create_ephemeral_job(
                session,
                video,
                workspace_id,
                rubric_version,
                estimate.cost_limit_micros,
            )
            tracker = ReviewJobCostTracker(session, job, estimate.cost_limit_micros)
            token = set_cost_tracker(tracker)
            try:
                technical = run_technical_checks(
                    video.path,
                    video.manifest.video_type,
                    on_stage=lambda _stage, _progress: None,
                )
                checks = serialize_check_results(technical.checks)
                findings = [
                    _technical_finding(item)
                    for item in technical.findings
                ]
                metadata = technical.metadata
                metadata_check = next(
                    (check for check in technical.checks if check.check_id == "metadata"),
                    None,
                )
                if (
                    metadata_check is None
                    or metadata_check.status != "complete"
                    or not isinstance(metadata.get("duration_seconds"), (int, float))
                ):
                    message = "AI checks were not run because video metadata is incomplete."
                    checks.extend(
                        _incomplete_result(check_id, message)
                        for check_id in (
                            "visual_review",
                            "creative_effectiveness",
                            "order_of_events",
                            "speech_lip_sync",
                            "speech_transcription",
                            "attention_risk",
                        )
                    )
                else:
                    references = _visual_references(video)
                    measured_duration = float(metadata["duration_seconds"])
                    visual = asyncio.run(
                        run_visual_review(
                            video.path,
                            measured_duration,
                            project,
                            references=references,
                        )
                    )
                    checks.extend(visual.as_check_results())
                    findings.extend(
                        _model_finding(finding, "visual")
                        for finding in visual.findings
                    )
                    approved_script, script_error_code = load_approved_script(
                        references,
                        settings,
                    )
                    full_video = asyncio.run(
                        run_full_video_assessments(
                            video.path,
                            measured_duration,
                            project,
                            approved_script,
                            script_error_code,
                            rubric_version=rubric_version,
                            cache_session=session,
                            workspace_id=workspace_id,
                        )
                    )
                    checks.extend(full_video.as_check_results())
                    checks.append(full_video.creative_effectiveness.as_check_result())
                    findings.extend(
                        _model_finding(finding, "review")
                        for finding in full_video.reviewers.findings
                    )

                session.refresh(job)
                return {
                    "model_id": settings.ai_model_label,
                    "prompt_versions": {
                        "visual": _VISUAL_PROMPT_VERSION,
                        "full_video": _FULL_VIDEO_PROMPT_VERSION,
                    },
                    "rubric_version": rubric_version,
                    "cost_micros": (
                        None
                        if tracker.failure_code == "COST_METERING_UNAVAILABLE"
                        else job.cost_micros
                    ),
                    "cost_currency": job.cost_currency or "USD",
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "checks": checks,
                    "ai_usage": job.ai_usage_json or [],
                    "raw_findings": findings,
                }
            finally:
                reset_cost_tracker(token)
    finally:
        engine.dispose()


def _create_ephemeral_job(
    session: Session,
    video: ResolvedPilotVideo,
    workspace_id: str,
    rubric_version: int,
    cost_limit_micros: int,
) -> tuple[Project, Asset, ReviewJob]:
    project_id = str(uuid4())
    asset_id = str(uuid4())
    project = Project(
        id=project_id,
        workspace_id=workspace_id,
        idempotency_key=str(uuid4()),
        name="Pilot evaluation",
        video_type=video.manifest.video_type,
        objective=video.manifest.objective,
        audience="Pilot evaluation",
        platform_placement=video.manifest.placement,
        territory="",
        language=video.manifest.language or "Unknown",
        production_stage="pilot_evaluation",
        creative_brief=video.manifest.objective,
    )
    media_type = mimetypes.guess_type(video.path.name)[0] or "application/octet-stream"
    asset = Asset(
        id=asset_id,
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=str(uuid4()),
        category=AssetCategory.MAIN_VIDEO.value,
        original_filename=video.path.name,
        storage_key=str(video.path),
        media_type=media_type,
        size_bytes=video.path.stat().st_size,
        version=1,
        validated=True,
    )
    job = ReviewJob(
        id=str(uuid4()),
        workspace_id=workspace_id,
        project_id=project_id,
        main_asset_id=asset_id,
        idempotency_key=str(uuid4()),
        rubric_version=rubric_version,
        cost_micros=0,
        cost_currency="USD",
        cost_limit_micros=cost_limit_micros,
        check_results_json=[],
        ai_usage_json=[],
    )
    session.add_all((project, asset, job))
    session.commit()
    return project, asset, job


def _visual_references(video: ResolvedPilotVideo) -> list[VisualReviewReference]:
    references = [
        VisualReviewReference(
            asset_id=str(uuid4()),
            category=reference.category,
            filename=reference.path.name,
            path=reference.path,
        )
        for reference in video.references
    ]
    if video.approved_script is not None:
        references.append(
            VisualReviewReference(
                asset_id=str(uuid4()),
                category=AssetCategory.APPROVED_SCRIPT.value,
                filename=video.approved_script.name,
                path=video.approved_script,
            )
        )
    return references


def _technical_finding(finding: Any) -> dict[str, Any]:
    return {
        "finding_id": "",
        "category": "technical",
        "code": finding.code,
        "severity": finding.severity.value,
        "title": finding.title,
        "description": finding.description,
        "suggested_fix": finding.suggested_fix,
        "confidence": 1.0,
        "evidence": [
            {
                "start_seconds": finding.start_seconds,
                "end_seconds": finding.end_seconds,
                "evidence_class": "A",
                "quote_or_observation": finding.measured_evidence,
            }
        ],
    }


def _model_finding(finding: Any, category: str) -> dict[str, Any]:
    result = finding.model_dump(mode="json")
    result["finding_id"] = ""
    code = str(result.get("code", "")).upper()
    result["category"] = next(
        (
            specific_category
            for prefix, specific_category in (
                ("ORDER_OF_EVENTS_", "order_of_events"),
                ("SPEECH_LIPSYNC_", "speech_lip_sync"),
                ("SPEECH_TRANSCRIPTION_", "speech_transcription"),
                ("VISUAL_", "visual"),
            )
            if code.startswith(prefix)
        ),
        category,
    )
    return result


def _incomplete_result(check_id: str, message: str) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": "incomplete",
        "message": message,
        "measured_values": {},
        "error_code": "VIDEO_METADATA_INCOMPLETE",
    }


def _assign_finding_ids(video_id: str, run_number: int, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for index, finding in enumerate(findings, start=1):
        result.append(
            {
                **finding,
                "finding_id": f"{video_id}-r{run_number}-f{index}",
            }
        )
    return result


def _read_feedback(path: Path) -> dict[str, bool]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames or not {"finding_id", "actionable"}.issubset(reader.fieldnames):
                raise PilotEvaluationError(
                    "Reviewer feedback CSV must include finding_id and actionable columns."
                )
            feedback: dict[str, bool] = {}
            for row_number, row in enumerate(reader, start=2):
                finding_id = (row.get("finding_id") or "").strip()
                raw_actionable = (row.get("actionable") or "").strip().casefold()
                if not finding_id and not raw_actionable:
                    continue
                if not finding_id:
                    raise PilotEvaluationError(
                        f"Reviewer feedback CSV row {row_number} has no finding_id."
                    )
                if raw_actionable in {"true", "yes", "1"}:
                    actionable = True
                elif raw_actionable in {"false", "no", "0"}:
                    actionable = False
                else:
                    raise PilotEvaluationError(
                        f"Reviewer feedback CSV row {row_number} actionable must be yes/no or true/false."
                    )
                if finding_id in feedback:
                    raise PilotEvaluationError(
                        f"Reviewer feedback contains duplicate finding_id on row {row_number}."
                    )
                feedback[finding_id] = actionable
            return feedback
    except FileNotFoundError as error:
        raise PilotEvaluationError("Reviewer feedback CSV was not found.") from error
    except (OSError, UnicodeError, csv.Error) as error:
        raise PilotEvaluationError("Reviewer feedback CSV could not be read.") from error


def _build_summary(
    manifest: PilotManifest,
    by_video: dict[str, list[dict[str, Any]]],
    requested_runs: int,
    tolerance_seconds: float,
    feedback: dict[str, bool],
    rubric_versions: dict[str, int | None],
    unmatched_feedback_count: int,
) -> dict[str, Any]:
    all_runs = [run for runs in by_video.values() for run in runs]
    complete_runs = [run for run in all_runs if run["run_status"] == "complete"]
    every_run_complete = len(complete_runs) == len(all_runs) and bool(all_runs)
    counts_by_video: dict[str, dict[str, int | float]] = {}
    overall_counts: dict[str, int | float] = {}
    per_category_counts: dict[str, dict[str, int | float]] = {}
    per_language_counts: dict[str, dict[str, int | float]] = {}
    complete_duration = 0.0
    for video in manifest.videos:
        video_runs = by_video[video.id]
        video_annotations = [annotation.model_dump(mode="json") for annotation in video.annotations]
        video_counts: dict[str, int | float] = {}
        for run in video_runs:
            if run["run_status"] != "complete":
                continue
            run_findings = run["raw_findings"]
            run_counts = score_findings(run_findings, video_annotations, tolerance_seconds)
            _add_counts(video_counts, run_counts)
            _add_counts(overall_counts, run_counts)
            complete_duration += video.duration_seconds

            category_names = {
                str(final_annotation(annotation).get("category", "")).strip()
                for annotation in video_annotations
            } | {
                str(finding.get("category", "")).strip()
                for finding in run_findings
            }
            for category in category_names:
                category_annotations = [
                    annotation for annotation in video_annotations
                    if str(final_annotation(annotation).get("category", "")).strip() == category
                ]
                category_findings = [
                    finding for finding in run_findings
                    if (
                        any(
                            categories_compatible(finding, annotation)
                            for annotation in category_annotations
                        )
                        if category_annotations
                        else str(finding.get("category", "")).strip() == category
                    )
                ]
                _add_counts(
                    per_category_counts.setdefault(category, {}),
                    score_findings(category_findings, category_annotations, tolerance_seconds),
                )
            language = video.language or "not provided"
            _add_counts(
                per_language_counts.setdefault(language, {}),
                run_counts,
            )
        counts_by_video[video.id] = video_counts

    metric_results = _metric_results(
        overall_counts,
        complete_duration,
        every_run_complete,
    )
    per_category = {
        category: _metric_results(counts, complete_duration, every_run_complete)
        for category, counts in sorted(per_category_counts.items())
    }
    language_duration: dict[str, float] = {}
    for video in manifest.videos:
        if video.language is None:
            language = "not provided"
        else:
            language = video.language
        language_duration[language] = language_duration.get(language, 0) + (
            video.duration_seconds
            * sum(run["run_status"] == "complete" for run in by_video[video.id])
        )
    per_language = {
        language: _metric_results(
            counts,
            language_duration.get(language, 0),
            every_run_complete,
        )
        for language, counts in sorted(per_language_counts.items())
    }

    agreement_values: list[float] = []
    for video in manifest.videos:
        complete_video_runs = [
            run for run in by_video[video.id]
            if run["run_status"] == "complete"
        ]
        for first_index in range(len(complete_video_runs)):
            for second_index in range(first_index + 1, len(complete_video_runs)):
                agreement_values.append(
                    findings_agreement(
                        complete_video_runs[first_index]["raw_findings"],
                        complete_video_runs[second_index]["raw_findings"],
                        tolerance_seconds,
                    )
                )
    inter_annotator = inter_annotator_agreement(
        [
            annotation.model_dump(mode="json")
            for video in manifest.videos
            for annotation in video.annotations
        ]
    )
    actionable_ids = {
        finding["finding_id"]
        for run in complete_runs
        for finding in run["raw_findings"]
        if finding["finding_id"] in feedback
    }
    actionable_true = sum(feedback[finding_id] for finding_id in actionable_ids)
    actionable_total = len(actionable_ids)
    metric_results["editor_actionable_notes"] = _threshold_result(
        actionable_true,
        actionable_total,
        _PASS_MARKS["editor_actionable_notes"],
        every_run_complete,
    )

    coverage = {
        "requested_runs": requested_runs * len(manifest.videos),
        "complete_runs": len(complete_runs),
        "incomplete_runs": sum(run["run_status"] == "incomplete" for run in all_runs),
        "failed_runs": sum(run["run_status"] == "failed" for run in all_runs),
        "complete_checks": sum(
            check.get("status") == "complete"
            for run in all_runs
            for check in run.get("checks", [])
        ),
        "incomplete_checks": sum(
            check.get("status") != "complete"
            for run in all_runs
            for check in run.get("checks", [])
        ),
        "check_count": sum(
            len(run.get("checks", []))
            for run in all_runs
        ),
        "complete_run_percent": (
            len(complete_runs) / len(all_runs) * 100 if all_runs else None
        ),
    }
    for video in manifest.videos:
        check_results = [
            check
            for run in by_video[video.id]
            for check in run.get("checks", [])
        ]
        video_runs = by_video[video.id]
        video_known_costs = [
            run["cost_micros"]
            for run in video_runs
            if isinstance(run.get("cost_micros"), int)
        ]
        counts = counts_by_video[video.id]
        counts["duration_seconds"] = video.duration_seconds
        counts["rubric_version"] = rubric_versions.get(video.id) or 0
        counts["cost_micros_total"] = sum(video_known_costs)
        counts["cost_unknown_runs"] = sum(
            run.get("cost_micros") is None for run in video_runs
        )
        counts["latency_ms_total"] = sum(run.get("latency_ms", 0) for run in video_runs)
        counts["latency_ms_average"] = (
            counts["latency_ms_total"] / len(video_runs) if video_runs else 0
        )
        counts["incomplete_checks"] = sum(
            check.get("status") != "complete" for check in check_results
        )
        counts["complete_checks"] = sum(
            check.get("status") == "complete" for check in check_results
        )
        counts["check_count"] = len(check_results)
        counts["posted_comparison"] = _posted_comparison(video, manifest.account_baselines)

    known_costs = [
        run["cost_micros"]
        for run in all_runs
        if isinstance(run.get("cost_micros"), int)
    ]
    agreement = {
        "pair_count": len(agreement_values),
        "agreement_percent": (
            sum(agreement_values) / len(agreement_values) * 100
            if agreement_values
            else None
        ),
        "status": "MEASURED" if agreement_values else "NOT ENOUGH DATA",
        "note": "Finding-set agreement is scored only for complete runs.",
    }
    return {
        "pass_marks": metric_results,
        "per_category": per_category,
        "per_language": per_language,
        "run_to_run_agreement": agreement,
        "inter_annotator_agreement": {
            **inter_annotator,
            "status": (
                "MEASURED"
                if inter_annotator["agreement_percent"] is not None
                else "NOT ENOUGH DATA"
            ),
        },
        "coverage": coverage,
        "cost_latency": {
            "known_cost_micros_total": sum(known_costs),
            "known_cost_usd_total": sum(known_costs) / 1_000_000,
            "cost_unknown_runs": sum(run.get("cost_micros") is None for run in all_runs),
            "latency_ms_total": sum(run.get("latency_ms", 0) for run in all_runs),
            "latency_ms_average": (
                sum(run.get("latency_ms", 0) for run in all_runs) / len(all_runs)
                if all_runs
                else 0
            ),
            "per_video": counts_by_video,
        },
        "actionable_feedback": {
            "actionable": actionable_true,
            "rated_findings": actionable_total,
            "unrated_findings": max(
                0,
                sum(len(run["raw_findings"]) for run in complete_runs) - actionable_total,
            ),
            "unmatched_feedback_ids": unmatched_feedback_count,
        },
        "posted_metric_comparisons": {
            video.id: _posted_comparison(video, manifest.account_baselines)
            for video in manifest.videos
            if video.posted_metrics is not None
        },
    }


def _add_counts(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            target[key] = target.get(key, 0) + value


def _metric_results(
    counts: dict[str, int | float],
    duration_seconds: float,
    all_runs_complete: bool,
) -> dict[str, Any]:
    recall = _ratio(counts.get("must_fix_recalled", 0), counts.get("must_fix_annotations", 0))
    precision = _ratio(counts.get("blockers_matched", 0), counts.get("blockers_predicted", 0))
    false_alarm_rate = (
        float(counts.get("false_alarms", 0)) / duration_seconds * 30
        if duration_seconds > 0
        else None
    )
    timestamp_rate = _ratio(counts.get("timestamps_inside", 0), counts.get("timestamps_total", 0))
    results: dict[str, Any] = {}
    for name, value, numerator, denominator in (
        ("must_fix_recall", recall, counts.get("must_fix_recalled", 0), counts.get("must_fix_annotations", 0)),
        ("blocker_precision", precision, counts.get("blockers_matched", 0), counts.get("blockers_predicted", 0)),
        ("false_alarms_per_30_seconds", false_alarm_rate, counts.get("false_alarms", 0), duration_seconds),
        ("timestamps_within_tolerance", timestamp_rate, counts.get("timestamps_inside", 0), counts.get("timestamps_total", 0)),
    ):
        results[name] = _threshold_result(
            numerator,
            denominator,
            _PASS_MARKS[name],
            all_runs_complete,
            value=value,
        )
    return results


def _ratio(numerator: int | float, denominator: int | float) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def _threshold_result(
    numerator: int | float,
    denominator: int | float,
    mark: tuple[float, str, str],
    all_runs_complete: bool,
    *,
    value: float | None = None,
) -> dict[str, Any]:
    threshold, operator, mark_label = mark
    if value is None:
        value = _ratio(numerator, denominator)
    if value is None or not all_runs_complete:
        status = "NOT ENOUGH DATA"
    elif operator == ">=":
        status = "PASS" if value >= threshold else "FAIL"
    else:
        status = "PASS" if value <= threshold else "FAIL"
    return {
        "value": value,
        "status": status,
        "pass_mark": mark_label,
        "numerator": numerator,
        "denominator": denominator,
        "note": (
            "At least one run was incomplete; incomplete results are excluded and cannot pass."
            if not all_runs_complete
            else None
        ),
    }


def _posted_comparison(
    video: PilotVideo,
    baselines: list[AccountDurationBaseline],
) -> dict[str, Any] | None:
    metrics = video.posted_metrics
    if metrics is None:
        return None
    baseline = next(
        (
            item
            for item in baselines
            if metrics.account_id == item.account_id
            and item.min_duration_seconds <= video.duration_seconds <= item.max_duration_seconds
        ),
        None,
    )
    if baseline is None:
        return {
            "classification": "exploratory_not_release_gate",
            "status": "NO MATCHING ACCOUNT/DURATION BASELINE",
            "account_id": metrics.account_id,
            "duration_seconds": video.duration_seconds,
        }
    comparisons: dict[str, Any] = {}
    for field in ("skip_rate", "avg_watch_time", "shares"):
        observed = getattr(metrics, field)
        baseline_value = getattr(baseline, field)
        if observed is None or baseline_value is None:
            continue
        comparisons[field] = {
            "observed": observed,
            "baseline": baseline_value,
            "difference": observed - baseline_value,
            "percent_difference": (
                (observed - baseline_value) / baseline_value * 100
                if baseline_value != 0
                else None
            ),
        }
    return {
        "classification": "exploratory_not_release_gate",
        "status": "COMPARED",
        "account_id": metrics.account_id,
        "duration_seconds": video.duration_seconds,
        "baseline_duration_range": [
            baseline.min_duration_seconds,
            baseline.max_duration_seconds,
        ],
        "metrics": comparisons,
    }


def _write_results(output_dir: Path, result: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "runs.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    _write_results_csv(output_dir / "pilot_results.csv", result["summary"])
    (output_dir / "summary.md").write_text(
        _summary_markdown(result),
        encoding="utf-8",
    )


def _write_results_csv(path: Path, summary: dict[str, Any]) -> None:
    columns = [
        "scope",
        "scope_value",
        "metric",
        "value",
        "status",
        "pass_mark",
        "numerator",
        "denominator",
        "notes",
    ]
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for metric, result in summary["pass_marks"].items():
            _write_safe_row(
                writer,
                {
                    "scope": "overall",
                    "scope_value": "all",
                    "metric": metric,
                    "value": result["value"],
                    "status": result["status"],
                    "pass_mark": result["pass_mark"],
                    "numerator": result["numerator"],
                    "denominator": result["denominator"],
                    "notes": result["note"] or "",
                }
            )
        for scope, groups in (
            ("category", summary["per_category"]),
            ("language", summary["per_language"]),
        ):
            for scope_value, metrics in groups.items():
                for metric, result in metrics.items():
                    _write_safe_row(
                        writer,
                        {
                            "scope": scope,
                            "scope_value": scope_value,
                            "metric": metric,
                            "value": result["value"],
                            "status": result["status"],
                            "pass_mark": result["pass_mark"],
                            "numerator": result["numerator"],
                            "denominator": result["denominator"],
                            "notes": result["note"] or "",
                        }
                    )
        for video_id, values in summary["cost_latency"]["per_video"].items():
            for metric in (
                "cost_micros_total",
                "cost_unknown_runs",
                "latency_ms_total",
                "latency_ms_average",
                "complete_checks",
                "incomplete_checks",
                "check_count",
            ):
                _write_safe_row(
                    writer,
                    {
                        "scope": "video",
                        "scope_value": video_id,
                        "metric": metric,
                        "value": values[metric],
                        "status": "MEASURED",
                        "pass_mark": "",
                        "numerator": "",
                        "denominator": "",
                        "notes": "",
                    }
                )
        for video_id, comparison in summary["posted_metric_comparisons"].items():
            _write_safe_row(
                writer,
                {
                    "scope": "posted_metrics",
                    "scope_value": video_id,
                    "metric": "baseline_comparison",
                    "value": json.dumps(comparison, ensure_ascii=False),
                    "status": comparison["status"],
                    "pass_mark": "Exploratory; not a release gate",
                    "numerator": "",
                    "denominator": "",
                    "notes": "",
                },
            )


def _write_safe_row(writer: csv.DictWriter, row: dict[str, Any]) -> None:
    safe_row = {
        key: (
            "'" + value
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@"))
            else value
        )
        for key, value in row.items()
    }
    writer.writerow(safe_row)


def _summary_markdown(result: dict[str, Any]) -> str:
    summary = result["summary"]
    lines = [
        "# Pilot evaluation summary",
        "",
        "Exploratory evaluation only; these results do not approve a video or constitute a release gate.",
        "These results are not legal advice; a person makes the final decision.",
        "",
        f"- Model: `{result['model_id']}`",
        f"- Requested runs per video: {result['requested_runs_per_video']}",
        f"- Match tolerance: {result['tolerance_seconds']} seconds",
        "",
        "## Pass marks",
        "",
        "| Metric | Observed | Required | Status | Count |",
        "|---|---:|---:|---|---:|",
    ]
    for metric, value in summary["pass_marks"].items():
        displayed = _format_metric(value["value"], metric)
        lines.append(
            f"| {_markdown_cell(metric)} | {displayed} | {_markdown_cell(value['pass_mark'])} | "
            f"{value['status']} | {value['numerator']}/{value['denominator']} |"
        )
    coverage = summary["coverage"]
    lines.extend(
        [
            "",
            "## Coverage",
            "",
            f"- Runs: {coverage['complete_runs']} complete, {coverage['incomplete_runs']} incomplete, {coverage['failed_runs']} failed of {coverage['requested_runs']} requested.",
            f"- Checks: {coverage['complete_checks']} complete, {coverage['incomplete_checks']} incomplete of {coverage['check_count']}.",
            f"- Complete-run coverage: {_format_metric(coverage['complete_run_percent'], 'percent')}.",
            f"- Reviewer feedback: {summary['actionable_feedback']['rated_findings']} findings rated; "
            f"{summary['actionable_feedback']['unmatched_feedback_ids']} feedback IDs did not match this evaluation.",
            "",
            "## Per-category results",
            "",
            *_markdown_metric_groups(summary["per_category"]),
            "",
            "## Per-language results",
            "",
            *_markdown_metric_groups(summary["per_language"]),
            "",
            "## Run-to-run agreement",
            "",
            f"- Agreement: {_format_metric(summary['run_to_run_agreement']['agreement_percent'], 'percent')} across {summary['run_to_run_agreement']['pair_count']} complete-run pairs.",
            f"- Status: {summary['run_to_run_agreement']['status']}. {summary['run_to_run_agreement']['note']}",
            "",
            "## Inter-annotator agreement",
            "",
            f"- Exact category-and-severity agreement: {_format_metric(summary['inter_annotator_agreement']['agreement_percent'], 'percent')} across {summary['inter_annotator_agreement']['paired_annotations']} paired annotations.",
            f"- Status: {summary['inter_annotator_agreement']['status']}.",
            "",
            "## Cost and latency",
            "",
            f"- Known total cost: ${summary['cost_latency']['known_cost_usd_total']:.6f} USD; unknown-cost runs: {summary['cost_latency']['cost_unknown_runs']}.",
            f"- Total latency: {summary['cost_latency']['latency_ms_total']} ms; average run latency: {summary['cost_latency']['latency_ms_average']:.0f} ms.",
            "",
            "## Posted metrics (exploratory; not a release gate)",
            "",
        ]
    )
    comparisons = summary["posted_metric_comparisons"]
    if comparisons:
        for video_id, comparison in comparisons.items():
            lines.append(
                f"- `{_markdown_cell(video_id)}`: {comparison['status']} "
                f"({json.dumps(comparison.get('metrics', {}), ensure_ascii=False)})."
            )
    else:
        lines.append("- No posted-video metrics were supplied.")
    lines.extend(
        [
            "",
            "## Per-video cost, latency, and coverage",
            "",
            "| Video ID | Rubric | Cost total (micros) | Unknown-cost runs | Latency total (ms) | Avg latency (ms) | Complete / incomplete checks |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for video_id, values in summary["cost_latency"]["per_video"].items():
        lines.append(
            f"| {_markdown_cell(video_id)} | {values['rubric_version']} | "
            f"{values['cost_micros_total']} | {values['cost_unknown_runs']} | "
            f"{values['latency_ms_total']} | {values['latency_ms_average']:.0f} | "
            f"{values['complete_checks']} / {values['incomplete_checks']} |"
        )
    return "\n".join(lines) + "\n"


def _markdown_metric_groups(groups: dict[str, dict[str, Any]]) -> list[str]:
    if not groups:
        return ["No category or language data was available."]
    lines = [
        "| Group | Metric | Observed | Required | Status | Count |",
        "|---|---|---:|---:|---|---:|",
    ]
    for group, metrics in groups.items():
        for metric, value in metrics.items():
            lines.append(
                f"| {_markdown_cell(group)} | {_markdown_cell(metric)} | "
                f"{_format_metric(value['value'], metric)} | "
                f"{_markdown_cell(value['pass_mark'])} | {value['status']} | "
                f"{value['numerator']}/{value['denominator']} |"
            )
    return lines


def _format_metric(value: Any, metric: str) -> str:
    if value is None:
        return "NOT ENOUGH DATA"
    if metric == "false_alarms_per_30_seconds":
        return f"{value:.2f}"
    if metric == "percent":
        return f"{value:.1f}%"
    return f"{value * 100:.1f}%" if isinstance(value, (int, float)) and value <= 1 else f"{value:.1f}%"


def _markdown_cell(value: Any) -> str:
    return str(_sanitize_text(value)).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _sanitize_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    secrets: set[str] = set()
    for name, secret in os.environ.items():
        if not secret or not re.search(
            r"(?:API[_-]?KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE[_-]?KEY|"
            r"DATABASE_URL|REDIS_URL|AUTHORIZATION|COOKIE)",
            name,
            re.I,
        ):
            continue
        secrets.add(secret)
        if re.search(r"(?:DATABASE_URL|REDIS_URL)", name, re.I):
            credentials = re.search(r"://([^:/?#]+):([^@/?#]+)@", secret)
            if credentials:
                secrets.update(credentials.groups())
    current_key = get_settings().gemini_api_key
    if current_key:
        secrets.add(current_key)
    safe = value
    for secret in secrets:
        safe = safe.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        safe = pattern.sub("[REDACTED]", safe)
    return safe


def _sanitize_output(value: Any) -> Any:
    if isinstance(value, str):
        return _sanitize_text(value)
    if isinstance(value, list):
        return [_sanitize_output(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_output(item) for item in value]
    if isinstance(value, dict):
        return {
            str(_sanitize_text(key)): _sanitize_output(item)
            for key, item in value.items()
        }
    return value
