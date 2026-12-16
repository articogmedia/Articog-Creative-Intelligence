import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, text

from app.db.migrate_ai_response_cache import migrate_ai_response_cache
from app.db.migrate_rubric_versions import migrate_rubric_versions
from app.db.migrate_review_assessment import migrate_review_assessment
from app.db.migrate_technical_checks import migrate_technical_checks


class TechnicalChecksMigrationTests(unittest.TestCase):
    def test_review_assessment_migration_is_additive_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-assessment-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id TEXT PRIMARY KEY)"))
                connection.execute(text("INSERT INTO review_jobs (id) VALUES ('job-1')"))

            migrate_review_assessment(engine)
            migrate_review_assessment(engine)
            with engine.connect() as connection:
                columns = {
                    row[1]
                    for row in connection.execute(text("PRAGMA table_info(review_jobs)"))
                }
                values = connection.execute(
                    text(
                        "SELECT technical_status, audience_risk FROM review_jobs WHERE id = 'job-1'"
                    )
                ).one()

            self.assertIn("technical_status", columns)
            self.assertIn("audience_risk", columns)
            self.assertEqual(values.technical_status, "incomplete")
            self.assertEqual(values.audience_risk, "not_assessed")
            engine.dispose()

    def test_legacy_sqlite_rows_are_migrated_without_reset(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-migration-test-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id TEXT PRIMARY KEY)"))
                connection.execute(text("INSERT INTO review_jobs (id) VALUES ('job-1')"))
                connection.execute(
                    text(
                        """
                        CREATE TABLE findings (
                            id TEXT PRIMARY KEY,
                            workspace_id TEXT NOT NULL,
                            job_id TEXT NOT NULL,
                            severity TEXT NOT NULL,
                            recommendation TEXT
                        )
                        """
                    )
                )
                connection.execute(
                    text(
                        """
                        CREATE TABLE evidence (
                            id TEXT PRIMARY KEY,
                            start_seconds FLOAT NOT NULL,
                            end_seconds FLOAT
                        )
                        """
                    )
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO findings (id, workspace_id, job_id, severity, recommendation)
                        VALUES ('finding-1', 'workspace-1', 'job-1', 'high', NULL)
                        """
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO evidence (id, start_seconds, end_seconds) VALUES ('evidence-1', 2.5, NULL)"
                    )
                )

            migrate_technical_checks(engine)
            migrate_technical_checks(engine)
            with engine.connect() as connection:
                finding = connection.execute(
                    text(
                        """
                        SELECT category, severity, dedupe_key, recommendation,
                               human_verification_required
                        FROM findings WHERE id = 'finding-1'
                        """
                    )
                ).one()
                evidence = connection.execute(
                    text(
                        """
                        SELECT start_seconds, end_seconds, evidence_class
                        FROM evidence WHERE id = 'evidence-1'
                        """
                    )
                ).one()
                job = connection.execute(
                    text("SELECT check_results_json FROM review_jobs WHERE id = 'job-1'")
                ).first()

            engine.dispose()
            self.assertEqual(finding.category, "technical")
            self.assertEqual(finding.severity, "must_fix")
            self.assertEqual(finding.dedupe_key, "finding-1")
            self.assertTrue(finding.recommendation)
            self.assertFalse(finding.human_verification_required)
            self.assertEqual(evidence.end_seconds, evidence.start_seconds)
            self.assertEqual(evidence.evidence_class, "A")
            self.assertEqual(job.check_results_json, "[]")

    def test_rubric_version_migration_preserves_legacy_rows_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-rubric-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id TEXT PRIMARY KEY)"))
                connection.execute(text("INSERT INTO review_jobs (id) VALUES ('job-1')"))
                connection.execute(text("CREATE TABLE findings (id TEXT PRIMARY KEY)"))
                connection.execute(text("INSERT INTO findings (id) VALUES ('finding-1')"))

            migrate_rubric_versions(engine)
            migrate_rubric_versions(engine)
            with engine.connect() as connection:
                job_version = connection.execute(
                    text("SELECT rubric_version FROM review_jobs WHERE id = 'job-1'")
                ).scalar_one()
                finding_version = connection.execute(
                    text("SELECT rubric_version FROM findings WHERE id = 'finding-1'")
                ).scalar_one()

            self.assertEqual(job_version, 1)
            self.assertEqual(finding_version, 1)
            engine.dispose()

    def test_rubric_version_migration_ignores_absent_tables(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-rubric-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'partial.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id TEXT PRIMARY KEY)"))
            migrate_rubric_versions(engine)
            with engine.connect() as connection:
                names = {
                    row[1]
                    for row in connection.execute(text("PRAGMA table_info(review_jobs)"))
                }
            self.assertIn("rubric_version", names)
            engine.dispose()


class AIResponseCacheMigrationTests(unittest.TestCase):
    def test_cache_table_migration_is_additive_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-cache-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE projects (id TEXT PRIMARY KEY)"))
                connection.execute(text("INSERT INTO projects (id) VALUES ('project-1')"))

            migrate_ai_response_cache(engine)
            migrate_ai_response_cache(engine)

            with engine.connect() as connection:
                columns = {
                    row[1]
                    for row in connection.execute(
                        text("PRAGMA table_info(ai_response_cache)")
                    )
                }
                project = connection.execute(
                    text("SELECT id FROM projects WHERE id = 'project-1'")
                ).one()

            self.assertEqual(
                columns,
                {
                    "id",
                    "workspace_id",
                    "operation",
                    "content_hash",
                    "model",
                    "prompt_version",
                    "rubric_version",
                    "prompt_hash",
                    "response_json",
                    "created_at",
                },
            )
            self.assertEqual(project.id, "project-1")
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
