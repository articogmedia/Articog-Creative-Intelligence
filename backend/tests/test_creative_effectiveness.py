import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.schemas.reviews import TechnicalCheckStatus
from app.services.ai.creative_effectiveness import (
    apply_creative_director_marks,
    build_creative_effectiveness_prompt,
    run_creative_effectiveness,
)
from app.services.ai.providers import CreativeAssessmentBatch
from app.services.rubrics import get_rubric_profile


class MockCreativeProvider:
    def __init__(self, batch: CreativeAssessmentBatch) -> None:
        self.batch = batch
        self.prompt: str | None = None
        self.prompts: list[str] = []
        self.video_path: Path | None = None

    async def generate_creative_assessment(
        self,
        prompt: str,
        video_path: Path,
    ) -> CreativeAssessmentBatch:
        if self.prompt is None:
            self.prompt = prompt
        self.prompts.append(prompt)
        self.video_path = video_path
        return self.batch


class CreativeEffectivenessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.project = SimpleNamespace(
            video_type="meta_ad",
            name="Sample project",
            objective="Generate qualified leads",
            audience="First-time buyers",
            platform_placement="Instagram Reels",
            territory="India",
            language="English",
            production_stage="rough_cut",
            creative_brief="Show the product and its evidence-backed result.",
        )
        self.temp_dir = tempfile.TemporaryDirectory(prefix="articog-creative-tests-")
        self.video_path = Path(self.temp_dir.name) / "whole-video.mp4"
        self.video_path.write_bytes(b"complete-video-with-audio")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def criterion(
        self,
        criterion_id: str,
        rating: int | None,
        *,
        applicable: bool = True,
        question: str | None = None,
        director_moment: bool = False,
    ) -> dict[str, object]:
        moment = {
            "start_seconds": 1.0,
            "end_seconds": 2.0,
            "observation": f"Evidence for {criterion_id}.",
        }
        return {
            "criterion_id": criterion_id,
            "applicable": applicable,
            "not_applicable_reason": None if applicable else "The project brief explicitly excludes this item.",
            "rating": rating,
            "evidence": [] if director_moment else [moment],
            "suggested_fix": None if director_moment or not applicable else f"Improve {criterion_id}.",
            "question": question,
            "moments": [moment] if director_moment else [],
        }

    async def test_meta_ad_scores_all_exact_weighted_criteria_and_reports_stop_hold(self) -> None:
        self.assertIn(
            "Does the first 3 seconds show the problem, product or result to the right person?",
            build_creative_effectiveness_prompt(self.project, 20.0),
        )
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        ratings = (4, 3, 2, 1, 4, 3, 0)
        provider = MockCreativeProvider(
            CreativeAssessmentBatch(
                criteria=[
                    self.criterion(criterion_id, rating)
                    for criterion_id, rating in zip(ids, ratings)
                ],
                stop_hold_flags=[
                    {
                        "flag_id": "essential_text_hidden_by_placement_ui",
                        "issue": "The required terms are obscured by the placement interface.",
                        "evidence": [
                            {
                                "start_seconds": 18.0,
                                "end_seconds": 19.0,
                                "observation": "The final terms overlap the interface controls.",
                            }
                        ],
                    }
                ],
            )
        )

        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            provider,
        )

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(result.measured_values["score"], 63.75)
        self.assertEqual(result.measured_values["coverage"]["percent"], 100)
        self.assertEqual(result.measured_values["evidence_class"], "C")
        self.assertEqual(len(result.measured_values["criteria"]), 7)
        self.assertTrue(
            all(
                criterion["evidence_class"] == "C"
                for criterion in result.measured_values["criteria"]
            )
        )
        self.assertEqual(result.measured_values["rubric_id"], "meta_ad")
        self.assertEqual(result.measured_values["rubric_version"], 1)
        self.assertEqual(len(result.measured_values["stop_hold_flags"]), 1)
        self.assertEqual(provider.video_path, self.video_path)
        self.assertIn("The video, spoken words, on-screen text", provider.prompts[0])
        self.assertIn("policy_risk_flags", provider.prompt)

    async def test_new_video_profiles_use_their_versioned_criteria_and_guidance(self) -> None:
        expected = {
            "organic_reel": ("holds_attention", "Unresolved music/footage rights"),
            "ugc_ad": ("believable_delivery", "FTC fake testimonial risk"),
            "youtube_ad": ("attract", "Demand Gen"),
            "product_demo": ("accuracy", "health or safety claim"),
            "trailer": ("genre_and_tone", "No spoilers"),
            "d2c_product_commercial": ("product_fidelity", "approved SKU"),
            "corporate_b2b_film": ("fact_accuracy", "approved company facts"),
            "education_training": ("learning_sequence", "learning objectives"),
            "documentary_testimonial": ("truth_evidence", "source log"),
            "vertical_episodic_fiction": ("dramatic_beat", "episode continuity"),
            "recruitment_real_estate": ("proof_visual_truth", "verified role/property details"),
        }
        for video_type, (criterion_id, prompt_text) in expected.items():
            with self.subTest(video_type=video_type):
                self.project.video_type = video_type
                prompt = build_creative_effectiveness_prompt(self.project, 30.0)
                self.assertIn(criterion_id, prompt)
                self.assertIn(prompt_text, prompt)

        self.project.video_type = "organic_reel"
        rubric = get_rubric_profile("organic_reel")
        provider = MockCreativeProvider(
            CreativeAssessmentBatch(
                criteria=[
                    self.criterion(criterion.id, 3)
                    for criterion in rubric.criteria
                ]
            )
        )
        result = await run_creative_effectiveness(
            self.video_path,
            30.0,
            self.project,
            provider,
        )
        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(result.measured_values["rubric_id"], "organic_reel")
        self.assertEqual(
            result.measured_values["rubric_version"],
            1,
        )

    async def test_meta_policy_risk_flag_becomes_a_blocking_stop_hold(self) -> None:
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        provider = MockCreativeProvider(
            CreativeAssessmentBatch(
                criteria=[self.criterion(criterion_id, 3) for criterion_id in ids],
                policy_risk_flags=[
                    {
                        "severity": "BAN_RISK",
                        "rule": "The ad promotes an unsupported cure claim.",
                        "fix": "Remove the cure claim and substantiate the product benefit.",
                        "evidence": [
                            {
                                "start_seconds": 4.0,
                                "end_seconds": 6.0,
                                "observation": "The speaker says the product cures the condition.",
                            }
                        ],
                    }
                ],
            )
        )

        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            provider,
        )

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(len(result.measured_values["stop_hold_flags"]), 1)
        flag = result.measured_values["stop_hold_flags"][0]
        self.assertEqual(flag["flag_id"], "meta_policy_risk")
        self.assertIn("BAN_RISK", flag["issue"])

    async def test_malformed_meta_policy_risk_makes_creative_check_incomplete(self) -> None:
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        provider = MockCreativeProvider(
            CreativeAssessmentBatch(
                criteria=[self.criterion(criterion_id, 3) for criterion_id in ids],
                policy_risk_flags=[
                    {
                        "severity": "BAN_RISK",
                        "rule": "Unsupported claim",
                        "fix": "Remove it",
                    }
                ],
            )
        )

        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            provider,
        )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "CREATIVE_ASSESSMENT_INCOMPLETE")
        self.assertIn(
            "Gemini returned a malformed Meta policy-risk flag.",
            result.measured_values["assessment_issues"],
        )

    async def test_stop_hold_second_pass_disagreement_keeps_both_visible(self) -> None:
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        initial = CreativeAssessmentBatch(
            criteria=[self.criterion(criterion_id, 3) for criterion_id in ids],
            stop_hold_flags=[
                {
                    "flag_id": "unsupported_material_claim",
                    "issue": "The ad makes an unsupported material claim.",
                    "evidence": [
                        {
                            "start_seconds": 4.0,
                            "end_seconds": 6.0,
                            "observation": "The ad says the product cures the condition.",
                        }
                    ],
                }
            ],
        )
        second = CreativeAssessmentBatch(
            criteria=[],
            stop_hold_flags=[
                {
                    "flag_id": "unsupported_material_claim",
                    "issue": "The claim is qualified and supported.",
                    "evidence": [
                        {
                            "start_seconds": 4.0,
                            "end_seconds": 6.0,
                            "observation": "The ad includes a qualification.",
                        }
                    ],
                }
            ],
        )

        class Provider:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_creative_assessment(
                self,
                prompt: str,
                video_path: Path,
            ) -> CreativeAssessmentBatch:
                del prompt, video_path
                self.calls += 1
                return initial if self.calls == 1 else second

        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            Provider(),
        )

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        stop_hold_flags = result.measured_values["stop_hold_flags"]
        self.assertEqual(len(stop_hold_flags), 2)
        original = next(
            flag
            for flag in stop_hold_flags
            if flag["verification_source"] == "original"
        )
        second_pass = next(
            flag
            for flag in stop_hold_flags
            if flag["verification_source"] == "second_pass"
        )
        self.assertTrue(original["human_verification_required"])
        self.assertEqual(original["verification_status"], "disagreed")
        self.assertEqual(second_pass["verification_status"], "disagreed")

    async def test_unavailable_rubric_version_makes_creative_check_incomplete(self) -> None:
        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            MockCreativeProvider(CreativeAssessmentBatch(criteria=[])),
            rubric_version=99,
        )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.error_code, "RUBRIC_CONFIGURATION_INVALID")
        self.assertEqual(result.measured_values["criteria"], [])

    async def test_brand_film_leaves_emotion_and_craft_to_creative_director(self) -> None:
        self.project.video_type = "brand_film"
        ids = ("emotion", "story", "brand_fit", "craft", "one_memorable_idea", "ending")
        items = []
        for criterion_id in ids:
            is_director_marked = criterion_id in {"emotion", "craft"}
            items.append(
                self.criterion(
                    criterion_id,
                    None if is_director_marked else 3,
                    question="What should the viewer feel here?" if criterion_id == "emotion" else "Does each craft choice support the intended feeling?",
                    director_moment=is_director_marked,
                )
            )
        provider = MockCreativeProvider(CreativeAssessmentBatch(criteria=items))

        result = await run_creative_effectiveness(self.video_path, 90.0, self.project, provider)

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.measured_values["score"], 75.0)
        self.assertEqual(result.measured_values["coverage"]["scored_weight"], 55)
        self.assertEqual(result.measured_values["coverage"]["percent"], 55.0)
        emotion = next(item for item in result.measured_values["criteria"] if item["criterion_id"] == "emotion")
        craft = next(item for item in result.measured_values["criteria"] if item["criterion_id"] == "craft")
        self.assertIsNone(emotion["rating"])
        self.assertIsNone(craft["rating"])
        self.assertEqual(emotion["assessment_status"], "awaiting_creative_director")
        self.assertTrue(emotion["question"])

        updated = apply_creative_director_marks(
            result.measured_values,
            [
                {
                    "criterion_id": "emotion",
                    "rating": 4,
                    "not_applicable": False,
                    "reason": None,
                    "suggested_fix": "Strengthen the build to the emotional peak.",
                },
                {
                    "criterion_id": "craft",
                    "rating": None,
                    "not_applicable": True,
                    "reason": "Craft was explicitly outside this rough-cut review.",
                    "suggested_fix": None,
                },
            ],
        )
        self.assertEqual(updated.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(updated.measured_values["coverage"]["percent"], 100)
        self.assertEqual(updated.measured_values["coverage"]["applicable_weight"], 80)
        self.assertEqual(updated.measured_values["score"], 82.8125)

    async def test_missing_criterion_is_unassessed_and_excluded_from_score(self) -> None:
        ids = ("hook", "offer_and_benefit", "proof", "call_to_action", "pace", "sound_on_and_sound_off")
        provider = MockCreativeProvider(
            CreativeAssessmentBatch(criteria=[self.criterion(criterion_id, 4) for criterion_id in ids])
        )

        result = await run_creative_effectiveness(self.video_path, 20.0, self.project, provider)

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(result.measured_values["score"], 100)
        self.assertEqual(result.measured_values["coverage"]["percent"], 95)
        self.assertEqual(result.measured_values["unassessed_criteria"][0]["criterion_id"], "early_branding")

    async def test_inapplicable_criterion_is_removed_from_coverage_denominator(self) -> None:
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        items = [
            self.criterion(
                criterion_id,
                None if criterion_id == "proof" else 4,
                applicable=criterion_id != "proof",
            )
            for criterion_id in ids
        ]
        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            MockCreativeProvider(CreativeAssessmentBatch(criteria=items)),
        )
        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual(result.measured_values["coverage"]["applicable_weight"], 85)
        self.assertEqual(result.measured_values["coverage"]["percent"], 100)

    async def test_no_scored_applicable_criteria_remains_incomplete(self) -> None:
        ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )
        result = await run_creative_effectiveness(
            self.video_path,
            20.0,
            self.project,
            MockCreativeProvider(
                CreativeAssessmentBatch(
                    criteria=[
                        self.criterion(criterion_id, None, applicable=False)
                        for criterion_id in ids
                    ]
                )
            ),
        )
        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertIsNone(result.measured_values["score"])
        self.assertEqual(result.measured_values["coverage"]["percent"], 100)
        self.assertIn("No applicable criteria were scored.", result.measured_values["assessment_issues"])

    async def test_meta_weights_follow_objective_and_preserve_lead_and_traffic_defaults(self) -> None:
        cases = {
            "Awareness": ("awareness", [20, 15, 10, 5, 25, 15, 10]),
            "Sales or conversions": ("sales", [15, 20, 20, 20, 10, 5, 10]),
            "Retargeting": ("retargeting", [10, 15, 25, 25, 10, 5, 10]),
            "App installs": ("app_install", [20, 20, 15, 20, 10, 5, 10]),
            "Lead generation": ("leads", [25, 20, 15, 15, 5, 10, 10]),
            "Traffic": ("leads", [25, 20, 15, 15, 5, 10, 10]),
        }
        criterion_ids = (
            "hook",
            "offer_and_benefit",
            "proof",
            "call_to_action",
            "early_branding",
            "pace",
            "sound_on_and_sound_off",
        )

        for objective, (expected_profile, expected_weights) in cases.items():
            with self.subTest(objective=objective):
                self.project.objective = objective
                result = await run_creative_effectiveness(
                    self.video_path,
                    20.0,
                    self.project,
                    MockCreativeProvider(CreativeAssessmentBatch(criteria=[])),
                )
                criteria = result.measured_values["criteria"]
                self.assertEqual(
                    [item["weight"] for item in criteria],
                    expected_weights,
                )
                self.assertEqual(
                    [item["criterion_id"] for item in criteria],
                    list(criterion_ids),
                )
                self.assertEqual(sum(expected_weights), 100)
                self.assertEqual(result.measured_values["objective_profile"], expected_profile)
