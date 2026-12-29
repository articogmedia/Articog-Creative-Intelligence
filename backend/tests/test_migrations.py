import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.db.models import Base


BACKEND_ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "64e4a1daee25"
HEAD_REVISION = "d1e5a7c9f3b2"


class AlembicInitializationTests(unittest.TestCase):
    def test_fresh_sqlite_database_matches_models(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-alembic-fresh-") as directory:
            database_path = Path(directory) / "fresh.db"
            environment = _database_environment(database_path)
            self._run_cli(environment, "-m", "app.db.init_db")

            engine = create_engine(environment["DATABASE_URL"])
            inspector = inspect(engine)
            actual_tables = set(inspector.get_table_names()) - {"alembic_version"}
            self.assertEqual(actual_tables, set(Base.metadata.tables))
            for table in Base.metadata.sorted_tables:
                with self.subTest(table=table.name):
                    actual_columns = {
                        column["name"] for column in inspector.get_columns(table.name)
                    }
                    self.assertEqual(actual_columns, set(table.columns.keys()))
            engine.dispose()

            self._run_cli(environment, "-m", "alembic", "check")

    def test_unversioned_legacy_sqlite_database_upgrades_without_losing_data(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-alembic-legacy-") as directory:
            database_path = Path(directory) / "legacy.db"
            environment = _database_environment(database_path)
            self._run_cli(
                environment,
                "-m",
                "alembic",
                "upgrade",
                BASELINE_REVISION,
            )
            self._create_legacy_rows_and_drop_new_fields(database_path)

            self._run_cli(environment, "-m", "app.db.init_db")

            engine = create_engine(environment["DATABASE_URL"])
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users "
                        "(id, workspace_id, email, display_name, password_hash, role, is_active, created_at) "
                        "VALUES ('new-producer', 'workspace-1', 'producer@example.test', "
                        "'Producer', 'test-hash', 'producer', 1, '2026-01-02 00:00:00')"
                    )
                )
            with engine.connect() as connection:
                role = connection.execute(
                    text("SELECT role FROM users WHERE id = 'legacy-reviewer'")
                ).scalar_one()
                retention_days = connection.execute(
                    text("SELECT retention_days FROM projects WHERE id = 'project-1'")
                ).scalar_one()
                asset_deleted_at = connection.execute(
                    text("SELECT deleted_at FROM assets WHERE id = 'asset-1'")
                ).scalar_one()
                job = connection.execute(
                    text(
                        "SELECT review_mode, technical_status, audience_risk, "
                        "check_results_json, ai_usage_json, rubric_version "
                        "FROM review_jobs WHERE id = 'job-1'"
                    )
                ).one()
                finding = connection.execute(
                    text(
                        "SELECT category, severity, dedupe_key, human_verification_required, "
                        "merged_sources, reviewer_assessments, verification_status, verification_source "
                        "FROM findings WHERE id = 'finding-1'"
                    )
                ).one()
                evidence = connection.execute(
                    text(
                        "SELECT evidence_class, reviewer FROM evidence "
                        "WHERE id = 'evidence-1'"
                    )
                ).one()
                pre_release = connection.execute(
                    text(
                        "SELECT pre_release_findings_json FROM outcome_records "
                        "WHERE id = 'outcome-1'"
                    )
                ).scalar_one()
                current_revision = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
            upgraded_tables = set(inspect(engine).get_table_names())
            engine.dispose()
            self.assertEqual(current_revision, HEAD_REVISION)
            self.assertEqual(role, "creative_director")
            self.assertEqual(retention_days, 30)
            self.assertIsNone(asset_deleted_at)
            self.assertEqual(job.review_mode, "standard")
            self.assertEqual(job.technical_status, "incomplete")
            self.assertEqual(job.audience_risk, "not_assessed")
            self.assertEqual(job.check_results_json, "[]")
            self.assertEqual(job.ai_usage_json, "[]")
            self.assertEqual(job.rubric_version, 1)
            self.assertEqual(finding.category, "technical")
            self.assertEqual(finding.severity, "must_fix")
            self.assertEqual(finding.dedupe_key, "finding-1")
            self.assertFalse(finding.human_verification_required)
            self.assertEqual(finding.merged_sources, "[]")
            self.assertEqual(finding.reviewer_assessments, "[]")
            self.assertEqual(finding.verification_status, "not_required")
            self.assertEqual(finding.verification_source, "original")
            self.assertEqual(evidence.evidence_class, "A")
            self.assertIsNone(evidence.reviewer)
            self.assertEqual(pre_release, "[]")
            self.assertIn("ai_response_cache", upgraded_tables)
            self.assertIn("client_report_links", upgraded_tables)
            self.assertIn("film_scenes", upgraded_tables)
            self.assertIn("delivery_profile_versions", upgraded_tables)

    @staticmethod
    def _create_legacy_rows_and_drop_new_fields(database_path: Path) -> None:
        engine = create_engine(f"sqlite:///{database_path.as_posix()}")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(id, workspace_id, email, display_name, password_hash, role, is_active, created_at) "
                    "VALUES ('legacy-reviewer', 'workspace-1', 'reviewer@example.test', "
                    "'Reviewer', 'test-hash', 'reviewer', 1, '2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO projects "
                    "(id, workspace_id, idempotency_key, name, video_type, objective, audience, "
                    "platform_placement, territory, language, production_stage, created_at) "
                    "VALUES ('project-1', 'workspace-1', 'project-key-1', 'Legacy project', "
                    "'video_ad', 'awareness', 'adults', 'feed', 'US', 'en', 'rough_cut', "
                    "'2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO assets "
                    "(id, workspace_id, project_id, idempotency_key, category, original_filename, "
                    "storage_key, media_type, size_bytes, version, validated, created_at) "
                    "VALUES ('asset-1', 'workspace-1', 'project-1', 'asset-key-1', 'main_video', "
                    "'legacy.mp4', 'legacy/video.mp4', 'video/mp4', 100, 1, 0, "
                    "'2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO review_jobs "
                    "(id, workspace_id, project_id, main_asset_id, idempotency_key, status, stage, "
                    "progress, retry_count, check_results_json, ai_usage_json, rubric_version, "
                    "created_at, updated_at) "
                    "VALUES ('job-1', 'workspace-1', 'project-1', 'asset-1', 'job-key-1', "
                    "'completed', 'complete', 100, 0, '[]', '[]', 1, "
                    "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO findings "
                    "(id, workspace_id, job_id, dedupe_key, code, category, severity, title, "
                    "description, recommendation, ai_generated_shot, confidence, rubric_version, "
                    "human_verification_required, merged_sources, verification_status, "
                    "verification_source, created_at) "
                    "VALUES ('finding-1', 'workspace-1', 'job-1', 'dedupe-1', 'LEGACY', "
                    "'technical', 'high', 'Legacy finding', 'Old evidence', 'Review the finding', "
                    "0, 0.8, 1, 0, '[]', 'not_required', 'original', '2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO evidence "
                    "(id, workspace_id, finding_id, asset_id, start_seconds, end_seconds, "
                    "evidence_type, evidence_class, quote_or_observation) "
                    "VALUES ('evidence-1', 'workspace-1', 'finding-1', 'asset-1', 1.0, 1.0, "
                    "'frame', 'A', 'Observed in frame')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO outcome_records "
                    "(id, workspace_id, project_id, asset_id, job_id, creative_version_hash, "
                    "platform_account, goal, metric_definition, observation_horizon, spend, audience, "
                    "placements, consent, client_id, media_hash, version, metric_name, value_json, "
                    "observed_at) "
                    "VALUES ('outcome-1', 'workspace-1', 'project-1', 'asset-1', 'job-1', "
                    "'version-hash', 'account', 'awareness', 'views', '7d', '0', 'adults', "
                    "'feed', 1, 'client-1', 'media-hash', 1, 'views', '{}', "
                    "'2026-01-01 00:00:00')"
                )
            )
            connection.exec_driver_sql("DROP INDEX uq_findings_job_dedupe")
            for table_name, column_name in (
                ("projects", "retention_days"),
                ("assets", "deleted_at"),
                ("review_jobs", "check_results_json"),
                ("review_jobs", "ai_usage_json"),
                ("review_jobs", "rubric_version"),
                ("review_jobs", "estimated_cost_micros"),
                ("findings", "category"),
                ("findings", "dedupe_key"),
                ("findings", "human_verification_required"),
                ("findings", "merged_sources"),
                ("findings", "verification_status"),
                ("findings", "verification_source"),
                ("findings", "rubric_version"),
                ("evidence", "evidence_class"),
                ("evidence", "reviewer"),
            ):
                connection.exec_driver_sql(
                    f"ALTER TABLE {table_name} DROP COLUMN {column_name}"
                )
            connection.exec_driver_sql("DROP TABLE ai_response_cache")
            connection.exec_driver_sql("DROP TABLE alembic_version")
        engine.dispose()

    @staticmethod
    def _run_cli(environment: dict[str, str], *arguments: str) -> None:
        result = subprocess.run(
            [sys.executable, *arguments],
            cwd=BACKEND_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)


def _database_environment(database_path: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = f"sqlite:///{database_path.as_posix()}"
    return environment


if __name__ == "__main__":
    unittest.main()
