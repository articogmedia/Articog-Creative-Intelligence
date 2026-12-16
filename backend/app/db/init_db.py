from pathlib import Path

from app.core.config import get_settings
from app.db import models
from app.db.migrate_technical_checks import migrate_technical_checks
from app.db.migrate_retention import migrate_retention_fields
from app.db.migrate_rubric_versions import migrate_rubric_versions
from app.db.migrate_cost_audit import migrate_cost_and_evidence_fields
from app.db.migrate_outcome_records import migrate_outcome_records
from app.db.migrate_ai_response_cache import migrate_ai_response_cache
from app.db.migrate_finding_regeneration import migrate_finding_regeneration
from app.db.migrate_finding_language import migrate_finding_language
from app.db.migrate_review_mode import migrate_review_mode
from app.db.migrate_delivery_qc import migrate_delivery_qc
from app.db.migrate_user_roles import migrate_user_roles
from app.db.migrate_review_assessment import migrate_review_assessment
from app.db.session import engine


def initialize_database() -> None:
    if not models.Base.metadata.tables:
        raise RuntimeError("No database models have been registered.")
    if engine.dialect.name == "sqlite":
        models.Base.metadata.create_all(bind=engine)
        migrate_technical_checks(engine)
        migrate_retention_fields(engine)
        migrate_rubric_versions(engine)
        migrate_cost_and_evidence_fields(engine)
        migrate_outcome_records(engine)
        migrate_ai_response_cache(engine)
        migrate_finding_regeneration(engine)
        migrate_finding_language(engine)
        migrate_review_mode(engine)
        migrate_delivery_qc(engine)
        migrate_user_roles(engine)
        migrate_review_assessment(engine)
    elif engine.dialect.name == "postgresql":
        from alembic import command
        from alembic.config import Config

        alembic_config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        alembic_config.set_main_option(
            "sqlalchemy.url",
            get_settings().database_url.replace("%", "%%"),
        )
        command.upgrade(alembic_config, "head")
    else:
        raise RuntimeError(f"Database dialect {engine.dialect.name!r} is not supported.")


if __name__ == "__main__":
    initialize_database()
    print("Database tables created.")
