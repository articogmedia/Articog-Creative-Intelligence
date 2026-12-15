import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.db.migrate_cost_audit import migrate_cost_and_evidence_fields
from app.db.migrate_outcome_records import migrate_outcome_records
from app.db.migrate_retention import migrate_retention_fields
from app.db.migrate_technical_checks import migrate_technical_checks


class ExistingDatabaseMigrationTests(unittest.TestCase):
    def test_cost_and_reviewer_evidence_fields_migrate_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-cost-migration-tests-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE evidence (id VARCHAR(36) PRIMARY KEY)"))

            migrate_cost_and_evidence_fields(engine)
            migrate_cost_and_evidence_fields(engine)

            inspector = inspect(engine)
            self.assertTrue(
                {
                    "estimated_cost_micros",
                    "estimated_duration_seconds",
                    "cost_limit_micros",
                    "ai_usage_json",
                }.issubset({col["name"] for col in inspector.get_columns("review_jobs")})
            )
            self.assertIn("reviewer", {col["name"] for col in inspector.get_columns("evidence")})
            engine.dispose()

    def test_retention_and_reviewer_identity_columns_migrate_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-migration-tests-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE projects (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE assets (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(
                    text("CREATE TABLE review_approvals (id VARCHAR(36) PRIMARY KEY)")
                )
                connection.execute(
                    text("CREATE TABLE reviewer_decisions (id VARCHAR(36) PRIMARY KEY)")
                )

            migrate_retention_fields(engine)
            migrate_retention_fields(engine)

            inspector = inspect(engine)
            self.assertIn("retention_days", {col["name"] for col in inspector.get_columns("projects")})
            self.assertIn("deleted_at", {col["name"] for col in inspector.get_columns("assets")})
            for table in ("review_approvals", "reviewer_decisions"):
                with self.subTest(table=table):
                    self.assertIn(
                        "reviewer_user_id",
                        {col["name"] for col in inspector.get_columns(table)},
                    )
            engine.dispose()

    def test_outcome_record_columns_migrate_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-outcome-migration-tests-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(
                    text("CREATE TABLE outcome_records (id VARCHAR(36) PRIMARY KEY)")
                )

            migrate_outcome_records(engine)
            migrate_outcome_records(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("outcome_records")
            }
            self.assertTrue(
                {
                    "creative_version_hash",
                    "platform_account",
                    "goal",
                    "metric_definition",
                    "observation_horizon",
                    "spend",
                    "audience",
                    "placements",
                    "consent",
                    "client_id",
                    "media_hash",
                    "version",
                }.issubset(columns)
            )
            engine.dispose()

    def test_finding_quality_columns_migrate_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-finding-migration-tests-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(
                    text(
                        "CREATE TABLE findings ("
                        "id VARCHAR(36) PRIMARY KEY, "
                        "workspace_id VARCHAR(128), "
                        "job_id VARCHAR(36), "
                        "dedupe_key VARCHAR(64), "
                        "severity VARCHAR(24), "
                        "category VARCHAR(32), "
                        "human_verification_required BOOLEAN)"
                    )
                )
                connection.execute(text("CREATE TABLE evidence (id VARCHAR(36) PRIMARY KEY)"))

            migrate_technical_checks(engine)
            migrate_technical_checks(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("findings")
            }
            self.assertTrue(
                {
                    "merged_sources",
                    "verification_status",
                    "verification_source",
                }.issubset(columns)
            )
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
