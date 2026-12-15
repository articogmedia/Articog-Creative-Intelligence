from app.db import models
from app.db.migrate_technical_checks import migrate_technical_checks
from app.db.migrate_retention import migrate_retention_fields
from app.db.migrate_rubric_versions import migrate_rubric_versions
from app.db.migrate_cost_audit import migrate_cost_and_evidence_fields
from app.db.migrate_outcome_records import migrate_outcome_records
from app.db.migrate_ai_response_cache import migrate_ai_response_cache
from app.db.session import engine


def initialize_database() -> None:
    if not models.Base.metadata.tables:
        raise RuntimeError("No database models have been registered.")
    models.Base.metadata.create_all(bind=engine)
    migrate_technical_checks(engine)
    migrate_retention_fields(engine)
    migrate_rubric_versions(engine)
    migrate_cost_and_evidence_fields(engine)
    migrate_outcome_records(engine)
    migrate_ai_response_cache(engine)


if __name__ == "__main__":
    initialize_database()
    print("Database tables created.")
