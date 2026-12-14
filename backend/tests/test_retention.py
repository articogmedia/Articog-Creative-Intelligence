from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import Asset, AssetDeletionLog, Project, ReviewJob
from app.services.retention import cleanup_expired_assets


class AssetRetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="articog-retention-tests-")
        self.root = Path(self.temp_dir.name)
        self.private_root = self.root / "private"
        self.private_root.mkdir()
        self.engine = create_engine(f"sqlite:///{(self.root / 'retention.db').as_posix()}")
        Base.metadata.create_all(bind=self.engine)
        self.session = Session(self.engine)
        self.now = datetime.now(timezone.utc)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def create_asset(
        self,
        name: str,
        *,
        age_days: int,
        retention_days: int = 30,
        active_job: bool = False,
    ) -> tuple[Asset, Path]:
        project = Project(
            workspace_id="workspace-retention",
            idempotency_key=f"project-{name}",
            name=name,
            video_type="meta_ad",
            objective="Sales",
            audience="Test",
            platform_placement="Reels",
            territory="India",
            language="English",
            production_stage="rough_cut",
            retention_days=retention_days,
        )
        self.session.add(project)
        self.session.flush()
        storage_path = self.private_root / name / "asset.mp4"
        storage_path.parent.mkdir(parents=True)
        storage_path.write_bytes(b"private media")
        asset = Asset(
            workspace_id=project.workspace_id,
            project_id=project.id,
            idempotency_key=f"asset-{name}",
            category="main_video",
            original_filename=f"{name}.mp4",
            storage_key=str(storage_path),
            media_type="video/mp4",
            size_bytes=13,
            version=1,
            validated=True,
            created_at=self.now - timedelta(days=age_days),
        )
        self.session.add(asset)
        self.session.flush()
        if active_job:
            self.session.add(
                ReviewJob(
                    workspace_id=project.workspace_id,
                    project_id=project.id,
                    main_asset_id=asset.id,
                    idempotency_key=f"job-{name}",
                    status="running",
                    stage="running",
                    progress=50,
                )
            )
        self.session.commit()
        return asset, storage_path

    def test_dry_run_and_expiry_delete_only_due_assets_outside_active_reviews(self) -> None:
        expired, expired_path = self.create_asset("expired", age_days=31)
        self.create_asset("recent", age_days=29)
        self.create_asset("active", age_days=45, active_job=True)
        settings = SimpleNamespace(private_storage_dir=str(self.private_root))

        with patch("app.services.uploads.get_settings", return_value=settings):
            preview = cleanup_expired_assets(self.session, now=self.now, dry_run=True)
            self.assertTrue(preview.dry_run)
            self.assertEqual([item.asset_id for item in preview.candidates], [expired.id])
            self.assertTrue(expired_path.exists())
            self.assertIsNone(self.session.get(Asset, expired.id).deleted_at)
            self.assertEqual(self.session.scalars(select(AssetDeletionLog)).all(), [])

            result = cleanup_expired_assets(self.session, now=self.now, dry_run=False)

        self.assertFalse(result.dry_run)
        self.assertEqual(result.deleted_count, 1)
        self.assertFalse(expired_path.exists())
        self.assertIsNotNone(self.session.get(Asset, expired.id).deleted_at)
        log = self.session.scalar(select(AssetDeletionLog).where(AssetDeletionLog.asset_id == expired.id))
        self.assertIsNotNone(log)
        self.assertEqual(log.reason, "retention")
        self.assertIsNone(log.deleted_by_user_id)

    def test_project_specific_period_controls_expiration_boundary(self) -> None:
        seven_day_asset, seven_day_path = self.create_asset(
            "seven-day",
            age_days=8,
            retention_days=7,
        )
        _, thirty_day_path = self.create_asset(
            "thirty-day",
            age_days=8,
            retention_days=30,
        )
        settings = SimpleNamespace(private_storage_dir=str(self.private_root))

        with patch("app.services.uploads.get_settings", return_value=settings):
            result = cleanup_expired_assets(self.session, now=self.now, dry_run=False)

        self.assertEqual([candidate.asset_id for candidate in result.candidates], [seven_day_asset.id])
        self.assertEqual(result.deleted_count, 1)
        self.assertFalse(seven_day_path.exists())
        self.assertTrue(thirty_day_path.exists())


if __name__ == "__main__":
    unittest.main()
