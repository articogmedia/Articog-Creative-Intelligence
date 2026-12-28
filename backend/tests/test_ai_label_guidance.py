from types import SimpleNamespace
import unittest

from app.schemas.reviews import (
    AIGeneratedComponent,
    AIGeneratedContentStatus,
    AILabelGuidanceStatus,
    LabelRightsChecklistData,
    RightsCheckStatus,
)
from app.services.ai_label_guidance import derive_ai_label_guidance


class AILabelGuidanceTests(unittest.TestCase):
    def derive(self, territory: str, checklist: LabelRightsChecklistData):
        project = SimpleNamespace(territory=territory, video_type="meta_ad")
        return {
            item.rule_id: item
            for item in derive_ai_label_guidance(project, checklist)
        }

    def test_india_guidance_requires_checking_buyer_influence_and_realism(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.VOICE],
        )

        guidance = self.derive("India", checklist)

        self.assertEqual(guidance["india_asci"].status, AILabelGuidanceStatus.CHECK_NEEDED)
        self.assertIn("could influence a buyer", guidance["india_asci"].reason)
        self.assertIn("ASCI synthetic content labelling guidelines", guidance["india_asci"].note)
        self.assertIn("29 December 2026", guidance["india_asci"].note)
        self.assertEqual(guidance["india_it_rules"].status, AILabelGuidanceStatus.CHECK_NEEDED)
        self.assertIn("realistic", guidance["india_it_rules"].reason)

    def test_new_york_ai_person_in_meta_ad_is_likely_to_need_disclosure(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.PERSON],
        )

        guidance = self.derive("New York", checklist)

        self.assertEqual(
            guidance["new_york_ai_person"].status,
            AILabelGuidanceStatus.LIKELY_NEEDED,
        )
        self.assertIn("AI-made person", guidance["new_york_ai_person"].reason)

    def test_california_rule_shows_effective_date_and_disclosure_wording(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.PERSON],
        )

        guidance = self.derive("California", checklist)["california_ai_performer"]

        self.assertEqual(guidance.status, AILabelGuidanceStatus.CHECK_NEEDED)
        self.assertIn("prominence and performer status are not captured", guidance.reason)
        self.assertIn("counsel must confirm applicability", guidance.reason)
        self.assertIn("not in force before that date", guidance.note)
        self.assertIn("This performance features a synthetic performer", guidance.note)
        self.assertIn("No human performer is depicted", guidance.note)

    def test_california_ai_voice_needs_a_performer_check(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.VOICE],
        )

        guidance = self.derive("California", checklist)["california_ai_performer"]

        self.assertEqual(guidance.status, AILabelGuidanceStatus.CHECK_NEEDED)
        self.assertIn("prominence and performer status are not captured", guidance.reason)

    def test_us_ftc_guidance_flags_first_person_claims_from_ai_people(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.PERSON],
            us_ftc_ai_testimonial=RightsCheckStatus.CONFIRMED,
        )

        guidance = self.derive("United States", checklist)["us_ftc_testimonial"]

        self.assertEqual(guidance.status, AILabelGuidanceStatus.LIKELY_NEEDED)
        self.assertIn("first-person product-use claim", guidance.reason)
        self.assertIn("I used this", guidance.note)

    def test_no_ai_content_makes_all_rules_not_indicated(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.NONE,
        )

        guidance = self.derive("Global", checklist)

        self.assertEqual(len(guidance), 5)
        self.assertTrue(
            all(item.status == AILabelGuidanceStatus.NOT_INDICATED for item in guidance.values())
        )

    def test_missing_territory_keeps_all_potential_rules_as_check_needed(self) -> None:
        checklist = LabelRightsChecklistData(
            ai_generated_content=AIGeneratedContentStatus.PRESENT,
            ai_generated_components=[AIGeneratedComponent.PERSON, AIGeneratedComponent.VOICE],
        )

        guidance = self.derive("", checklist)

        self.assertTrue(
            all(item.status == AILabelGuidanceStatus.CHECK_NEEDED for item in guidance.values())
        )
        self.assertTrue(
            all("territory is missing" in item.reason for item in guidance.values())
        )


if __name__ == "__main__":
    unittest.main()
