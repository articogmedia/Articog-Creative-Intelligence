import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.services.ai.costs import (
    CostLimitExceeded,
    CostMeteringUnavailable,
    ReviewJobCostTracker,
    estimate_review_cost,
    measured_cost_micros,
)


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        gemini_model="test-model",
        gemini_model_prices_json=(
            '{"test-model":{"input_usd_per_million_tokens":1,'
            '"output_usd_per_million_tokens":2}}'
        ),
        gemini_job_cost_limit_usd=0.01,
        review_estimate_fixed_seconds=20,
        review_estimate_seconds_per_video_minute=30,
    )


class ReviewCostTests(unittest.TestCase):
    def test_estimate_uses_duration_prices_time_and_configured_limit(self) -> None:
        settings = _settings()
        short = estimate_review_cost(10, settings)
        long = estimate_review_cost(60, settings)

        self.assertGreater(long.estimated_cost_micros, short.estimated_cost_micros)
        self.assertEqual(short.cost_limit_micros, 10_000)
        self.assertEqual(short.estimated_duration_seconds, 25)
        self.assertEqual(long.estimated_duration_seconds, 50)

    def test_usage_is_metered_and_blocks_paid_calls_after_limit(self) -> None:
        settings = _settings()
        job = SimpleNamespace(id="job-id", cost_micros=0, cost_currency=None)
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=5)

        with patch("app.services.ai.costs.get_settings", return_value=settings):
            tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
            self.assertEqual(job.cost_micros, 3)
            tracker.before_paid_call()
            with self.assertRaises(CostLimitExceeded):
                tracker.record_usage({"promptTokenCount": 1, "candidatesTokenCount": 1})
            with self.assertRaises(CostLimitExceeded):
                tracker.before_paid_call()

        self.assertEqual(job.cost_micros, 6)
        self.assertEqual(job.cost_currency, "USD")
        self.assertEqual(session.commit.call_count, 2)

    def test_invalid_missing_model_price_is_not_silently_zero(self) -> None:
        settings = _settings()
        settings.gemini_model_prices_json = "{}"
        with patch("app.services.ai.costs.get_settings", return_value=settings):
            with self.assertRaisesRegex(ValueError, "No prices are configured"):
                measured_cost_micros({"promptTokenCount": 10, "candidatesTokenCount": 10})

    def test_tracker_blocks_calls_when_usage_cannot_be_priced(self) -> None:
        settings = _settings()
        settings.gemini_model_prices_json = "{}"
        job = SimpleNamespace(id="job-id", cost_micros=0, cost_currency=None)
        session = Mock()
        session.get.return_value = job
        tracker = ReviewJobCostTracker(session, job, limit_micros=10)

        with patch("app.services.ai.costs.get_settings", return_value=settings):
            with self.assertRaises(CostMeteringUnavailable):
                tracker.record_usage({"promptTokenCount": 10, "candidatesTokenCount": 10})
            with self.assertRaises(CostMeteringUnavailable):
                tracker.before_paid_call()

        self.assertEqual(tracker.failure_code, "COST_METERING_UNAVAILABLE")
        session.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
