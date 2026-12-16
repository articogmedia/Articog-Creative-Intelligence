import csv
import io
import unittest

from app.services.outcomes import (
    OUTCOME_CSV_FIELDS,
    creative_version_hash,
    parse_outcome_csv,
)


class OutcomeCsvTests(unittest.TestCase):
    def _csv_text(self, **overrides: str) -> str:
        row = {
            "creative_version_hash": creative_version_hash("a" * 64, 2),
            "platform_account": "Instagram / account-1",
            "goal": "organic views",
            "metric_definition": "Seven-day organic views",
            "observation_horizon": "7 days",
            "spend": "0 USD",
            "audience": "account audience",
            "placements": "Reels",
            "consent": "true",
            "client_id": "client-1",
            "media_hash": "a" * 64,
            "version": "2",
            "metric_name": "organic_views",
            "metric_value": '{"value": 1234}',
        }
        row.update(overrides)
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=OUTCOME_CSV_FIELDS)
        writer.writeheader()
        writer.writerow(row)
        return output.getvalue()

    def test_parse_outcome_csv_preserves_spec_fields_and_exact_version(self) -> None:
        rows = parse_outcome_csv(
            self._csv_text(),
            expected_client_id="client-1",
            expected_media_hash="a" * 64,
            expected_version=2,
            consent_granted=True,
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].creative_version_hash, creative_version_hash("a" * 64, 2))
        self.assertEqual(rows[0].metric_value, {"value": 1234})
        self.assertTrue(rows[0].consent)

    def test_parse_outcome_csv_marks_null_metric_as_missing(self) -> None:
        rows = parse_outcome_csv(
            self._csv_text(metric_value="null"),
            expected_client_id="client-1",
            expected_media_hash="a" * 64,
            expected_version=2,
            consent_granted=True,
        )

        self.assertEqual(
            rows[0].metric_value,
            {"status": "missing_metric", "reason": "null value in source CSV"},
        )

    def test_parse_outcome_csv_requires_consent(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires consent"):
            parse_outcome_csv(
                self._csv_text(consent="false"),
                expected_client_id="client-1",
                expected_media_hash="a" * 64,
                expected_version=2,
                consent_granted=True,
            )

    def test_parse_outcome_csv_rejects_mismatched_media_or_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "selected media"):
            parse_outcome_csv(
                self._csv_text(media_hash="b" * 64),
                expected_client_id="client-1",
                expected_media_hash="a" * 64,
                expected_version=2,
                consent_granted=True,
            )
        with self.assertRaisesRegex(ValueError, "selected version"):
            parse_outcome_csv(
                self._csv_text(version="3"),
                expected_client_id="client-1",
                expected_media_hash="a" * 64,
                expected_version=2,
                consent_granted=True,
            )

    def test_imports_meta_export_and_records_missing_metrics_explicitly(self) -> None:
        rows = parse_outcome_csv(
            "\ufeffAccount name,Reporting starts,Reporting ends,Amount spent (USD),Impressions,Reach,Link clicks\n"
            "Acme Ads,2025-01-01,2025-01-07,\"12.50\",\"1,000\",1,",
            expected_client_id="client-1",
            expected_media_hash="a" * 64,
            expected_version=2,
            consent_granted=True,
            project_goal="Lead generation",
            audience="New customers",
            placements="Instagram Reels",
        )

        self.assertEqual(len(rows), 11)
        self.assertEqual(rows[0].platform_account, "Acme Ads")
        self.assertEqual(rows[0].observation_horizon, "2025-01-01 to 2025-01-07")
        self.assertEqual(rows[0].spend, "12.50")
        self.assertEqual(rows[0].metric_value, {
            "value": 1000.0,
            "unit": "count",
            "source_value": "1,000",
        })
        link_clicks = next(row for row in rows if row.metric_name == "link_clicks")
        self.assertEqual(link_clicks.metric_value["status"], "missing_metric")
        missing_column = next(
            row for row in rows if row.metric_name == "thruplays"
        )
        self.assertEqual(
            missing_column.metric_value["reason"], "column absent from source CSV"
        )
        self.assertEqual(rows[0].creative_version_hash, creative_version_hash("a" * 64, 2))

    def test_imports_youtube_studio_metrics_without_guessing_duration(self) -> None:
        rows = parse_outcome_csv(
            "Channel name,Date,Views,Watch time (hours),Average view duration,Impressions click-through rate (%)\n"
            "Acme Channel,2025-02-01,40,1.5,not available,4.2%",
            expected_client_id="client-1",
            expected_media_hash="a" * 64,
            expected_version=2,
            consent_granted=True,
            project_goal="Awareness",
            audience="Adults",
            placements="YouTube",
        )

        by_name = {row.metric_name: row for row in rows}
        self.assertEqual(by_name["watch_time_hours"].metric_value["unit"], "hours")
        self.assertEqual(
            by_name["average_view_duration"].metric_value["status"],
            "missing_metric",
        )
        self.assertEqual(
            by_name["impression_ctr_percent"].metric_value["value"], 4.2
        )
        self.assertEqual(
            by_name["impression_ctr_percent"].metric_value["unit"], "percent"
        )

    def test_platform_export_requires_account_when_not_in_csv(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing the platform account"):
            parse_outcome_csv(
                "Impressions,Amount spent (USD)\n10,2.50\n",
                expected_client_id="client-1",
                expected_media_hash="a" * 64,
                expected_version=2,
                consent_granted=True,
            )


if __name__ == "__main__":
    unittest.main()
