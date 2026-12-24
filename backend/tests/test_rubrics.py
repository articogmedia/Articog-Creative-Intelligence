import json
import tempfile
import unittest
from pathlib import Path

from app.services.rubrics import (
    RubricConfigurationError,
    criteria_for_objective,
    get_rubric_profile,
    load_rubric_file,
    list_rubric_profiles,
    objective_profile_key,
)
from app.schemas.reviews import VideoType


class RubricServiceTests(unittest.TestCase):
    def test_all_selectable_video_types_have_versioned_editable_rubrics(self) -> None:
        profiles = list_rubric_profiles()
        self.assertEqual(
            {profile.rubric_id for profile in profiles},
            {
                video_type.value
                for video_type in VideoType
                if video_type != VideoType.FEATURE_FILM
            },
        )
        for profile in profiles:
            with self.subTest(rubric=profile.rubric_id):
                self.assertGreaterEqual(profile.version, 1)
                self.assertEqual(sum(item.weight for item in profile.criteria), 100)

    def test_version_two_rule_packs_match_spec_weights_and_hold_rules(self) -> None:
        expected_weights = {
            "organic_reel": [25, 20, 20, 15, 10, 5, 5],
            "ugc_ad": [25, 20, 20, 15, 10, 10],
            "youtube_ad": [25, 25, 25, 25],
            "product_demo": [25, 20, 20, 15, 10, 10],
            "trailer": [20, 20, 20, 15, 10, 10, 5],
            "d2c_product_commercial": [25, 25, 20, 15, 10, 5],
            "corporate_b2b_film": [25, 20, 20, 15, 10, 10],
            "education_training": [30, 25, 20, 15, 10],
            "documentary_testimonial": [30, 20, 20, 15, 15],
            "vertical_episodic_fiction": [25, 25, 15, 15, 15, 5],
            "recruitment_real_estate": [25, 20, 20, 15, 10, 10],
        }
        expected_hold_ids = {
            "organic_reel": {"unresolved_music_or_footage_rights"},
            "ugc_ad": {"ai_person_fake_testimonial"},
            "product_demo": {"nonexistent_feature_or_unapproved_claim"},
        }
        for rubric_id, weights in expected_weights.items():
            with self.subTest(rubric=rubric_id):
                profile = get_rubric_profile(rubric_id)
                self.assertEqual(
                    profile.version,
                    2 if rubric_id in {
                        "d2c_product_commercial",
                        "corporate_b2b_film",
                        "education_training",
                        "documentary_testimonial",
                        "vertical_episodic_fiction",
                        "recruitment_real_estate",
                    } else 1,
                )
                self.assertEqual([item.weight for item in profile.criteria], weights)
                self.assertEqual(
                    {rule.id for rule in profile.stop_hold_rules},
                    expected_hold_ids.get(rubric_id, set()),
                )

        self.assertEqual(
            get_rubric_profile("ugc_ad").stop_hold_rules[0].label,
            "STOP if an AI-made person claims to be a real customer or describes results they never had (FTC fake testimonial risk). The AI person should present the product, not pretend to have bought it.",
        )
        self.assertEqual(
            get_rubric_profile("product_demo").stop_hold_rules[0].label,
            "STOP if a feature is shown that does not exist, or a health or safety claim has not been approved by the client.",
        )
        self.assertEqual(
            get_rubric_profile("d2c_product_commercial").evidence_requirements,
            ["approved SKU and real product images"],
        )

    def test_specific_criterion_questions_are_published_as_new_versions(self) -> None:
        updated_rubrics = {
            "d2c_product_commercial",
            "corporate_b2b_film",
            "education_training",
            "documentary_testimonial",
            "vertical_episodic_fiction",
            "recruitment_real_estate",
        }
        for rubric_id in updated_rubrics:
            with self.subTest(rubric=rubric_id):
                original = get_rubric_profile(rubric_id, version=1)
                updated = get_rubric_profile(rubric_id)

                self.assertEqual(original.version, 1)
                self.assertEqual(updated.version, 2)
                self.assertEqual(
                    [(item.id, item.weight) for item in updated.criteria],
                    [(item.id, item.weight) for item in original.criteria],
                )
                self.assertTrue(all(item.question == item.label for item in original.criteria))
                self.assertTrue(all(item.question != item.label for item in updated.criteria))

    def test_youtube_ad_uses_specified_abcd_criteria_names(self) -> None:
        profile = get_rubric_profile("youtube_ad")
        self.assertEqual(
            [(criterion.id, criterion.label, criterion.weight) for criterion in profile.criteria],
            [
                ("attract", "Attract", 25),
                ("brand", "Brand", 25),
                ("connect", "Connect", 25),
                ("direct", "Direct", 25),
            ],
        )

    def test_versioned_profiles_and_objective_weights_load_from_json(self) -> None:
        meta_ad = get_rubric_profile("meta_ad")
        brand_film = get_rubric_profile("brand_film")

        self.assertEqual(meta_ad.version, 1)
        self.assertEqual(brand_film.version, 1)
        self.assertEqual(sum(item.weight for item in meta_ad.criteria), 100)
        self.assertEqual(
            [item.weight for item in criteria_for_objective(meta_ad, "Awareness")],
            [20, 15, 10, 5, 25, 15, 10],
        )

    def test_meta_objective_profiles_match_spec_table_and_sum_to_100(self) -> None:
        meta_ad = get_rubric_profile("meta_ad")
        expected = {
            "leads": [25, 20, 15, 15, 5, 10, 10],
            "awareness": [20, 15, 10, 5, 25, 15, 10],
            "sales": [15, 20, 20, 20, 10, 5, 10],
            "retargeting": [10, 15, 25, 25, 10, 5, 10],
            "app_install": [20, 20, 15, 20, 10, 5, 10],
        }
        criterion_ids = [criterion.id for criterion in meta_ad.criteria]

        for profile, weights in expected.items():
            with self.subTest(profile=profile):
                self.assertEqual(sum(weights), 100)
                self.assertEqual(
                    [meta_ad.objective_weights[profile][criterion_id] for criterion_id in criterion_ids],
                    weights,
                )

        self.assertEqual(objective_profile_key("Lead generation"), "leads")
        self.assertEqual(objective_profile_key("Traffic"), "leads")
        self.assertEqual(objective_profile_key("Sales or conversions"), "sales")
        self.assertEqual(objective_profile_key("App installs"), "app_install")

    def test_invalid_rubric_files_are_rejected(self) -> None:
        valid = get_rubric_profile("meta_ad").model_dump(mode="json")
        cases = []

        duplicate_ids = json.loads(json.dumps(valid))
        duplicate_ids["criteria"][1]["id"] = duplicate_ids["criteria"][0]["id"]
        cases.append(duplicate_ids)

        invalid_total = json.loads(json.dumps(valid))
        invalid_total["criteria"][0]["weight"] += 1
        cases.append(invalid_total)

        missing_field = json.loads(json.dumps(valid))
        del missing_field["criteria"][0]["question"]
        cases.append(missing_field)

        missing_stop_hold_rules = json.loads(json.dumps(valid))
        del missing_stop_hold_rules["stop_hold_rules"]
        cases.append(missing_stop_hold_rules)

        with tempfile.TemporaryDirectory(prefix="articog-rubric-tests-") as directory:
            path = Path(directory) / "meta_ad.v1.json"
            for content in cases:
                path.write_text(json.dumps(content), encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(RubricConfigurationError):
                    load_rubric_file(path)


if __name__ == "__main__":
    unittest.main()
