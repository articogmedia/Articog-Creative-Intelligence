import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

from app.core.config import Settings
from app.db.models import FilmScene, Project
from app.schemas.reviews import (
    Evidence,
    EvidenceClass,
    FilmTakeObservations,
    FilmTakeRead,
    FindingSeverity,
)
from app.services.ai.costs import CostMeteringUnavailable
from app.services.ai.providers import (
    AIProviderInvalidResponse,
    AIProviderTimeout,
    FindingBatch,
    FindingOutput,
    ProviderImage,
)
from app.services.media.ffmpeg import TimestampedFrame
from app.services.film_review import (
    film_continuity_conflicts,
    film_pass_cache_hash,
    film_scene_content_hash,
    plan_film_passes,
    process_film_story_pass,
    run_film_review_passes,
    _validate_film_visual_continuity_findings,
    _verify_film_blockers,
)
from app.services.film_daily_footage import compare_film_takes
from app.services.film_screenplay import parse_screenplay_scenes
from app.services.ai.visual_review import _extract_document_text


class MemoryFilmResponseCache:
    values: dict[tuple[tuple[str, object], ...], dict] = {}

    def __init__(self, session) -> None:
        del session

    def lookup(self, **key):
        return self.values.get(tuple(sorted(key.items())))

    def save(self, *, response_json, **key):
        self.values[tuple(sorted(key.items()))] = response_json

    def discard(self, **key):
        self.values.pop(tuple(sorted(key.items())), None)


class FilmReviewServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        MemoryFilmResponseCache.values.clear()
        self.cache_patch = patch(
            "app.services.film_review.AIResponseCacheStore",
            MemoryFilmResponseCache,
        )
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)

    def test_fdx_screenplay_text_is_extracted_from_script_markup(self) -> None:
        screenplay = (
            b"<FinalDraft><Content><Paragraph><Text>INT. ROOM - DAY</Text>"
            b"</Paragraph><Paragraph><Text>Someone enters.</Text></Paragraph></Content></FinalDraft>"
        )

        text = _extract_document_text(screenplay, ".fdx")

        self.assertIn("INT. ROOM - DAY", text)
        self.assertIn("Someone enters.", text)

    def test_screenplay_parser_indexes_scene_heading_and_explicit_mentions(self) -> None:
        screenplay = (
            "INT. APARTMENT - KITCHEN - NIGHT\n"
            "MAYA enters wearing a red jacket. She picks up the phone and keys.\n"
            "EXT. CITY STREET - DAY\n"
            "Maya runs past a bus.\n"
        )

        scenes = parse_screenplay_scenes(screenplay)

        self.assertEqual(len(scenes), 2)
        self.assertEqual(scenes[0].scene_id, "scene_001")
        self.assertEqual(scenes[0].location, "APARTMENT - KITCHEN")
        self.assertEqual(scenes[0].props, ["keys", "phone"])
        self.assertEqual(scenes[0].costume, ["jacket"])
        self.assertEqual(scenes[1].location, "CITY STREET")
        self.assertEqual(scenes[1].props, [])
        self.assertEqual(scenes[1].costume, [])

    def test_screenplay_parser_does_not_invent_scenes_without_scene_headings(self) -> None:
        self.assertEqual(
            parse_screenplay_scenes("A story without formatted scene headings."),
            [],
        )

    def test_take_differences_keep_visual_checks_incomplete_and_text_diff_deterministic(self) -> None:
        now = datetime.now(timezone.utc)
        takes = [
            FilmTakeRead(
                asset_id=UUID("00000000-0000-0000-0000-000000000001"),
                scene_id="scene-01",
                take_number=1,
                original_filename="take-1.mp4",
                observations=FilmTakeObservations(
                    props=["phone"],
                    hair="long",
                    costume=["jacket"],
                    eye_line="center",
                    screen_direction="left",
                    dialogue="Hello there.",
                ),
                created_at=now,
            ),
            FilmTakeRead(
                asset_id=UUID("00000000-0000-0000-0000-000000000002"),
                scene_id="scene-01",
                take_number=2,
                original_filename="take-2.mp4",
                observations=FilmTakeObservations(
                    props=["phone"],
                    hair="short",
                    costume=["jacket"],
                    eye_line="center",
                    screen_direction="left",
                    dialogue="Hello, there.",
                ),
                created_at=now,
            ),
        ]

        differences, checks = compare_film_takes(
            "scene-01",
            {
                "props": ["phone"],
                "costume": ["jacket"],
                "screen_direction": "left",
                "action_state": {"hair": "long", "eye_line": "center", "dialogue": "Hello there."},
            },
            takes,
        )

        adjacent_differences = [
            difference
            for difference in differences
            if difference.previous_take_number == 1
        ]
        self.assertEqual(
            {difference.field for difference in adjacent_differences},
            {"hair", "dialogue"},
        )
        by_field = {difference.field: difference for difference in adjacent_differences}
        self.assertEqual(by_field["hair"].status.value, "incomplete")
        self.assertTrue(by_field["hair"].needs_visual_review)
        self.assertEqual(by_field["dialogue"].status.value, "complete")
        self.assertFalse(by_field["dialogue"].needs_visual_review)
        self.assertTrue(any(check.field == "hair" and check.status.value == "incomplete" for check in checks))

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

    def test_film_cache_fingerprint_includes_model_prompt_rubric_and_project(self) -> None:
        scene = FilmScene(
            scene_id="scene-01",
            story_order=0,
            content_hash="content-hash",
            data_json={"summary": "A character enters."},
        )

        baseline = film_pass_cache_hash(
            scene,
            "story",
            model_label="local-model-a",
            rubric_version=1,
            project_context_hash="project-a",
        )

        self.assertNotEqual(
            baseline,
            film_pass_cache_hash(
                scene,
                "story",
                model_label="local-model-b",
                rubric_version=1,
                project_context_hash="project-a",
            ),
        )
        self.assertNotEqual(
            baseline,
            film_pass_cache_hash(
                scene,
                "story",
                model_label="local-model-a",
                rubric_version=2,
                project_context_hash="project-a",
            ),
        )
        self.assertNotEqual(
            baseline,
            film_pass_cache_hash(
                scene,
                "story",
                model_label="local-model-a",
                rubric_version=1,
                project_context_hash="project-b",
            ),
        )
        self.assertNotEqual(
            film_pass_cache_hash(
                scene,
                "shot",
                model_label="local-model-a",
                rubric_version=1,
                source_content_hash="video-a",
            ),
            film_pass_cache_hash(
                scene,
                "shot",
                model_label="local-model-a",
                rubric_version=1,
                source_content_hash="video-b",
            ),
        )

    def test_unconfigured_local_film_provider_leaves_both_passes_incomplete(self) -> None:
        scene, _, job, session = self._film_fixture()

        settings = Settings(
            ai_provider="local",
            local_ai_base_url="",
            local_ai_model="",
        )
        with TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"fixture")
            frame_path = Path(directory) / "frame.jpg"
            frame_path.write_bytes(b"fixture")
            with patch(
                "app.services.film_review.extract_timestamped_frames",
                return_value=[TimestampedFrame(timestamp_seconds=5.0, path=frame_path)],
            ):
                outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        10.0,
                        settings=settings,
                    )
                )

        self.assertEqual(
            [check["status"] for check in outcome.checks],
            ["incomplete", "incomplete", "incomplete"],
        )
        self.assertEqual(
            {check["error_code"] for check in outcome.checks},
            {"LOCAL_AI_NOT_CONFIGURED"},
        )
        self.assertIsNone(scene.story_pass_hash)

    def test_gemini_film_passes_do_not_call_provider_without_pricing(self) -> None:
        _, _, job, session = self._film_fixture()

        class NeverCalledProvider:
            async def generate_findings(self, prompt, images=(), references=()):
                raise AssertionError("paid provider must not be called without pricing")

        settings = Settings(
            ai_provider="gemini",
            gemini_api_key="test-key",
            gemini_model_prices_json="",
        )
        with TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"fixture")
            frame_path = Path(directory) / "frame.jpg"
            frame_path.write_bytes(b"fixture")
            with (
                patch(
                    "app.services.film_review.before_paid_call",
                    side_effect=CostMeteringUnavailable(
                        "Pricing not configured for the selected Gemini model."
                    ),
                ),
                patch(
                    "app.services.film_review.extract_timestamped_frames",
                    return_value=[TimestampedFrame(timestamp_seconds=5.0, path=frame_path)],
                ),
            ):
                outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        10.0,
                        provider=NeverCalledProvider(),
                        settings=settings,
                    )
                )

        self.assertEqual(
            [check["status"] for check in outcome.checks],
            ["incomplete", "incomplete", "incomplete"],
        )
        self.assertEqual(
            {check["error_code"] for check in outcome.checks},
            {"PRICING_NOT_CONFIGURED"},
        )

    def test_local_two_pass_review_validates_evidence_and_reuses_unchanged_scenes(self) -> None:
        scene, _, job, session = self._film_fixture()

        class FakeProvider:
            def __init__(self) -> None:
                self.calls: list[tuple[str, tuple[ProviderImage, ...]]] = []

            async def generate_findings(self, prompt, images=(), references=()):
                self.calls.append((prompt, tuple(images)))
                if images:
                    evidence = Evidence(
                        start_seconds=images[0].timestamp_seconds,
                        end_seconds=images[0].timestamp_seconds,
                        evidence_type="film_original_frame",
                        evidence_class=EvidenceClass.MODEL_OBSERVATION,
                        quote_or_observation="scene-01: fixture frame observation",
                    )
                    code = "FILM_SHOT_FIXTURE"
                else:
                    evidence = Evidence(
                        start_seconds=0,
                        end_seconds=10,
                        evidence_type="film_scene_summary",
                        evidence_class=EvidenceClass.MODEL_OBSERVATION,
                        quote_or_observation="scene-01: fixture story observation",
                    )
                    code = "FILM_STORY_FIXTURE"
                return FindingBatch(
                    findings=[
                        FindingOutput(
                            code=code,
                            severity=FindingSeverity.SHOULD_FIX,
                            title="Fixture finding",
                            description="A fixture-only observation.",
                            suggested_fix="Ask a person to review this moment.",
                            confidence=0.5,
                            evidence=[evidence],
                        )
                    ]
                )

        provider = FakeProvider()
        settings = Settings(
            ai_provider="local",
            local_ai_base_url="http://127.0.0.1:1234/v1",
            local_ai_model="fixture-model",
        )
        with TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"fixture")
            frame_path = Path(directory) / "frame.jpg"
            frame_path.write_bytes(b"fixture")
            with patch(
                "app.services.film_review.extract_timestamped_frames",
                return_value=[TimestampedFrame(timestamp_seconds=5.0, path=frame_path)],
            ):
                outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        10.0,
                        provider=provider,
                        settings=settings,
                    )
                )
                cached_outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        10.0,
                        provider=provider,
                        settings=settings,
                    )
                )

        self.assertEqual(
            [check["status"] for check in outcome.checks],
            ["complete", "complete", "incomplete"],
        )
        self.assertEqual([finding.code for finding in outcome.findings], ["FILM_STORY_FIXTURE", "FILM_SHOT_FIXTURE"])
        self.assertTrue(all(finding.human_verification_required for finding in outcome.findings))
        self.assertTrue(all(finding.verification_status == "incomplete" for finding in outcome.findings))
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(
            [check["status"] for check in cached_outcome.checks],
            ["complete", "complete", "incomplete"],
        )
        self.assertEqual(len(provider.calls), 2)
        self.assertIsNotNone(scene.story_pass_hash)
        self.assertIsNotNone(scene.shot_pass_hash)

    def test_only_overlapping_chunks_with_changed_scene_content_are_reprocessed(self) -> None:
        _, _, job, session = self._film_fixture(scene_count=12)

        class EmptyProvider:
            def __init__(self) -> None:
                self.calls: list[tuple[str, int]] = []

            async def generate_findings(self, prompt, images=(), references=()):
                self.calls.append((prompt, len(images)))
                return FindingBatch(findings=[])

        provider = EmptyProvider()
        settings = Settings(
            ai_provider="local",
            local_ai_base_url="http://127.0.0.1:1234/v1",
            local_ai_model="fixture-model",
        )
        with TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"fixture video")
            frame_path = Path(directory) / "frame.jpg"
            frame_path.write_bytes(b"fixture frame")

            def extract_frames(path, output_directory, duration, max_frames, timestamps_seconds):
                del path, output_directory, duration, max_frames
                return [
                    TimestampedFrame(timestamp_seconds=round(timestamp, 3), path=frame_path)
                    for timestamp in timestamps_seconds
                ]

            with patch(
                "app.services.film_review.extract_timestamped_frames",
                side_effect=extract_frames,
            ):
                first = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        120.0,
                        provider=provider,
                        settings=settings,
                    )
                )
                cached = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        120.0,
                        provider=provider,
                        settings=settings,
                    )
                )
                changed_scene = session.scenes[5]
                changed_scene.data_json["summary"] = "The character returns with a new object."
                changed_scene.content_hash = film_scene_content_hash(changed_scene.data_json)
                changed = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        120.0,
                        provider=provider,
                        settings=settings,
                    )
                )

        self.assertEqual(
            [check["status"] for check in first.checks],
            ["complete", "complete", "incomplete"],
        )
        self.assertEqual(
            [check["status"] for check in cached.checks],
            ["complete", "complete", "incomplete"],
        )
        self.assertEqual(
            [check["status"] for check in changed.checks],
            ["complete", "complete", "incomplete"],
        )
        self.assertEqual(len(provider.calls), 6)
        self.assertEqual(
            [call[1] for call in provider.calls],
            [0, 0, 10, 3, 0, 10],
        )
        self.assertIn("Adjacent story-scene pairs to compare", provider.calls[2][0])

    def test_visual_continuity_findings_must_cite_two_adjacent_story_scenes(self) -> None:
        finding = FindingOutput(
            code="FILM_SHOT_VISUAL_CONTINUITY_COSTUME",
            severity=FindingSeverity.SHOULD_FIX,
            title="Possible costume mismatch",
            description="The visible costume appears different between adjacent scenes.",
            suggested_fix="Ask a script supervisor to compare the scenes.",
            confidence=0.6,
            evidence=[
                Evidence(
                    start_seconds=1,
                    end_seconds=1,
                    evidence_type="film_original_frame",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                    quote_or_observation="scene-01: jacket is dark.",
                ),
                Evidence(
                    start_seconds=2,
                    end_seconds=2,
                    evidence_type="film_original_frame",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                    quote_or_observation="scene-02: jacket is light.",
                ),
            ],
        )
        evidence_references = {(1.0, 1.0): "scene-01", (2.0, 2.0): "scene-02"}

        validated = _validate_film_visual_continuity_findings(
            [finding],
            evidence_references=evidence_references,
            adjacent_scene_pairs=[("scene-01", "scene-02")],
        )

        self.assertEqual(validated, [finding])
        with self.assertRaises(AIProviderInvalidResponse):
            _validate_film_visual_continuity_findings(
                [finding],
                evidence_references=evidence_references,
                adjacent_scene_pairs=[("scene-01", "scene-03")],
            )

    def test_suspected_must_fix_blocker_gets_second_pass_and_fails_closed(self) -> None:
        _, _, job, session = self._film_fixture()

        class BlockerProvider:
            def __init__(self) -> None:
                self.calls: list[str] = []

            async def generate_findings(self, prompt, images=(), references=()):
                self.calls.append(prompt)
                if "Verify this suspected must-fix blocker" in prompt:
                    raise AIProviderTimeout()
                if not images:
                    return FindingBatch(findings=[])
                evidence = Evidence(
                    start_seconds=images[0].timestamp_seconds,
                    end_seconds=images[0].timestamp_seconds,
                    evidence_type="film_original_frame",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                    quote_or_observation="scene-01: fixture blocker observation",
                )
                return FindingBatch(
                    findings=[
                        FindingOutput(
                            code="FILM_SHOT_SUSPECTED_BLOCKER",
                            severity=FindingSeverity.MUST_FIX,
                            title="Suspected blocker",
                            description="A fixture-only suspected blocker.",
                            suggested_fix="Ask a person to inspect this frame.",
                            confidence=0.8,
                            evidence=[evidence],
                        )
                    ]
                )

        provider = BlockerProvider()
        settings = Settings(
            ai_provider="local",
            local_ai_base_url="http://127.0.0.1:1234/v1",
            local_ai_model="fixture-model",
        )
        with TemporaryDirectory() as directory:
            video_path = Path(directory) / "video.mp4"
            video_path.write_bytes(b"fixture video")
            frame_path = Path(directory) / "frame.jpg"
            frame_path.write_bytes(b"fixture frame")
            with patch(
                "app.services.film_review.extract_timestamped_frames",
                return_value=[TimestampedFrame(timestamp_seconds=5.0, path=frame_path)],
            ):
                outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        10.0,
                        provider=provider,
                        settings=settings,
                    )
                )

        shot_check = next(
            check for check in outcome.checks if check["check_id"] == "film_scene_shot_pass"
        )
        self.assertEqual(shot_check["status"], "incomplete")
        self.assertEqual(shot_check["error_code"], "AI_PROVIDER_TIMEOUT")
        self.assertEqual(len(provider.calls), 3)
        self.assertTrue(outcome.findings[0].human_verification_required)
        self.assertEqual(outcome.findings[0].verification_status, "incomplete")

    def test_second_pass_cannot_change_a_blockers_evidence_reference(self) -> None:
        _, _, job, session = self._film_fixture(scene_count=2)
        first_scene, second_scene = session.scenes
        candidate = FindingOutput(
            code="FILM_STORY_CONTINUITY",
            severity=FindingSeverity.MUST_FIX,
            title="Suspected blocker",
            description="A fixture-only suspected blocker.",
            suggested_fix="Ask a person to inspect this scene.",
            confidence=0.8,
            evidence=[
                Evidence(
                    start_seconds=0,
                    end_seconds=10,
                    evidence_type="film_scene_summary",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                    quote_or_observation="scene-01: fixture evidence",
                )
            ],
        )

        class WrongEvidenceProvider:
            async def generate_findings(self, prompt, images=(), references=()):
                del prompt, images, references
                return FindingBatch(
                    findings=[
                        FindingOutput(
                            code="FILM_STORY_CONTINUITY",
                            severity=FindingSeverity.MUST_FIX,
                            title="Suspected blocker",
                            description="Confirmed against different scene evidence.",
                            suggested_fix="Ask a person to inspect this scene.",
                            confidence=0.8,
                            evidence=[
                                Evidence(
                                    start_seconds=10,
                                    end_seconds=20,
                                    evidence_type="film_scene_summary",
                                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                                    quote_or_observation="scene-02: different evidence",
                                )
                            ],
                        )
                    ]
                )

        settings = Settings(
            ai_provider="local",
            local_ai_base_url="http://127.0.0.1:1234/v1",
            local_ai_model="fixture-model",
        )
        verified, _, error = asyncio.run(
            _verify_film_blockers(
                session,
                job,
                [first_scene, second_scene],
                pass_name="story",
                model_label="fixture-model",
                project_context_hash="fixture-project",
                source_content_hash="",
                images=(),
                settings=settings,
                provider=WrongEvidenceProvider(),
                findings=[candidate],
                evidence_references={
                    (0.0, 10.0): first_scene.scene_id,
                    (10.0, 20.0): second_scene.scene_id,
                },
            )
        )

        self.assertEqual(error[0], "AI_PROVIDER_INVALID_RESPONSE")
        self.assertEqual(verified[0].verification_status, "incomplete")
        self.assertFalse(MemoryFilmResponseCache.values)

    @staticmethod
    def _film_fixture(scene_count: int = 1):
        scenes = []
        for index in range(scene_count):
            start = float(index * 10)
            data = {
                "summary": f"Character enters scene {index + 1}.",
                "screen_time_start_seconds": start,
                "screen_time_end_seconds": start + 10,
                "source_pts_start_seconds": start + 1,
                "source_pts_end_seconds": start + 9,
                "continuity_start": {},
                "continuity_end": {},
            }
            scenes.append(
                FilmScene(
                    workspace_id="workspace-a",
                    project_id="project-a",
                    scene_id=f"scene-{index + 1:02}",
                    story_order=index,
                    content_hash=film_scene_content_hash(data),
                    story_pass_hash=None,
                    shot_pass_hash=None,
                    data_json=data,
                )
            )
        project = Project(
            workspace_id="workspace-a",
            idempotency_key="film-fixture-project",
            name="Fixture film",
            video_type="feature_film",
            objective="Tell a story",
            audience="General",
            platform_placement="cinema",
            territory="US",
            language="en",
            production_stage="rough_cut",
            creative_brief="Fixture only",
        )

        class FakeResult:
            def __init__(self, rows) -> None:
                self.rows = rows

            def all(self):
                return self.rows

        class FakeSession:
            def __init__(self) -> None:
                self.scenes = scenes

            def scalars(self, statement):
                del statement
                return FakeResult(self.scenes)

            def scalar(self, statement):
                del statement
                return project

            def commit(self):
                return None

        class FakeJob:
            workspace_id = "workspace-a"
            project_id = "project-a"
            rubric_version = 1

        return scenes[0], project, FakeJob(), FakeSession()


if __name__ == "__main__":
    unittest.main()
