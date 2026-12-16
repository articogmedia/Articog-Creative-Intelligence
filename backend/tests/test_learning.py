from datetime import datetime, timezone
import unittest

from app.services.learning import LearningRecord, build_learning_report


def _records(count: int, *, spend: str = "paid") -> list[LearningRecord]:
    records: list[LearningRecord] = []
    for index in range(count):
        observed_at = datetime(2026, 1, index + 1, tzinfo=timezone.utc)
        shared = {
            "creative_version_hash": f"creative-{index}",
            "client_id": f"client-{index}",
            "platform_account": "account-a",
            "goal": "campaign-a",
            "observation_horizon": "7 days",
            "spend": spend,
            "audience": "niche-a",
            "observed_at": observed_at,
            "consent": True,
        }
        records.extend(
            [
                LearningRecord(
                    **shared,
                    metric_name="avg_watch_time",
                    value_json={"value": float(index + 1), "duration_seconds": 30},
                ),
                LearningRecord(
                    **shared,
                    metric_name="retention",
                    value_json={
                        "value": (index + 1) / (count + 1),
                        "duration_seconds": 30,
                    },
                ),
            ]
        )
    return records


class LearningTests(unittest.TestCase):
    def test_below_minimum_explicitly_disables_prediction(self) -> None:
        report = build_learning_report(_records(2), minimum_independent_outcomes=3)
        self.assertEqual(report.independent_outcomes, 2)
        self.assertFalse(report.prediction_available)
        self.assertIn("Prediction unavailable", report.markdown)

    def test_held_out_metrics_are_reported_without_combining_spend_strata(self) -> None:
        rows = _records(10, spend="paid") + _records(10, spend="organic")
        report = build_learning_report(rows, minimum_independent_outcomes=10)
        self.assertTrue(report.prediction_available)
        self.assertEqual(report.independent_outcomes, 10)
        self.assertIn("held-out MAE", report.markdown)
        self.assertIn("Retention PR-AUC", report.markdown)
        self.assertIn("Retention Brier score", report.markdown)
        self.assertIn("Spend stratum: paid", report.markdown)
        self.assertIn("Spend stratum: organic", report.markdown)
        self.assertIn("No weight diff was generated", report.markdown)


if __name__ == "__main__":
    unittest.main()
