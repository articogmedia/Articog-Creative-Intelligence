from pathlib import Path
from types import SimpleNamespace
import unittest

from app.schemas.reviews import TechnicalCheckStatus
from app.services.ai.attention_risk import build_attention_risk_prompt, run_attention_risk
from app.services.ai.providers import AttentionRiskBatch, AttentionRiskNote


class AttentionRiskTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.project = SimpleNamespace(
            video_type="meta_ad",
            objective="Sales",
            audience="First-time buyers",
            platform_placement="Instagram Reels",
            territory="India",
            language="Hindi",
        )

    def batch(self) -> AttentionRiskBatch:
        return AttentionRiskBatch(
            notes=[
                AttentionRiskNote(
                    dimension="hook_timing",
                    assessment="attention_risk",
                    start_seconds=0.0,
                    end_seconds=2.0,
                    observation="The product benefit appears after the opening shot.",
                ),
                AttentionRiskNote(
                    dimension="information_density",
                    assessment="unclear",
                    start_seconds=2.0,
                    end_seconds=4.0,
                    observation="Several claims arrive close together.",
                ),
                AttentionRiskNote(
                    dimension="repetitive_beats",
                    assessment="potential_strength",
                    start_seconds=4.0,
                    end_seconds=6.0,
                    observation="The repeated visual motif reinforces the message.",
                ),
                AttentionRiskNote(
                    dimension="payoff",
                    assessment="potential_strength",
                    start_seconds=7.0,
                    end_seconds=9.0,
                    observation="The ending resolves the opening setup.",
                ),
                AttentionRiskNote(
                    dimension="share_rewatch",
                    assessment="unclear",
                    start_seconds=8.0,
                    end_seconds=10.0,
                    observation="The final detail may reward a second look, but is not essential to understand the message.",
                ),
            ]
        )

    async def test_attention_notes_cover_dimensions_and_remain_qualitative(self) -> None:
        expected = self.batch()

        class Provider:
            async def generate_attention_risk(self, prompt: str, video_path: Path) -> AttentionRiskBatch:
                self.prompt = prompt
                self.video_path = video_path
                return expected

        provider = Provider()
        result = await run_attention_risk(Path("video.mp4"), 10.0, self.project, provider)

        self.assertEqual(result.status, TechnicalCheckStatus.COMPLETE)
        self.assertEqual({note.dimension for note in result.notes}, {
            "hook_timing",
            "information_density",
            "repetitive_beats",
            "payoff",
            "share_rewatch",
        })
        self.assertTrue(result.as_check_result()["measured_values"]["qualitative_only"])
        self.assertNotIn("score", result.as_check_result()["measured_values"])
        self.assertIn("Do not produce a virality score, probability, predicted views", provider.prompt)
        self.assertEqual(provider.video_path, Path("video.mp4"))

    def test_attention_prompt_covers_the_specified_editorial_dimensions(self) -> None:
        prompt = build_attention_risk_prompt(self.project, 10.0)

        for dimension in (
            "hook_timing",
            "information_density",
            "repetitive_beats",
            "payoff",
            "share_rewatch",
        ):
            self.assertIn(dimension, prompt)
        self.assertIn("not audience research", prompt)
        self.assertIn("Do not produce a virality score, probability, predicted views", prompt)

    async def test_missing_attention_dimension_keeps_valid_notes_but_marks_check_incomplete(self) -> None:
        batch = self.batch()
        duplicate_notes = [*batch.notes[:4], batch.notes[0], batch.notes[3]]

        class Provider:
            async def generate_attention_risk(self, prompt: str, video_path: Path) -> AttentionRiskBatch:
                del prompt, video_path
                return AttentionRiskBatch(notes=duplicate_notes)

        result = await run_attention_risk(
            Path("video.mp4"),
            10.0,
            self.project,
            Provider(),
        )

        self.assertEqual(result.status, TechnicalCheckStatus.INCOMPLETE)
        self.assertEqual(len(result.notes), 6)
        self.assertIn("share_rewatch", result.message)


if __name__ == "__main__":
    unittest.main()
