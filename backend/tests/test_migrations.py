import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.db.migrate_retention import migrate_retention_fields


class ExistingDatabaseMigrationTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
