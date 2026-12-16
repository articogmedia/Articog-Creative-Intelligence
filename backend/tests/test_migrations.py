import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.db.migrate_cost_audit import migrate_cost_and_evidence_fields
from app.db.migrate_delivery_qc import migrate_delivery_qc
from app.db.migrate_finding_regeneration import migrate_finding_regeneration
from app.db.migrate_outcome_records import migrate_outcome_records
from app.db.migrate_retention import migrate_retention_fields
from app.db.migrate_review_mode import migrate_review_mode
from app.db.migrate_technical_checks import migrate_technical_checks
from app.db.migrate_user_roles import migrate_user_roles


class ExistingDatabaseMigrationTests(unittest.TestCase):
    def test_sqlite_user_role_migration_maps_legacy_reviewer_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-user-role-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, role VARCHAR(32) NOT NULL)"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, role) VALUES "
                        "('legacy-reviewer', 'reviewer'), "
                        "('legacy-admin', 'admin'), "
                        "('legacy-editor', 'editor')"
                    )
                )

            migrate_user_roles(engine)
            migrate_user_roles(engine)

            with engine.connect() as connection:
                roles = dict(connection.execute(text("SELECT id, role FROM users")).all())
            self.assertEqual(
                roles,
                {
                    "legacy-reviewer": "creative_director",
                    "legacy-admin": "admin",
                    "legacy-editor": "editor",
                },
            )
            engine.dispose()

    def test_sqlite_user_role_migration_rebuilds_legacy_role_constraint(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-user-role-constraint-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.connect() as connection:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.commit()
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, role VARCHAR(32) "
                        "NOT NULL CONSTRAINT ck_users_role "
                        "CHECK (role IN ('admin', 'reviewer', 'editor')))"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE login_sessions (id VARCHAR(36) PRIMARY KEY, "
                        "user_id VARCHAR(36) NOT NULL REFERENCES users(id))"
                    )
                )
                connection.execute(
                    text("INSERT INTO users (id, role) VALUES ('legacy-reviewer', 'reviewer')")
                )
                connection.execute(
                    text(
                        "INSERT INTO login_sessions (id, user_id) "
                        "VALUES ('session-1', 'legacy-reviewer')"
                    )
                )

            migrate_user_roles(engine)

            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO users (id, role) VALUES ('new-producer', 'producer')")
                )
                role = connection.execute(
                    text("SELECT role FROM users WHERE id = 'legacy-reviewer'")
                ).scalar_one()
                session_count = connection.execute(
                    text("SELECT COUNT(*) FROM login_sessions WHERE user_id = 'legacy-reviewer'")
                ).scalar_one()
            self.assertEqual(role, "creative_director")
            self.assertEqual(session_count, 1)
            engine.dispose()

    def test_sqlite_initializer_keeps_existing_additive_migrations(self) -> None:
        backend_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="articog-sqlite-init-tests-") as directory:
            database_path = Path(directory) / "initialized.db"
            environment = os.environ.copy()
            environment["DATABASE_URL"] = f"sqlite:///{database_path.as_posix()}"
            result = subprocess.run(
                [sys.executable, "-m", "app.db.init_db"],
                cwd=backend_root,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            engine = create_engine(environment["DATABASE_URL"])
            self.assertIn("review_jobs", inspect(engine).get_table_names())
            self.assertIn("client_report_links", inspect(engine).get_table_names())
            self.assertIn("film_scenes", inspect(engine).get_table_names())
            self.assertIn(
                "review_mode",
                {column["name"] for column in inspect(engine).get_columns("review_jobs")},
            )
            engine.dispose()

    def test_alembic_postgresql_schema_revisions_upgrade_and_downgrade_on_sqlite(self) -> None:
        backend_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="articog-alembic-tests-") as directory:
            database_path = Path(directory) / "alembic.db"
            environment = os.environ.copy()
            environment["DATABASE_URL"] = f"sqlite:///{database_path.as_posix()}"
            upgrade = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=backend_root,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(upgrade.returncode, 0, upgrade.stderr)

            engine = create_engine(environment["DATABASE_URL"])
            self.assertIn("review_jobs", inspect(engine).get_table_names())
            self.assertIn("client_report_links", inspect(engine).get_table_names())
            self.assertIn("film_scenes", inspect(engine).get_table_names())
            self.assertIn(
                "review_mode",
                {column["name"] for column in inspect(engine).get_columns("review_jobs")},
            )
            engine.dispose()

            check = subprocess.run(
                [sys.executable, "-m", "alembic", "check"],
                cwd=backend_root,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

            downgrade = subprocess.run(
                [sys.executable, "-m", "alembic", "downgrade", "base"],
                cwd=backend_root,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(downgrade.returncode, 0, downgrade.stderr)
            engine = create_engine(environment["DATABASE_URL"])
            self.assertNotIn("review_jobs", inspect(engine).get_table_names())
            self.assertNotIn("client_report_links", inspect(engine).get_table_names())
            engine.dispose()

    def test_review_mode_migration_defaults_existing_jobs_to_standard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-review-mode-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(text("INSERT INTO review_jobs (id) VALUES ('legacy-job')"))

            migrate_review_mode(engine)
            migrate_review_mode(engine)

            columns = {column["name"] for column in inspect(engine).get_columns("review_jobs")}
            self.assertIn("review_mode", columns)
            with engine.connect() as connection:
                mode = connection.execute(
                    text("SELECT review_mode FROM review_jobs WHERE id = 'legacy-job'")
                ).scalar_one()
            self.assertEqual(mode, "standard")
            engine.dispose()

    def test_delivery_qc_migration_adds_nullable_profile_snapshot_fields_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-delivery-qc-migration-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE review_jobs (id VARCHAR(36) PRIMARY KEY)"))
                connection.execute(text("INSERT INTO review_jobs (id) VALUES ('legacy-job')"))

            migrate_delivery_qc(engine)
            migrate_delivery_qc(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("review_jobs")
            }
            self.assertTrue(
                {
                    "delivery_profile_id",
                    "delivery_profile_json",
                    "reference_master_asset_id",
                }.issubset(columns)
            )
            with engine.connect() as connection:
                migrated = connection.execute(
                    text(
                        "SELECT delivery_profile_id, delivery_profile_json, "
                        "reference_master_asset_id FROM review_jobs WHERE id = 'legacy-job'"
                    )
                ).one()
            self.assertIsNone(migrated.delivery_profile_id)
            self.assertIsNone(migrated.delivery_profile_json)
            self.assertIsNone(migrated.reference_master_asset_id)
            engine.dispose()

    def test_finding_regeneration_fields_migrate_idempotently(self) -> None:
        with tempfile.TemporaryDirectory(prefix="articog-regeneration-migration-tests-") as directory:
            engine = create_engine(f"sqlite:///{(Path(directory) / 'legacy.db').as_posix()}")
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE findings (id VARCHAR(36) PRIMARY KEY)"
                    )
                )
                connection.execute(
                    text("INSERT INTO findings (id) VALUES ('legacy-finding')")
                )

            migrate_finding_regeneration(engine)
            migrate_finding_regeneration(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("findings")
            }
            self.assertTrue(
                {"ai_generated_shot", "regeneration_prompt"}.issubset(columns)
            )
            with engine.connect() as connection:
                migrated = connection.execute(
                    text(
                        "SELECT ai_generated_shot, regeneration_prompt "
                        "FROM findings WHERE id = 'legacy-finding'"
                    )
                ).one()
            self.assertFalse(migrated.ai_generated_shot)
            self.assertIsNone(migrated.regeneration_prompt)
            engine.dispose()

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
                    "pre_release_findings_json",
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
