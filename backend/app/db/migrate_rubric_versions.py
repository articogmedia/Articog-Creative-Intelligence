from sqlalchemy import Engine, inspect, text


def migrate_rubric_versions(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    table_names = set(inspector.get_table_names())
    job_columns = (
        {column["name"] for column in inspector.get_columns("review_jobs")}
        if "review_jobs" in table_names
        else set()
    )
    finding_columns = (
        {column["name"] for column in inspector.get_columns("findings")}
        if "findings" in table_names
        else set()
    )

    with database_engine.begin() as connection:
        if "review_jobs" in table_names and "rubric_version" not in job_columns:
            connection.execute(
                text("ALTER TABLE review_jobs ADD COLUMN rubric_version INTEGER NOT NULL DEFAULT 1")
            )
        if "findings" in table_names and "rubric_version" not in finding_columns:
            connection.execute(
                text("ALTER TABLE findings ADD COLUMN rubric_version INTEGER NOT NULL DEFAULT 1")
            )
