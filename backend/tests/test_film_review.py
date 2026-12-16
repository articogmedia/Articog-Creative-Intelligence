import unittest

from app.db.models import FilmScene
from app.services.film_review import (
    film_continuity_conflicts,
    film_scene_content_hash,
    plan_film_passes,
    process_film_story_pass,
)
from app.services.ai.visual_review import _extract_document_text


class FilmReviewServiceTests(unittest.TestCase):
    def test_fdx_screenplay_text_is_extracted_from_script_markup(self) -> None:
        screenplay = (
            b"<FinalDraft><Content><Paragraph><Text>INT. ROOM - DAY</Text>"
            b"</Paragraph><Paragraph><Text>Someone enters.</Text></Paragraph></Content></FinalDraft>"
        )

        text = _extract_document_text(screenplay, ".fdx")

        self.assertIn("INT. ROOM - DAY", text)
        self.assertIn("Someone enters.", text)

    def test_hash_and_overlapping_pass_plan_only_include_changed_story_chunks(self) -> None:
        scenes = [
            FilmScene(
                scene_id=f"scene-{index:02}",
                story_order=index,
                content_hash=film_scene_content_hash({"summary": f"Scene {index}"}),
                story_pass_hash=None,
                shot_pass_hash=None,
                data_json={"summary": f"Scene {index}"},
            )
            for index in range(12)
        ]
        for scene in scenes:
            scene.story_pass_hash = scene.content_hash
        scenes[5].content_hash = "changed"

        plan = plan_film_passes(scenes)

        self.assertEqual(plan["changed_story_scene_ids"], ["scene-05"])
        self.assertEqual(plan["story_chunks"], [["scene-00", "scene-01", "scene-02", "scene-03", "scene-04", "scene-05", "scene-06", "scene-07", "scene-08", "scene-09"]])
        self.assertEqual(plan["changed_shot_scene_ids"], [f"scene-{index:02}" for index in range(12)])
        self.assertEqual(film_scene_content_hash({"b": 2, "a": 1}), film_scene_content_hash({"a": 1, "b": 2}))

    def test_continuity_ledger_compares_story_order_and_keeps_evidence(self) -> None:
        later = FilmScene(
            scene_id="later",
            story_order=20,
            content_hash="b",
            data_json={"continuity_start": {"key": "changed"}, "continuity_end": {}},
        )
        earlier = FilmScene(
            scene_id="earlier",
            story_order=10,
            content_hash="a",
            data_json={"continuity_start": {}, "continuity_end": {"key": "expected"}},
        )

        conflicts = film_continuity_conflicts([later, earlier])

        self.assertEqual(
            conflicts,
            [
                {
                    "continuity_key": "key",
                    "previous_scene_id": "earlier",
                    "current_scene_id": "later",
                    "previous_end_state": "expected",
                    "current_start_state": "changed",
                }
            ],
        )

    def test_film_story_and_shot_checks_stay_incomplete_without_real_review(self) -> None:
        scene = FilmScene(
            workspace_id="workspace-a",
            project_id="project-a",
            scene_id="scene-01",
            story_order=0,
            content_hash="source-hash",
            data_json={"summary": "A character enters.", "continuity_start": {}, "continuity_end": {}},
        )

        class FakeResult:
            def all(self):
                return [scene]

        class FakeSession:
            def scalars(self, statement):
                del statement
                return FakeResult()

        class FakeJob:
            workspace_id = "workspace-a"
            project_id = "project-a"

        checks = process_film_story_pass(FakeSession(), FakeJob())

        self.assertEqual([check["status"] for check in checks], ["incomplete", "incomplete"])
        self.assertEqual(checks[0]["error_code"], "FILM_STORY_PASS_NOT_RUN")
        self.assertEqual(checks[1]["error_code"], "FILM_HIGH_DETAIL_PASS_NOT_RUN")
        self.assertIsNone(scene.story_pass_hash)


if __name__ == "__main__":
    unittest.main()
