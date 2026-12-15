from sqlalchemy import Engine, inspect, text


def migrate_cost_and_evidence_fields(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    tables = set(inspector.get_table_names())
    job_columns = (
        {column["name"] for column in inspector.get_columns("review_jobs")}
        if "review_jobs" in tables
        else set()
    )
    evidence_columns = (
        {column["name"] for column in inspector.get_columns("evidence")}
        if "evidence" in tables
        else set()
    )
    with database_engine.begin() as connection:
        for column, sql_type in (
            ("estimated_cost_micros", "INTEGER"),
            ("estimated_duration_seconds", "INTEGER"),
            ("cost_limit_micros", "INTEGER"),
            ("ai_usage_json", "JSON NOT NULL DEFAULT '[]'"),
        ):
            if "review_jobs" in tables and column not in job_columns:
                connection.execute(
                    text(f"ALTER TABLE review_jobs ADD COLUMN {column} {sql_type}")
                )
        if "evidence" in tables and "reviewer" not in evidence_columns:
            connection.execute(
                text("ALTER TABLE evidence ADD COLUMN reviewer VARCHAR(120)")
            )
