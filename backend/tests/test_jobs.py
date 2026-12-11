from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from celery import Celery
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import Asset, EvidenceRecord, Finding, Project, ReviewJob
from app.schemas.reviews import AssetCategory, JobStatus, VideoType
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

    def _create_job(self, source: Path | None, video_type: str = VideoType.META_AD.value) -> tuple[str, Path]:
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
                platform_placement="Test placement",
                territory="India",
                language="English",
                production_stage="rough_cut",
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
            )
            session.add(job)
            session.commit()
            return job.id, storage_path

    def _run_task(self, job_id: str) -> None:
        with (
            patch.object(tasks, "get_settings", return_value=self.settings),
            patch("app.services.media.checks.get_settings", return_value=self.settings),
            patch("app.services.media.ffmpeg.get_settings", return_value=self.settings),
        ):
            tasks.process_review_job.run(job_id)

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
