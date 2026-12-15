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


if __name__ == "__main__":
    unittest.main()
