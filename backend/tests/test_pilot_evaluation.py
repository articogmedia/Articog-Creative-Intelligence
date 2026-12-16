import json

import pytest

from app.core.config import Settings
from app.services.pilot_evaluation import (
    PilotEvaluationError,
    _metric_results,
    _sanitize_output,
    _threshold_result,
    evaluate_pilot,
    load_pilot_manifest,
)
from app.services.pilot_metrics import (
    findings_agreement,
    inter_annotator_agreement,
    match_findings_to_annotations,
    score_findings,
)


@pytest.fixture(autouse=True)
def configured_test_prices(monkeypatch):
    settings = Settings(
        gemini_model_prices_json=(
            '{"gemini-3.8-flash":{"input_usd_per_million_tokens":0.1,'
            '"output_usd_per_million_tokens":0.4}}'
        )
    )
    monkeypatch.setattr("app.services.ai.costs.get_settings", lambda: settings)


def _manifest(tmp_path, annotations=None):
    (tmp_path / "clip.mp4").write_bytes(b"fixture")
    manifest_path = tmp_path / "pilot.json"
    manifest_path.write_text(
        json.dumps(
            {
                "videos": [
                    {
                        "id": "test-video",
                        "path": "clip.mp4",
                        "video_type": "brand_film",
                        "objective": "Invented evaluation fixture",
                        "placement": "online",
                        "duration_seconds": 10,
                        "source": "brand_film",
                        "annotations": annotations or [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


def test_manifest_validation_resolves_paths_and_rejects_bad_interval(tmp_path):
    annotation = {
        "start_ms": 1000,
        "end_ms": 2000,
        "category": "visual_product",
        "severity": "must_fix",
        "description": "Invented annotation",
        "annotator_ids": ["a", "b"],
        "annotator_labels": [
            {"annotator_id": "a", "category": "visual_product", "severity": "must_fix", "description": "A"},
            {"annotator_id": "b", "category": "visual_product", "severity": "should_fix", "description": "B"},
        ],
    }
    manifest_path = _manifest(tmp_path, [annotation])

    manifest, videos = load_pilot_manifest(manifest_path)

    assert manifest.videos[0].id == "test-video"
    assert videos[0].path == (tmp_path / "clip.mp4").resolve()
    assert len(manifest.videos[0].annotations[0].annotator_labels) == 2

    annotation["end_ms"] = 0
    manifest_path.write_text(
        json.dumps({"videos": [{**json.loads(manifest_path.read_text())["videos"][0], "annotations": [annotation]}]}),
        encoding="utf-8",
    )
    with pytest.raises(PilotEvaluationError, match="end_ms"):
        load_pilot_manifest(manifest_path)


def test_interval_matching_honors_tolerance():
    findings = [
        {
            "category": "visual",
            "code": "VISUAL_PRODUCT_LABEL",
            "severity": "must_fix",
            "evidence": [{"start_seconds": 4.9, "end_seconds": 5.2}],
        }
    ]
    annotations = [
        {
            "start_ms": 6200,
            "end_ms": 8000,
            "category": "visual_product",
            "severity": "must_fix",
        }
    ]

    assert match_findings_to_annotations(findings, annotations, tolerance_seconds=1.0) == {0: 0}
    assert match_findings_to_annotations(findings, annotations, tolerance_seconds=0.5) == {}


def test_recall_precision_false_alarm_and_timestamp_metrics():
    annotations = [
        {
            "start_ms": 1000,
            "end_ms": 2000,
            "category": "visual",
            "severity": "must_fix",
        }
    ]
    findings = [
        {
            "category": "visual",
            "severity": "must_fix",
            "evidence": [{"start_seconds": 1.2, "end_seconds": 1.8}],
        },
        {
            "category": "visual",
            "severity": "should_fix",
            "evidence": [{"start_seconds": 6.0, "end_seconds": 6.5}],
        },
    ]

    result = score_findings(findings, annotations, tolerance_seconds=0)

    assert result["must_fix_recalled"] == 1
    assert result["must_fix_annotations"] == 1
    assert result["blockers_matched"] == 1
    assert result["blockers_predicted"] == 1
    assert result["false_alarms"] == 1
    assert result["timestamps_inside"] == 2
    assert result["timestamps_total"] == 4


def test_run_and_inter_annotator_agreement():
    first = [
        {
            "category": "visual",
            "severity": "must_fix",
            "evidence": [{"start_seconds": 1, "end_seconds": 2}],
        }
    ]
    second = [
        {
            "category": "visual",
            "severity": "must_fix",
            "evidence": [{"start_seconds": 1.5, "end_seconds": 2.2}],
        }
    ]
    assert findings_agreement(first, second, tolerance_seconds=0.5) == 1
    assert findings_agreement(first, [{**second[0], "severity": "should_fix"}], 0.5) == 0

    agreement = inter_annotator_agreement(
        [
            {
                "annotator_labels": [
                    {"category": "visual", "severity": "must_fix"},
                    {"category": "visual", "severity": "must_fix"},
                ]
            },
            {
                "annotator_labels": [
                    {"category": "visual", "severity": "must_fix"},
                    {"category": "visual", "severity": "should_fix"},
                ]
            },
        ]
    )
    assert agreement == {
        "paired_annotations": 2,
        "agreements": 1,
        "agreement_percent": 50,
    }


def test_pass_fail_and_not_enough_data_marks():
    marks = _metric_results(
        {
            "must_fix_recalled": 7,
            "must_fix_annotations": 10,
            "blockers_matched": 8,
            "blockers_predicted": 10,
            "false_alarms": 3,
            "timestamps_inside": 9,
            "timestamps_total": 10,
        },
        duration_seconds=30,
        all_runs_complete=True,
    )
    assert marks["must_fix_recall"]["status"] == "PASS"
    assert marks["blocker_precision"]["status"] == "PASS"
    assert marks["false_alarms_per_30_seconds"]["status"] == "PASS"
    assert marks["timestamps_within_tolerance"]["status"] == "PASS"
    assert _threshold_result(6, 10, (0.7, ">=", "70%"), True)["status"] == "FAIL"
    assert _threshold_result(0, 0, (0.7, ">=", "70%"), True)["status"] == "NOT ENOUGH DATA"
    assert _threshold_result(10, 10, (0.7, ">=", "70%"), False)["status"] == "NOT ENOUGH DATA"


def test_output_sanitization_redacts_environment_secrets_and_keys(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://pilot-user:secret-value@db/pilot")

    sanitized = _sanitize_output(
        {
            "postgresql://pilot-user:secret-value@db/pilot": "secret-value",
            "nested": ["Bearer abc.def.ghi"],
        }
    )
    serialized = json.dumps(sanitized)

    assert "secret-value" not in serialized
    assert "pilot-user" not in serialized
    assert "[REDACTED]" in serialized


def test_dry_run_validates_and_never_invokes_pipeline(tmp_path):
    manifest_path = _manifest(tmp_path)

    def fail_if_called(*_args):
        raise AssertionError("dry-run must not invoke the pipeline")

    result = evaluate_pilot(
        manifest_path,
        runs=3,
        output_dir=tmp_path / "results",
        dry_run=True,
        pipeline_runner=fail_if_called,
    )

    assert result["mode"] == "dry-run"
    assert result["model_calls_made"] is False
    assert result["total_estimated_cost_usd"] >= 0
    assert not (tmp_path / "results").exists()


def test_evaluate_cli_prints_dry_run_plan(tmp_path, capsys):
    from app.cli import main

    manifest_path = _manifest(tmp_path)
    main(
        [
            "evaluate",
            "--manifest",
            str(manifest_path),
            "--runs",
            "2",
            "--out",
            str(tmp_path / "results"),
            "--dry-run",
        ]
    )

    output = json.loads(capsys.readouterr().out)
    assert output["planned_run_count"] == 2
    assert output["planned_stages"] == [
        "technical_checks",
        "visual_review",
        "full_video_assessments",
    ]
    assert output["model_calls_made"] is False


def test_evaluation_writes_runs_metrics_and_actionable_feedback(tmp_path):
    annotation = {
        "start_ms": 1000,
        "end_ms": 2000,
        "category": "visual",
        "severity": "must_fix",
        "description": "Invented annotation",
        "annotator_ids": ["a", "b"],
    }
    manifest_path = _manifest(tmp_path, [annotation])
    feedback_path = tmp_path / "feedback.csv"
    feedback_path.write_text(
        "finding_id,actionable\ntest-video-r1-f1,yes\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "results"

    def fake_pipeline(_video, _run_number, rubric_version):
        return {
            "model_id": "fixture-model",
            "prompt_versions": {"visual": 1, "full_video": 1},
            "rubric_version": rubric_version,
            "cost_micros": 123,
            "latency_ms": 45,
            "checks": [{"check_id": "fixture", "status": "complete"}],
            "ai_usage": [
                {
                    "check_id": "fixture",
                    "model": "fixture-model",
                    "cached": True,
                    "cost_micros": 0,
                }
            ],
            "raw_findings": [
                {
                    "category": "visual",
                    "severity": "must_fix",
                    "evidence": [{"start_seconds": 1.2, "end_seconds": 1.8}],
                }
            ],
        }

    result = evaluate_pilot(
        manifest_path,
        runs=1,
        output_dir=output_dir,
        feedback_path=feedback_path,
        pipeline_runner=fake_pipeline,
    )

    assert result["complete_runs"] == 1
    assert (output_dir / "runs.json").is_file()
    assert (output_dir / "pilot_results.csv").is_file()
    assert (output_dir / "summary.md").is_file()
    data = json.loads((output_dir / "runs.json").read_text(encoding="utf-8"))
    assert data["runs"][0]["model_id"] == "fixture-model"
    assert data["runs"][0]["ai_usage"][0]["check_id"] == "fixture"
    assert data["runs"][0]["ai_usage"][0]["cached"] is True
    assert data["runs"][0]["ai_usage"][0]["cost_micros"] == 0
    assert data["summary"]["pass_marks"]["must_fix_recall"]["status"] == "PASS"
    assert data["summary"]["pass_marks"]["editor_actionable_notes"]["status"] == "PASS"


def test_incomplete_checks_cannot_pass_metrics(tmp_path):
    manifest_path = _manifest(
        tmp_path,
        [
            {
                "start_ms": 1000,
                "end_ms": 2000,
                "category": "visual",
                "severity": "must_fix",
                "description": "Invented annotation",
                "annotator_ids": ["a"],
            }
        ],
    )

    result = evaluate_pilot(
        manifest_path,
        runs=1,
        output_dir=tmp_path / "results",
        pipeline_runner=lambda *_args: {
            "checks": [{"check_id": "fixture", "status": "incomplete"}],
            "raw_findings": [],
        },
    )
    data = json.loads((tmp_path / "results" / "runs.json").read_text(encoding="utf-8"))

    assert result["incomplete_runs"] == 1
    assert data["summary"]["pass_marks"]["must_fix_recall"]["status"] == "NOT ENOUGH DATA"
    assert data["summary"]["coverage"]["incomplete_checks"] == 1
