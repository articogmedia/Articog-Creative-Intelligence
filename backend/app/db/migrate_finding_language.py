from sqlalchemy import Engine, inspect, text


def migrate_finding_language(database_engine: Engine) -> None:
    if "findings" not in set(inspect(database_engine).get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("findings")
    }
    if "speech_language" in columns:
        return
    with database_engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE findings ADD COLUMN speech_language VARCHAR(24)")
        )
