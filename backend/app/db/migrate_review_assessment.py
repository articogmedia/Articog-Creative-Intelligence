from sqlalchemy import Engine, inspect, text


def migrate_review_assessment(database_engine: Engine) -> None:
    if "review_jobs" not in set(inspect(database_engine).get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("review_jobs")
    }
    with database_engine.begin() as connection:
        if "technical_status" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE review_jobs ADD COLUMN technical_status "
                    "VARCHAR(24) NOT NULL DEFAULT 'incomplete'"
                )
            )
        if "audience_risk" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE review_jobs ADD COLUMN audience_risk "
                    "VARCHAR(24) NOT NULL DEFAULT 'not_assessed'"
                )
            )
