from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from celery import Celery
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import Asset, EvidenceRecord, FilmScene, Finding, Project, ReviewJob
from app.schemas.reviews import (
    AssetCategory,
    Evidence,
    EvidenceClass,
    FindingSeverity,
    JobStatus,
    TechnicalCheckStatus,
    VideoType,
)
from app.services.ai.providers import FindingOutput
from app.services.ai.creative_effectiveness import CreativeEffectivenessOutcome
from app.services.ai.attention_risk import AttentionRiskOutcome
from app.services.ai.costs import ReviewJobCostTracker
from app.services.ai.full_video_review import (
    FullVideoAssessmentOutcome,
    FullVideoCheckOutcome,
    FullVideoReviewOutcome,
)
from app.services.ai.visual_review import (
    VisualCheckOutcome,
    VisualReviewOutcome,
    VisualReviewReference,
)
from app.services.media.ffmpeg import extract_timestamped_frames
from app.services.media.checks import TechnicalChecksReport, TechnicalFindingDraft
from app.services.media.scenes import SceneFramePlan
from video_fixtures import generate_video_fixtures


_test_celery = Celery("articog-test", broker="memory://")
with patch("app.services.jobs.queue.create_celery_app", return_value=_test_celery):
    from app.services.jobs import tasks

_original_session_factory = tasks.SessionLocal


class ReviewJobProcessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if ffmpeg is None or ffprobe is None:
            raise unittest.SkipTest("FFmpeg and ffprobe are required for generated-media job tests.")

        cls.temp_dir = tempfile.TemporaryDirectory(prefix="articog-job-tests-")
        cls.root = Path(cls.temp_dir.name)
        cls.private_root = cls.root / "private"
        cls.private_root.mkdir()
        cls.videos = generate_video_fixtures(cls.root, ffmpeg)
        cls.settings = SimpleNamespace(
            private_storage_dir=str(cls.private_root),
            ffmpeg_bin=ffmpeg,
            ffprobe_bin=ffprobe,
            media_timeout_seconds=30,
            gemini_api_key="",
            gemini_job_cost_limit_usd=2.0,
            effective_gemini_film_cost_limit_usd=2.0,
            model_for_review_mode=lambda review_mode: "test-model",
        )
        cls.engine = create_engine(f"sqlite:///{(cls.root / 'jobs.db').as_posix()}")
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)
        tasks.SessionLocal = cls.session_factory

    @classmethod
    def tearDownClass(cls) -> None:
        tasks.SessionLocal = _original_session_factory
        if hasattr(cls, "engine"):
            cls.engine.dispose()
        if hasattr(cls, "temp_dir"):
            cls.temp_dir.cleanup()

    def setUp(self) -> None:
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)

    def _create_job(
        self,
        source: Path | None,
        video_type: str = VideoType.META_AD.value,
        review_mode: str = "standard",
        platform_placement: str = "Test placement",
        creative_brief: str | None = None,
    ) -> tuple[str, Path]:
        storage_path = self.private_root / "workspace" / str(uuid4()) / "video.mp4"
        storage_path.parent.mkdir(parents=True, exist_ok=True)
        if source is not None:
            shutil.copyfile(source, storage_path)
        with self.session_factory() as session:
            project = Project(
                workspace_id="workspace",
                idempotency_key="project-key-00000001",
                name="Generated fixture",
                video_type=video_type,
                objective="Test objective",
                audience="Test audience",
                platform_placement=platform_placement,
                territory="India",
                language="English",
                production_stage="rough_cut",
                creative_brief=creative_brief,
            )
            session.add(project)
            session.flush()
            asset = Asset(
                workspace_id="workspace",
                project_id=project.id,
                idempotency_key="asset-key-000000001",
                category=AssetCategory.MAIN_VIDEO.value,
                original_filename="generated.mp4",
                storage_key=str(storage_path),
                media_type="video/mp4",
                size_bytes=storage_path.stat().st_size if storage_path.exists() else 0,
                version=1,
                validated=True,
            )
            session.add(asset)
            session.flush()
            job = ReviewJob(
                workspace_id="workspace",
                project_id=project.id,
                main_asset_id=asset.id,
                idempotency_key="job-key-000000001",
                review_mode=review_mode,
            )
            session.add(job)
            session.commit()
            return job.id, storage_path

    def _run_task(self, job_id: str) -> None:
        with (
            patch.object(tasks, "get_settings", return_value=self.settings),
            patch("app.services.ai.visual_review.get_settings", return_value=self.settings),
            patch("app.services.ai.creative_effectiveness.get_settings", return_value=self.settings),
            patch("app.services.ai.full_video_review.get_settings", return_value=self.settings),
            patch(
                "app.services.ai.full_video_review.extract_audio",
                side_effect=RuntimeError("local transcription is mocked as unavailable"),
            ),
            patch(
                "app.services.ai.visual_review.select_scene_frame_times",
                return_value=SceneFramePlan(1, [0.5]),
            ),
            patch(
                "app.services.ai.visual_review.PaddleOCRService",
                return_value=SimpleNamespace(extract_text=AsyncMock(return_value=[])),
            ),
            patch(
                "app.services.ai.visual_review._image_dimensions",
                return_value=(960, 540),
            ),
            patch("app.services.media.checks.get_settings", return_value=self.settings),
            patch("app.services.media.ffmpeg.get_settings", return_value=self.settings),
        ):
            tasks.process_review_job.run(job_id)

    def test_youtube_ad_job_persists_abcd_results_from_the_review_service(self) -> None:
        job_id, _ = self._create_job(
            source=self.videos["clean"],
            video_type=VideoType.YOUTUBE_AD.value,
            platform_placement="In-stream skippable",
            creative_brief="Brand: Acme",
        )
        abcd_check = {
            "check_id": "youtube_abcd",
            "status": "incomplete",
            "message": "ABCD incomplete.",
            "measured_values": {"checks": []},
            "error_code": "YOUTUBE_ABCD_INCOMPLETE",
        }
        with patch.object(
            tasks,
            "run_youtube_abcd_review",
            new=AsyncMock(return_value=abcd_check),
        ) as review:
            self._run_task(job_id)
        review.assert_awaited_once()
        self.assertTrue(review.await_args.kwargs["allow_model"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertIn(abcd_check, job.check_results_json)

    def test_failed_attempt_can_retry_and_redelivery_does_not_duplicate_findings(self) -> None:
        job_id, storage_path = self._create_job(source=None)
        self._run_task(job_id)
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job.status, JobStatus.FAILED.value)
            self.assertEqual(job.error_code, "VIDEO_ASSET_CONTENT_MISSING")
            job.status = JobStatus.QUEUED.value
            job.retry_count = 1
            session.commit()

        shutil.copyfile(self.videos["clean"], storage_path)
        self._run_task(job_id)
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job.status, JobStatus.COMPLETED.value)
            self.assertEqual(job.stage, "completed")
            self.assertEqual(job.progress, 100)
            self.assertTrue(job.check_results_json)
            self.assertTrue(all(result["status"] in {"complete", "incomplete"} for result in job.check_results_json))
            visual_check = next(
                result for result in job.check_results_json if result["check_id"] == "visual_review"
            )
            self.assertEqual(visual_check["status"], "incomplete")
            self.assertEqual(visual_check["error_code"], "VISUAL_CHECKS_INCOMPLETE")
            transcription_check = next(
                result for result in job.check_results_json
                if result["check_id"] == "speech_transcription"
            )
            self.assertEqual(transcription_check["status"], "incomplete")
            self.assertEqual(transcription_check["error_code"], "APPROVED_SCRIPT_MISSING")
            creative_check = next(
                result for result in job.check_results_json if result["check_id"] == "creative_effectiveness"
            )
            self.assertEqual(creative_check["status"], "incomplete")
            self.assertEqual(creative_check["error_code"], "GEMINI_NOT_CONFIGURED")
            finding_count = session.scalar(
                select(func.count(Finding.id)).where(Finding.job_id == job_id)
            )
            self.assertGreater(finding_count, 0)
            findings = session.scalars(select(Finding).where(Finding.job_id == job_id)).all()
            self.assertTrue(all(finding.category == "technical" for finding in findings))
            evidence = session.scalars(
                select(EvidenceRecord).where(EvidenceRecord.finding_id.in_([finding.id for finding in findings]))
            ).all()
            self.assertTrue(evidence)
            self.assertTrue(all(item.evidence_class == "A" for item in evidence))
            self.assertTrue(all(item.end_seconds >= item.start_seconds for item in evidence))

        self._run_task(job_id)
        with self.session_factory() as session:
            repeated_count = session.scalar(
                select(func.count(Finding.id)).where(Finding.job_id == job_id)
            )
            self.assertEqual(repeated_count, finding_count)

    def test_film_worker_stays_incomplete_when_cost_limit_is_reached(self) -> None:
        job_id, _ = self._create_job(
            source=self.videos["clean"],
            video_type="feature_film",
            review_mode="film",
        )
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.cost_micros = 123
            job.cost_limit_micros = 123
            session.add(
                FilmScene(
                    workspace_id=job.workspace_id,
                    project_id=job.project_id,
                    scene_id="scene-01",
                    story_order=0,
                    content_hash="fixture-scene",
                    data_json={
                        "summary": "A character enters.",
                        "screen_time_start_seconds": 0.0,
                        "screen_time_end_seconds": 5.0,
                        "source_pts_start_seconds": 0.0,
                        "source_pts_end_seconds": 5.0,
                    },
                )
            )
            session.commit()

        with (
            patch.object(tasks, "get_settings", return_value=self.settings),
            patch("app.services.film_review.get_settings", return_value=self.settings),
            patch.object(
                tasks,
                "run_film_edit_checks",
                return_value=[
                    {
                        "check_id": "film_audio_gaps",
                        "status": "incomplete",
                        "message": "Fixture audio gap check unavailable.",
                        "measured_values": {},
                        "error_code": "FFMPEG_UNAVAILABLE",
                    },
                    {
                        "check_id": "film_audio_timestamps",
                        "status": "incomplete",
                        "message": "Fixture packet timestamps unavailable.",
                        "measured_values": {},
                        "error_code": "FFPROBE_UNAVAILABLE",
                    },
                    {
                        "check_id": "film_cut_continuity",
                        "status": "incomplete",
                        "message": "Fixture cut continuity unavailable.",
                        "measured_values": {},
                        "error_code": "CUT_DETECTION_FAILED",
                    },
                ],
            ),
            patch.object(
                tasks,
                "run_film_master_checks",
                return_value=[
                    {
                        "check_id": "film_credits_presence",
                        "status": "incomplete",
                        "message": "Credits require human review.",
                        "measured_values": {},
                        "error_code": "CREDITS_REVIEW_REQUIRED",
                    },
                    {
                        "check_id": "film_subtitle_format",
                        "status": "incomplete",
                        "message": "Subtitle format unavailable.",
                        "measured_values": {},
                        "error_code": "SUBTITLE_FORMAT_UNAVAILABLE",
                    },
                    {
                        "check_id": "film_caption_format",
                        "status": "incomplete",
                        "message": "Caption format unavailable.",
                        "measured_values": {},
                        "error_code": "CAPTION_FORMAT_UNAVAILABLE",
                    },
                    {
                        "check_id": "film_subtitle_audio_sync",
                        "status": "incomplete",
                        "message": "Subtitle sync requires review.",
                        "measured_values": {},
                        "error_code": "SUBTITLE_CONTENT_SYNC_REQUIRES_REVIEW",
                    },
                    {
                        "check_id": "film_caption_audio_sync",
                        "status": "incomplete",
                        "message": "Caption sync requires review.",
                        "measured_values": {},
                        "error_code": "CAPTION_CONTENT_SYNC_REQUIRES_REVIEW",
                    },
                    {
                        "check_id": "film_flash_detection",
                        "status": "incomplete",
                        "message": "Flash check is not certification.",
                        "measured_values": {"certification": False},
                        "error_code": "FFMPEG_UNAVAILABLE",
                    },
                ],
            ),
        ):
            tasks.process_review_job.run(job_id)

        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job.status, JobStatus.INCOMPLETE.value)
            self.assertEqual(job.technical_status, "incomplete")
            self.assertEqual(job.cost_micros, 123)
            self.assertEqual(job.error_code, "COST_LIMIT_EXCEEDED")
            self.assertEqual(
                [check["status"] for check in job.check_results_json],
                ["incomplete"] * 12,
            )
            self.assertEqual(
                job.check_results_json[9]["error_code"],
                "COST_LIMIT_EXCEEDED",
            )

    def test_quick_scan_skips_visual_checks_and_records_remaining_checks_incomplete(self) -> None:
        job_id, _ = self._create_job(
            source=self.videos["clean"],
            review_mode="quick_scan",
        )
        with patch.object(
            tasks,
            "run_visual_review",
            side_effect=AssertionError("Quick scan must not run visual review."),
        ):
            self._run_task(job_id)

        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job.status, JobStatus.INCOMPLETE.value)
            self.assertEqual(job.stage, "incomplete")
            self.assertEqual(job.error_code, "QUICK_SCAN_ONLY")
            results = {result["check_id"]: result for result in job.check_results_json}
            self.assertEqual(len(results), len(job.check_results_json))
            self.assertEqual(results["visual_review"]["status"], "incomplete")
            self.assertEqual(results["visual_review"]["error_code"], "QUICK_SCAN_ONLY")
            self.assertEqual(results["attention_risk"]["status"], "incomplete")
            self.assertEqual(
                results["attention_risk"]["error_code"],
                "GEMINI_NOT_CONFIGURED",
            )
            for check_id in (
                "creative_effectiveness",
                "visual_country_details",
                "order_of_events",
                "speech_lip_sync",
                "speech_transcription",
            ):
                with self.subTest(check_id=check_id):
                    self.assertEqual(results[check_id]["status"], "incomplete")

    def test_visual_findings_are_saved_with_model_observation_evidence(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.rubric_version = 7
            session.commit()
        draft = FindingOutput(
            code="VISUAL_TEXT_CROPPED",
            severity=FindingSeverity.SHOULD_FIX,
            title="Text is cropped",
            description="A title is clipped at the right edge.",
            suggested_fix="Reposition the title within the safe area.",
            confidence=0.8,
            evidence=[
                Evidence(
                    start_seconds=1.5,
                    end_seconds=1.5,
                    evidence_type="gemini_frame_observation",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION,
                    quote_or_observation="The title touches the right edge at 1.5 seconds.",
                )
            ],
        )
        outcome = VisualReviewOutcome(
            status=TechnicalCheckStatus.INCOMPLETE,
            message="Visual review incomplete; one focused check failed.",
            error_code="VISUAL_CHECKS_INCOMPLETE",
            findings=[draft],
            checks=[
                VisualCheckOutcome(
                    check_id="visual_characters",
                    status=TechnicalCheckStatus.COMPLETE,
                    message="Character check completed.",
                    error_code=None,
                    finding_count=1,
                    verification_status="reference_backed",
                ),
                VisualCheckOutcome(
                    check_id="visual_objects",
                    status=TechnicalCheckStatus.INCOMPLETE,
                    message="Objects check incomplete.",
                    error_code="GEMINI_TIMEOUT",
                    finding_count=0,
                    verification_status="incomplete",
                ),
            ],
        )
        creative_outcome = CreativeEffectivenessOutcome(
            status=TechnicalCheckStatus.COMPLETE,
            message="Creative effectiveness scored with full coverage.",
            error_code=None,
            measured_values={
                "video_type": "meta_ad",
                "score": 82.5,
                "coverage": {"scored_weight": 100, "applicable_weight": 100, "percent": 100},
                "criteria": [],
                "stop_hold_flags": [],
            },
        )
        full_video_outcome = FullVideoAssessmentOutcome(
            creative_effectiveness=creative_outcome,
            reviewers=FullVideoReviewOutcome(
                order_of_events=FullVideoCheckOutcome(
                    "order_of_events",
                    TechnicalCheckStatus.COMPLETE,
                    "Order-of-events review complete.",
                    None,
                    "reference_backed",
                    [],
                ),
                speech_lip_sync=FullVideoCheckOutcome(
                    "speech_lip_sync",
                    TechnicalCheckStatus.COMPLETE,
                    "Speech and lip-sync review complete.",
                    None,
                    "reference_backed",
                    [],
                ),
            ),
            attention_risk=AttentionRiskOutcome(
                TechnicalCheckStatus.COMPLETE,
                "Attention-risk notes complete.",
                None,
                [],
            ),
        )

        async def return_visual_review(*args, **kwargs):
            del args, kwargs
            return outcome

        async def return_full_video_assessment(*args, **kwargs):
            del args, kwargs
            return full_video_outcome

        with (
            patch.object(tasks, "run_visual_review", side_effect=return_visual_review),
            patch.object(tasks, "run_full_video_assessments", side_effect=return_full_video_assessment),
        ):
            self._run_task(job_id)

        with self.session_factory() as session:
            finding = session.scalar(
                select(Finding).where(Finding.job_id == job_id, Finding.category == "visual")
            )
            self.assertIsNotNone(finding)
            self.assertEqual(finding.code, "VISUAL_TEXT_CROPPED")
            self.assertEqual(finding.confidence, 0.8)
            self.assertEqual(finding.rubric_version, 7)
            evidence = session.scalar(
                select(EvidenceRecord).where(EvidenceRecord.finding_id == finding.id)
            )
            self.assertIsNotNone(evidence)
            self.assertEqual(evidence.evidence_class, "B")
            self.assertEqual(evidence.evidence_type, "gemini_frame_observation")
            self.assertEqual(evidence.start_seconds, 1.5)
            self.assertEqual(evidence.end_seconds, 1.5)

            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job.rubric_version, 7)
            visual_checks = {
                result["check_id"]: result
                for result in job.check_results_json
                if result["check_id"].startswith("visual_")
            }
            self.assertEqual(visual_checks["visual_review"]["status"], "incomplete")
            self.assertEqual(visual_checks["visual_characters"]["status"], "complete")
            self.assertEqual(visual_checks["visual_objects"]["status"], "incomplete")
            creative_check = next(
                result for result in job.check_results_json if result["check_id"] == "creative_effectiveness"
            )
            self.assertEqual(creative_check["status"], "complete")
            self.assertEqual(creative_check["measured_values"]["score"], 82.5)
            job.status = JobStatus.QUEUED.value
            session.commit()

        with (
            patch.object(tasks, "run_visual_review", side_effect=return_visual_review),
            patch.object(tasks, "run_full_video_assessments", side_effect=return_full_video_assessment),
        ):
            self._run_task(job_id)

        with self.session_factory() as session:
            visual_count = session.scalar(
                select(func.count(Finding.id)).where(
                    Finding.job_id == job_id,
                    Finding.category == "visual",
                )
            )
            self.assertEqual(visual_count, 1)

    def test_worker_passes_workspace_project_references_to_visual_review(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            reference_path = (
                self.private_root
                / "workspace"
                / job.project_id
                / "character-reference.png"
            )
            reference_path.parent.mkdir(parents=True, exist_ok=True)
            reference_path.write_bytes(b"reference-image")
            session.add(
                Asset(
                    workspace_id=job.workspace_id,
                    project_id=job.project_id,
                    idempotency_key="visual-reference-asset-00001",
                    category=AssetCategory.CHARACTER_REFERENCE_SHEETS.value,
                    original_filename="character-reference.png",
                    storage_key=str(reference_path),
                    media_type="image/png",
                    size_bytes=15,
                    version=1,
                )
            )
            session.commit()

        captured_references: list[VisualReviewReference] = []

        async def return_visual_review(video_path, duration_seconds, project, provider=None, references=()):
            del video_path, duration_seconds, project, provider
            captured_references.extend(references)
            return VisualReviewOutcome(
                status=TechnicalCheckStatus.COMPLETE,
                message="Visual checks completed.",
                error_code=None,
                findings=[],
            )

        with patch.object(tasks, "run_visual_review", side_effect=return_visual_review):
            self._run_task(job_id)

        self.assertEqual(len(captured_references), 1)
        self.assertEqual(captured_references[0].category, AssetCategory.CHARACTER_REFERENCE_SHEETS.value)
        self.assertEqual(captured_references[0].filename, "character-reference.png")
        self.assertEqual(captured_references[0].path, reference_path)

    def test_overlapping_same_issue_from_two_reviewers_keeps_both_evidence(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            asset = session.get(Asset, job.main_asset_id)
            self.assertIsNotNone(job)
            self.assertIsNotNone(asset)

            def draft(
                code: str,
                start: float,
                end: float,
                *,
                severity: FindingSeverity = FindingSeverity.SHOULD_FIX,
                confidence: float = 0.9,
                additional_intervals: tuple[tuple[float, float], ...] = (),
            ) -> FindingOutput:
                return FindingOutput(
                    code=code,
                    severity=severity,
                    title="Brand logo disappears after a cut",
                    description="The brand logo is absent after the scene changes.",
                    suggested_fix="Keep the brand mark visible through the cut.",
                    confidence=confidence,
                    evidence=[
                        Evidence(
                            start_seconds=start,
                            end_seconds=end,
                            evidence_type="gemini_video_observation",
                            evidence_class=EvidenceClass.MODEL_OBSERVATION,
                            quote_or_observation=f"Logo is missing from {start} to {end} seconds.",
                        )
                    ]
                    + [
                        Evidence(
                            start_seconds=interval_start,
                            end_seconds=interval_end,
                            evidence_type="gemini_video_observation",
                            evidence_class=EvidenceClass.MODEL_OBSERVATION,
                            quote_or_observation=(
                                f"Logo is missing from {interval_start} to {interval_end} seconds."
                            ),
                        )
                        for interval_start, interval_end in additional_intervals
                    ],
                )

            tasks._save_visual_findings(
                session,
                job,
                asset,
                [draft("VISUAL_PRODUCT_BRAND_LOGO", 1.0, 3.0)],
                set(),
                category="visual",
            )
            tasks._save_visual_findings(
                session,
                job,
                asset,
                [
                    draft(
                        "ORDER_OF_EVENTS_BRAND_LOGO",
                        2.0,
                        4.0,
                        severity=FindingSeverity.MUST_FIX,
                        confidence=0.95,
                    )
                ],
                set(),
                category="visual",
            )
            tasks._save_visual_findings(
                session,
                job,
                asset,
                [
                    draft(
                        "VISUAL_PLACE_LIGHT_SHADOW",
                        30.0,
                        32.0,
                        additional_intervals=((3.5, 4.0),),
                    ),
                    draft("ORDER_OF_EVENTS_BRAND_LOGO", 10.0, 12.0),
                ],
                set(),
                category="visual",
            )
            session.commit()

            findings = session.scalars(
                select(Finding)
                .where(Finding.job_id == job_id)
                .order_by(Finding.created_at, Finding.id)
            ).all()
            self.assertEqual(len(findings), 2)
            merged = next(finding for finding in findings if len(finding.evidence) >= 2)
            self.assertEqual(
                {item.reviewer for item in merged.evidence},
                {
                    "Visual reviewer: Visual: product and brand",
                    "Visual reviewer: Full video: order of events",
                    "Visual reviewer: Visual: place and light",
                },
            )
            self.assertEqual(
                set(merged.merged_sources),
                {
                    "Visual reviewer: Visual: product and brand",
                    "Visual reviewer: Full video: order of events",
                    "Visual reviewer: Visual: place and light",
                },
            )
            self.assertEqual(merged.severity, FindingSeverity.MUST_FIX.value)
            self.assertEqual(merged.confidence, 0.95)
            self.assertEqual(len(merged.evidence), 4)
            self.assertTrue(merged.human_verification_required)
            self.assertEqual(merged.verification_status, "disagreed")
            self.assertEqual(
                {assessment["reviewer"] for assessment in merged.reviewer_assessments},
                {
                    "Visual reviewer: Visual: product and brand",
                    "Visual reviewer: Full video: order of events",
                    "Visual reviewer: Visual: place and light",
                },
            )

    def test_same_code_does_not_merge_unrelated_overlapping_faults(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            if job is None:
                raise AssertionError("Expected the test review job to exist.")
            finding = Finding(
                workspace_id=job.workspace_id,
                job_id=job.id,
                dedupe_key="same-code-first-fault",
                code="VISUAL_PRODUCT_BRAND_LOGO",
                category="visual",
                severity=FindingSeverity.SHOULD_FIX.value,
                title="Brand logo disappears after a cut",
                description="The brand logo is absent after the scene changes.",
                suggested_fix="Keep the brand mark visible through the cut.",
                confidence=0.9,
                verification_source="original",
                rubric_version=job.rubric_version,
            )
            session.add(finding)
            session.flush()
            session.add(
                EvidenceRecord(
                    workspace_id=job.workspace_id,
                    finding_id=finding.id,
                    asset_id=job.main_asset_id,
                    start_seconds=1,
                    end_seconds=3,
                    evidence_type="gemini_video_observation",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION.value,
                    quote_or_observation="The logo is missing.",
                    reviewer="Visual reviewer: Visual: product and brand",
                )
            )
            session.add(
                EvidenceRecord(
                    workspace_id=job.workspace_id,
                    finding_id=finding.id,
                    asset_id=job.main_asset_id,
                    start_seconds=10,
                    end_seconds=12,
                    evidence_type="gemini_video_observation",
                    evidence_class=EvidenceClass.MODEL_OBSERVATION.value,
                    quote_or_observation="The logo is missing later in the video.",
                    reviewer="Visual reviewer: Full video: order of events",
                )
            )
            session.flush()

            same_issue_outside_overlap = tasks._overlapping_finding_from_another_reviewer(
                session,
                job,
                finding.title,
                finding.description,
                1,
                3,
                "Visual reviewer: Visual: product and brand",
                "visual",
                "original",
            )
            match = tasks._overlapping_finding_from_another_reviewer(
                session,
                job,
                "The subtitle is difficult to read",
                "A subtitle overlaps the product label and has low contrast.",
                2,
                4,
                "Visual reviewer: Visual: visible text",
                "visual",
                "original",
            )

            self.assertIsNone(same_issue_outside_overlap)
            self.assertIsNone(match)

    def test_saving_technical_signal_persists_human_review_gate(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            asset = session.get(Asset, job.main_asset_id)
            self.assertIsNotNone(job)
            self.assertIsNotNone(asset)
            report = TechnicalChecksReport(
                metadata={"duration_seconds": 5.0},
                checks=[],
                findings=[
                    TechnicalFindingDraft(
                        code="VIDEO_EXPOSURE_CLIPPING_CANDIDATE",
                        severity=FindingSeverity.SHOULD_FIX,
                        title="Exposure clipping candidate",
                        description="A sampled interval may contain clipped highlights.",
                        suggested_fix="Review the interval in context.",
                        evidence_type="opencv_picture_signal",
                        start_seconds=1.0,
                        end_seconds=2.0,
                        measured_evidence="Measured clipped highlight pixels.",
                        human_verification_required=True,
                    )
                ],
            )
            visual_review = SimpleNamespace(
                as_check_results=lambda: [],
                findings=[],
            )
            full_video_assessment = SimpleNamespace(
                as_check_results=lambda: [],
                reviewers=SimpleNamespace(findings=[]),
            )
            creative_effectiveness = SimpleNamespace(
                as_check_result=lambda: {
                    "check_id": "creative_effectiveness",
                    "status": "incomplete",
                    "measured_values": {},
                }
            )

            tasks._save_report(
                session,
                job,
                asset,
                report,
                visual_review,
                creative_effectiveness,
                full_video_assessment,
            )

            finding = session.scalar(
                select(Finding).where(
                    Finding.job_id == job_id,
                    Finding.code == "VIDEO_EXPOSURE_CLIPPING_CANDIDATE",
                )
            )
            self.assertIsNotNone(finding)
            self.assertTrue(finding.human_verification_required)
            self.assertEqual(finding.verification_status, "incomplete")

    def test_saving_report_marks_job_incomplete_when_cost_limit_is_reached(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            asset = session.get(Asset, job.main_asset_id)
            self.assertIsNotNone(job)
            self.assertIsNotNone(asset)
            tracker = ReviewJobCostTracker(session, job, limit_micros=100)
            tracker.blocked = True
            tracker.failure_code = "COST_LIMIT_EXCEEDED"
            creative = CreativeEffectivenessOutcome(
                TechnicalCheckStatus.INCOMPLETE,
                "Creative assessment was stopped at the cost limit.",
                "COST_LIMIT_EXCEEDED",
                {},
            )
            full_video = FullVideoAssessmentOutcome(
                creative,
                FullVideoReviewOutcome(
                    FullVideoCheckOutcome(
                        "order_of_events",
                        TechnicalCheckStatus.INCOMPLETE,
                        "Stopped at cost limit.",
                        "COST_LIMIT_EXCEEDED",
                        "reference_backed",
                        [],
                    ),
                    FullVideoCheckOutcome(
                        "speech_lip_sync",
                        TechnicalCheckStatus.INCOMPLETE,
                        "Stopped at cost limit.",
                        "COST_LIMIT_EXCEEDED",
                        "reference_backed",
                        [],
                    ),
                ),
                AttentionRiskOutcome(
                    TechnicalCheckStatus.INCOMPLETE,
                    "Stopped at cost limit.",
                    "COST_LIMIT_EXCEEDED",
                    [],
                ),
            )
            tasks._save_report(
                session,
                job,
                asset,
                SimpleNamespace(checks=[], metadata={}, findings=[]),
                VisualReviewOutcome(
                    TechnicalCheckStatus.INCOMPLETE,
                    "Stopped at cost limit.",
                    "COST_LIMIT_EXCEEDED",
                    [],
                ),
                creative,
                full_video,
                tracker,
            )
            self.assertEqual(job.status, JobStatus.INCOMPLETE.value)
            self.assertEqual(job.error_code, "COST_LIMIT_EXCEEDED")
            self.assertEqual(job.stage, "incomplete")

    def test_ffmpeg_frame_extraction_returns_actual_timestamps(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-frame-test-", dir=self.root) as directory:
            with patch("app.services.media.ffmpeg.get_settings", return_value=self.settings):
                frames = extract_timestamped_frames(
                    self.videos["clean"],
                    Path(directory),
                    duration_seconds=5.0,
                )
            self.assertEqual(len(frames), 3)
            self.assertTrue(all(frame.path.is_file() for frame in frames))
            self.assertTrue(all(frame.path.stat().st_size > 0 for frame in frames))
            self.assertAlmostEqual(frames[1].timestamp_seconds, 2.5, delta=0.1)

    def test_cancellation_after_technical_checks_skips_visual_provider(self) -> None:
        job_id, _ = self._create_job(source=self.videos["clean"])
        actual_checks = tasks.run_technical_checks

        def cancel_after_checks(video_path, video_type, on_stage):
            report = actual_checks(video_path, video_type, on_stage)
            with self.session_factory() as session:
                session.execute(
                    update(ReviewJob)
                    .where(ReviewJob.id == job_id)
                    .values(status=JobStatus.CANCELLED.value, stage="cancelled")
                )
                session.commit()
            return report

        with (
            patch.object(tasks, "run_technical_checks", side_effect=cancel_after_checks),
            patch.object(tasks, "run_visual_review") as visual_review,
        ):
            self._run_task(job_id)

        visual_review.assert_not_called()
        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            self.assertEqual(job.status, JobStatus.CANCELLED.value)

    def test_cancellation_between_checks_is_preserved(self) -> None:
        job_id, _ = self._create_job(source=self.videos["black"])
        actual_checks = tasks.run_technical_checks

        def cancel_after_black_frames(video_path, video_type, on_stage):
            def cancel_on_next_check(stage: str, progress: int) -> None:
                on_stage(stage, progress)
                if stage == "checking_frozen_frames":
                    with self.session_factory() as session:
                        session.execute(
                            update(ReviewJob)
                            .where(ReviewJob.id == job_id)
                            .values(status=JobStatus.CANCELLED.value, stage="cancelled")
                        )
                        session.commit()

            return actual_checks(video_path, video_type, cancel_on_next_check)

        with patch.object(tasks, "run_technical_checks", side_effect=cancel_after_black_frames):
            self._run_task(job_id)

        with self.session_factory() as session:
            job = session.get(ReviewJob, job_id)
            finding_count = session.scalar(
                select(func.count(Finding.id)).where(Finding.job_id == job_id)
            )
            self.assertEqual(job.status, JobStatus.CANCELLED.value)
            self.assertEqual(finding_count, 0)


if __name__ == "__main__":
    unittest.main()
