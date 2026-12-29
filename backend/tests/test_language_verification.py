import unittest

from app.core.language_verification import human_verification_language
from app.services.readiness import all_required_checks_complete


class LanguageVerificationTests(unittest.TestCase):
    def test_detected_and_declared_languages_require_review_without_substring_false_positives(self) -> None:
        self.assertEqual(human_verification_language("hi"), "hindi")
        self.assertEqual(human_verification_language("Telugu, English"), "telugu")
        self.assertEqual(human_verification_language("Hinglish"), "hinglish")
        self.assertIsNone(human_verification_language("English"))
        self.assertIsNone(human_verification_language("this is English"))

    def test_pending_language_check_blocks_readiness_until_verified(self) -> None:
        check_results = [
            {"check_id": check_id, "status": "complete", "measured_values": {}}
            for check_id in (
                "metadata",
                "black_frames",
                "frozen_frames",
                "exposure_clipping",
                "repeated_frames_cadence",
                "flicker",
                "silence",
                "loudness",
                "audio_sample_clipping",
                "visual_review",
                "visual_country_details",
                "order_of_events",
                "speech_lip_sync",
                "speech_transcription",
                "attention_risk",
            )
        ]
        check_results.append(
            {
                "check_id": "creative_effectiveness",
                "status": "complete",
                "measured_values": {
                    "coverage": {"percent": 100, "scored_weight": 100},
                    "score": 85,
                    "stop_hold_flags": [],
                },
            }
        )
        speech_check = next(
            check
            for check in check_results
            if check["check_id"] == "speech_transcription"
        )
        speech_check["status"] = "incomplete"
        speech_check["measured_values"] = {
            "human_verification_required": True,
            "verification_status": "pending",
        }
        self.assertFalse(all_required_checks_complete(check_results))
        speech_check["status"] = "complete"
        speech_check["measured_values"] = {
            "human_verification_required": False,
            "verification_status": "verified",
        }
        self.assertTrue(all_required_checks_complete(check_results))


if __name__ == "__main__":
    unittest.main()
