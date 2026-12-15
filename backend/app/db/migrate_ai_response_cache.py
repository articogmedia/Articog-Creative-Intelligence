from sqlalchemy import Engine, inspect, text


def migrate_ai_response_cache(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    if "ai_response_cache" in set(inspector.get_table_names()):
        return

    with database_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE ai_response_cache (
                    id VARCHAR(36) PRIMARY KEY,
                    workspace_id VARCHAR(128) NOT NULL,
                    operation VARCHAR(64) NOT NULL,
                    content_hash VARCHAR(64) NOT NULL,
                    model VARCHAR(128) NOT NULL,
                    prompt_version INTEGER NOT NULL,
                    rubric_version INTEGER NOT NULL,
                    prompt_hash VARCHAR(64) NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at DATETIME NOT NULL,
                    CONSTRAINT uq_ai_response_cache_key UNIQUE (
                        workspace_id,
                        operation,
                        content_hash,
                        model,
                        prompt_version,
                        rubric_version,
                        prompt_hash
                    )
                )
                """
            )
        )
        connection.execute(
            text(
                "CREATE INDEX ix_ai_response_cache_workspace_id "
                "ON ai_response_cache (workspace_id)"
            )
        )
