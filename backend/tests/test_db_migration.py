import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, text

from app.db.migrate_technical_checks import migrate_technical_checks


class TechnicalChecksMigrationTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
