from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import get_settings
from app.db import models
from app.db.session import engine


ALEMBIC_BASELINE_REVISION = "64e4a1daee25"
LEGACY_SQLITE_TABLES = {"users", "projects", "assets", "review_jobs"}


def initialize_database() -> None:
    if not models.Base.metadata.tables:
        raise RuntimeError("No database models have been registered.")
    if engine.dialect.name not in {"sqlite", "postgresql"}:
        raise RuntimeError(f"Database dialect {engine.dialect.name!r} is not supported.")

    settings = get_settings()
    alembic_config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

    if engine.dialect.name == "sqlite":
        table_names = set(inspect(engine).get_table_names())
        if table_names and "alembic_version" not in table_names:
            if not LEGACY_SQLITE_TABLES.issubset(table_names):
                raise RuntimeError(
                    "The existing SQLite database is not a recognized Articog schema; "
                    "back it up and inspect it before upgrading."
                )
            command.stamp(alembic_config, ALEMBIC_BASELINE_REVISION)

    command.upgrade(alembic_config, "head")


if __name__ == "__main__":
    initialize_database()
    print("Database schema upgraded to Alembic head.")
