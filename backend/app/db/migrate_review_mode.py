from sqlalchemy import Engine, inspect, text


def migrate_review_mode(database_engine: Engine) -> None:
    if "review_jobs" not in set(inspect(database_engine).get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("review_jobs")
    }
    if "review_mode" in columns:
        return
    with database_engine.begin() as connection:
        connection.execute(
            text(
                "ALTER TABLE review_jobs ADD COLUMN review_mode "
                "VARCHAR(24) NOT NULL DEFAULT 'standard'"
            )
        )
