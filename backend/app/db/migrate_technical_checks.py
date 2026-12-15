from sqlalchemy import Engine, inspect, text

from app.db.session import engine


def migrate_technical_checks(database_engine: Engine = engine) -> None:
    inspector = inspect(database_engine)
    table_names = set(inspector.get_table_names())
    if not {"review_jobs", "findings", "evidence"}.issubset(table_names):
        return

    job_columns = {column["name"] for column in inspector.get_columns("review_jobs")}
    finding_columns = {column["name"] for column in inspector.get_columns("findings")}
    evidence_columns = {column["name"] for column in inspector.get_columns("evidence")}

    with database_engine.begin() as connection:
        if "check_results_json" not in job_columns:
            connection.execute(
                text("ALTER TABLE review_jobs ADD COLUMN check_results_json JSON NOT NULL DEFAULT '[]'")
            )
        if "category" not in finding_columns:
            connection.execute(
                text("ALTER TABLE findings ADD COLUMN category VARCHAR(32) NOT NULL DEFAULT 'technical'")
            )
        if "human_verification_required" not in finding_columns:
            connection.execute(
                text(
                    "ALTER TABLE findings ADD COLUMN human_verification_required "
                    "BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
        if "merged_sources" not in finding_columns:
            connection.execute(
                text(
                    "ALTER TABLE findings ADD COLUMN merged_sources JSON NOT NULL DEFAULT '[]'"
                )
            )
        if "verification_status" not in finding_columns:
            connection.execute(
                text(
                    "ALTER TABLE findings ADD COLUMN verification_status "
                    "VARCHAR(24) NOT NULL DEFAULT 'not_required'"
                )
            )
        if "verification_source" not in finding_columns:
            connection.execute(
                text(
                    "ALTER TABLE findings ADD COLUMN verification_source "
                    "VARCHAR(24) NOT NULL DEFAULT 'original'"
                )
            )
        if "dedupe_key" not in finding_columns:
            connection.execute(text("ALTER TABLE findings ADD COLUMN dedupe_key VARCHAR(64)"))
            connection.execute(text("UPDATE findings SET dedupe_key = id WHERE dedupe_key IS NULL"))
        if "evidence_class" not in evidence_columns:
            connection.execute(
                text("ALTER TABLE evidence ADD COLUMN evidence_class VARCHAR(1) NOT NULL DEFAULT 'A'")
            )
        if "end_seconds" in evidence_columns:
            connection.execute(
                text("UPDATE evidence SET end_seconds = start_seconds WHERE end_seconds IS NULL")
            )
        connection.execute(
            text(
                """
                UPDATE findings
                SET severity = CASE
                    WHEN severity IN ('critical', 'high', 'must_fix') THEN 'must_fix'
                    WHEN severity IN ('medium', 'should_fix') THEN 'should_fix'
                    ELSE 'can_accept'
                END
                """
            )
        )
        if "recommendation" in {column["name"] for column in inspector.get_columns("findings")}:
            connection.execute(
                text(
                    """
                    UPDATE findings
                    SET recommendation = 'Review the measured evidence and confirm whether corrective action is required.'
                    WHERE recommendation IS NULL
                    """
                )
            )
        connection.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_findings_job_dedupe
                ON findings (workspace_id, job_id, dedupe_key)
                """
            )
        )


if __name__ == "__main__":
    migrate_technical_checks()
