import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.services.pilot_evaluation import compare_pilot_providers


class PilotProviderComparisonTests(unittest.TestCase):
    def test_comparison_writes_side_by_side_metrics_for_both_providers(self) -> None:
        def fake_evaluation(*args, output_dir: Path, **kwargs):
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "runs.json").write_text(
                json.dumps(
                    {
                        "summary": {
                            "pass_marks": {
                                "must_fix_recall": {"value": 0.8},
                                "false_alarms_per_30_seconds": {"value": 1.2},
                            },
                            "cost_latency": {
                                "latency_ms_average": 100,
                                "known_cost_usd_total": 0,
                                "cost_unknown_runs": 0,
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            return {"mode": "evaluation"}

        with tempfile.TemporaryDirectory(prefix="pilot-provider-comparison-") as directory:
            output = Path(directory)
            with patch(
                "app.services.pilot_evaluation.evaluate_pilot",
                side_effect=fake_evaluation,
            ) as evaluate:
                report = compare_pilot_providers(
                    Path("fixture.json"),
                    runs=1,
                    output_dir=output,
                )

            self.assertEqual(evaluate.call_count, 2)
            self.assertEqual(set(report["providers"]), {"gemini", "local"})
            self.assertEqual(report["providers"]["local"]["must_fix_recall"], 0.8)
            self.assertTrue((output / "provider_comparison.md").is_file())
            self.assertTrue((output / "provider_comparison.json").is_file())


if __name__ == "__main__":
    unittest.main()
