import unittest

from app.services.finding_severity import (
    SEVERITY_COLUMNS,
    SEVERITY_PROFILE_BY_VIDEO_TYPE,
    identify_severity_fault,
    severity_for_finding,
)


class FindingSeverityTests(unittest.TestCase):
    def test_section_three_fault_descriptions_are_recognized(self) -> None:
        examples = {
            "main_character_face_changes": "Main character's face changes between shots.",
            "product_logo_or_pack_wrong": "Product, logo or pack is wrong.",
            "hand_or_finger_fault_in_focus": "Hand or finger fault in focus.",
            "lip_sync_slightly_off": "Lip-sync slightly off.",
            "background_object_changes_between_shots": "Background object changes between shots.",
            "light_or_time_of_day_shifts": "Light or time of day shifts in a scene.",
            "small_texture_flicker": "Small texture flicker.",
        }
        for expected, description in examples.items():
            with self.subTest(fault=expected):
                self.assertEqual(
                    identify_severity_fault(
                        code="VISUAL_CONTINUITY",
                        title=description,
                        description="",
                    ),
                    expected,
                )

    def test_severity_table_is_applied_to_the_explicit_video_type_mapping(self) -> None:
        expected_profiles = {
            "meta_ad": "reel_or_meta_ad",
            "organic_reel": "reel_or_meta_ad",
            "ugc_ad": "reel_or_meta_ad",
            "youtube_ad": "reel_or_meta_ad",
            "product_demo": "product_video",
            "brand_film": "brand_film",
        }
        self.assertEqual(SEVERITY_PROFILE_BY_VIDEO_TYPE, expected_profiles)

        fault_titles = {
            "main_character_face_changes": "Main character's face changes.",
            "product_logo_or_pack_wrong": "Product logo is wrong.",
            "hand_or_finger_fault_in_focus": "Distorted fingers are visible.",
            "lip_sync_slightly_off": "Lip-sync slightly off.",
            "background_object_changes_between_shots": "A background object changes between shots.",
            "light_or_time_of_day_shifts": "Lighting shifts in a scene.",
            "small_texture_flicker": "Small texture flicker.",
        }
        for fault_id, title in fault_titles.items():
            for video_type, profile in expected_profiles.items():
                with self.subTest(fault=fault_id, video_type=video_type):
                    self.assertEqual(
                        severity_for_finding(
                            video_type=video_type,
                            code="VISUAL_CONTINUITY",
                            title=title,
                            description="",
                            current_severity="should_fix",
                        ),
                        SEVERITY_COLUMNS[fault_id][profile],
                    )

    def test_unmapped_types_and_unrecognized_faults_keep_existing_severity(self) -> None:
        for video_type in (
            "trailer",
            "d2c_product_commercial",
            "corporate_b2b_film",
            "education_training",
            "documentary_testimonial",
            "vertical_episodic_fiction",
            "recruitment_real_estate",
        ):
            with self.subTest(video_type=video_type):
                self.assertEqual(
                    severity_for_finding(
                        video_type=video_type,
                        code="VISUAL_CONTINUITY",
                        title="Background object changes between shots.",
                        description="",
                        current_severity="must_fix",
                    ),
                    "must_fix",
                )

        self.assertEqual(
            severity_for_finding(
                video_type="meta_ad",
                code="OTHER",
                title="Unrecognized issue",
                description="No listed consistency fault.",
                current_severity="should_fix",
            ),
            "should_fix",
        )
