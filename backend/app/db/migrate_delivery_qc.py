from sqlalchemy import Engine, inspect, text


def migrate_delivery_qc(database_engine: Engine) -> None:
    if "review_jobs" not in set(inspect(database_engine).get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("review_jobs")
    }
    additions = {
        "delivery_profile_id": "VARCHAR(64)",
        "delivery_profile_json": "JSON",
        "reference_master_asset_id": "VARCHAR(36)",
    }
    with database_engine.begin() as connection:
        for column, column_type in additions.items():
            if column not in columns:
                connection.execute(
                    text(f"ALTER TABLE review_jobs ADD COLUMN {column} {column_type}")
                )
