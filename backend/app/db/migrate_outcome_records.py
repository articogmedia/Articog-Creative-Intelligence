from sqlalchemy import Engine, inspect, text


def migrate_outcome_records(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    if "outcome_records" not in set(inspector.get_table_names()):
        return

    columns = {column["name"] for column in inspector.get_columns("outcome_records")}
    additions = (
        ("asset_id", "VARCHAR(36)"),
        ("creative_version_hash", "VARCHAR(64)"),
        ("platform_account", "VARCHAR(240)"),
        ("goal", "VARCHAR(240)"),
        ("metric_definition", "VARCHAR(500)"),
        ("observation_horizon", "VARCHAR(120)"),
        ("spend", "VARCHAR(120)"),
        ("audience", "VARCHAR(500)"),
        ("placements", "VARCHAR(500)"),
        ("consent", "BOOLEAN"),
        ("client_id", "VARCHAR(128)"),
        ("media_hash", "VARCHAR(64)"),
        ("version", "INTEGER"),
        ("pre_release_findings_json", "JSON NOT NULL DEFAULT '[]'"),
    )
    with database_engine.begin() as connection:
        for column, sql_type in additions:
            if column not in columns:
                connection.execute(
                    text(f"ALTER TABLE outcome_records ADD COLUMN {column} {sql_type}")
                )
