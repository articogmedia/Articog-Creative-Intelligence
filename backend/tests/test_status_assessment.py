import unittest

from app.services.status_assessment import (
    derive_audience_risk,
    derive_technical_status,
)


def complete_checks() -> list[dict[str, str]]:
    return [
        {"check_id": check_id, "status": "complete"}
        for check_id in (
            "metadata",
            "black_frames",
            "frozen_frames",
            "silence",
            "loudness",
            "visual_safe_zone",
        )
    ]


class StatusAssessmentTests(unittest.TestCase):
    def test_missing_required_deterministic_check_is_incomplete(self) -> None:
        checks = [check for check in complete_checks() if check["check_id"] != "loudness"]
        self.assertEqual(
            derive_technical_status(checks, [], video_type="brand_film", review_mode="standard"),
            "incomplete",
        )

    def test_completed_deterministic_checks_pass_without_using_creative_score(self) -> None:
        checks = complete_checks()
        checks.append(
            {
                "check_id": "creative_effectiveness",
                "status": "incomplete",
                "measured_values": {"score": 0, "stop_hold_flags": [{"flag_id": "hold"}]},
            }
        )
        self.assertEqual(
            derive_technical_status(
                checks,
                [],
                video_type="meta_ad",
                review_mode="standard",
            ),
            "pass",
        )

    def test_meta_ads_require_safe_zone_check(self) -> None:
        checks = [check for check in complete_checks() if check["check_id"] != "visual_safe_zone"]
        self.assertEqual(
            derive_technical_status(checks, [], video_type="meta_ad", review_mode="standard"),
            "incomplete",
        )

    def test_deterministic_findings_yield_fail_or_conditional(self) -> None:
        self.assertEqual(
            derive_technical_status(
                complete_checks(),
                [{"code": "black_frame", "severity": "must_fix"}],
                video_type="meta_ad",
                review_mode="standard",
            ),
            "fail",
        )
        self.assertEqual(
            derive_technical_status(
                complete_checks(),
                [{"code": "minor_audio_issue", "severity": "should_fix"}],
                video_type="meta_ad",
                review_mode="standard",
            ),
            "conditional",
        )

    def test_delivery_qc_mismatch_fails_and_missing_checks_are_incomplete(self) -> None:
        checks = [
            {"check_id": "delivery_profile", "status": "complete"},
            {
                "check_id": "delivery_video_codec",
                "status": "incomplete",
                "measured_values": {"conformant": False},
            },
        ]
        self.assertEqual(
            derive_technical_status(checks, [], video_type="feature_film", review_mode="delivery_qc"),
            "fail",
        )
        self.assertEqual(
            derive_technical_status([], [], video_type="feature_film", review_mode="delivery_qc"),
            "incomplete",
        )

    def test_audience_risk_uses_only_rights_claim_and_sensitivity_findings(self) -> None:
        self.assertEqual(derive_audience_risk([]), "not_assessed")
        self.assertEqual(
            derive_audience_risk([{"code": "unsupported_material_claim", "severity": "should_fix"}]),
            "medium",
        )
        self.assertEqual(
            derive_audience_risk(
                [
                    {"code": "unrelated_visual_finding", "severity": "must_fix"},
                    {"code": "sensitive_content", "severity": "must_fix"},
                ]
            ),
            "high",
        )
        self.assertEqual(
            derive_audience_risk([{"code": "label_disclosure_note", "severity": "can_accept"}]),
            "low",
        )


if __name__ == "__main__":
    unittest.main()
