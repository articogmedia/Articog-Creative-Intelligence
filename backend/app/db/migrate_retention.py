from sqlalchemy import Engine, inspect, text


def migrate_retention_fields(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    tables = set(inspector.get_table_names())
    project_columns = (
        {column["name"] for column in inspector.get_columns("projects")}
        if "projects" in tables
        else set()
    )
    asset_columns = (
        {column["name"] for column in inspector.get_columns("assets")}
        if "assets" in tables
        else set()
    )
    approval_columns = (
        {column["name"] for column in inspector.get_columns("review_approvals")}
        if "review_approvals" in tables
        else set()
    )
    decision_columns = (
        {column["name"] for column in inspector.get_columns("reviewer_decisions")}
        if "reviewer_decisions" in tables
        else set()
    )
    timestamp_type = (
        "TIMESTAMP WITH TIME ZONE"
        if database_engine.dialect.name == "postgresql"
        else "DATETIME"
    )

    with database_engine.begin() as connection:
        if "retention_days" not in project_columns:
            connection.execute(
                text("ALTER TABLE projects ADD COLUMN retention_days INTEGER NOT NULL DEFAULT 30")
            )
        if "deleted_at" not in asset_columns:
            connection.execute(
                text(f"ALTER TABLE assets ADD COLUMN deleted_at {timestamp_type}")
            )
        if "reviewer_user_id" not in approval_columns:
            connection.execute(
                text("ALTER TABLE review_approvals ADD COLUMN reviewer_user_id VARCHAR(36)")
            )
        if "reviewer_user_id" not in decision_columns:
            connection.execute(
                text("ALTER TABLE reviewer_decisions ADD COLUMN reviewer_user_id VARCHAR(36)")
            )
