from sqlalchemy import Engine, inspect, text


def migrate_finding_regeneration(database_engine: Engine) -> None:
    if "findings" not in set(inspect(database_engine).get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("findings")
    }
    with database_engine.begin() as connection:
        if "ai_generated_shot" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE findings ADD COLUMN ai_generated_shot "
                    "BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
        if "regeneration_prompt" not in columns:
            connection.execute(
                text("ALTER TABLE findings ADD COLUMN regeneration_prompt TEXT")
            )
