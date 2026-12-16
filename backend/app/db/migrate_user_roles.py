from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, inspect, text


def migrate_user_roles(database_engine: Engine) -> None:
    inspector = inspect(database_engine)
    if "users" not in set(inspector.get_table_names()):
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "role" not in columns:
        return

    role_constraint = next(
        (
            constraint
            for constraint in inspector.get_check_constraints("users")
            if constraint.get("name") == "ck_users_role"
        ),
        None,
    )
    if (
        database_engine.dialect.name == "sqlite"
        and role_constraint is not None
        and "creative_director" not in (role_constraint.get("sqltext") or "")
    ):
        with database_engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            try:
                with connection.begin():
                    operations = Operations(MigrationContext.configure(connection))
                    with operations.batch_alter_table("users") as batch:
                        batch.drop_constraint("ck_users_role", type_="check")
                        batch.create_check_constraint(
                            "ck_users_role",
                            "role IN ('admin', 'producer', 'creative_director', 'editor', "
                            "'marketer', 'qc_lead', 'legal_reviewer', 'client', 'reviewer')",
                        )
            finally:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.commit()

    with database_engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET role = 'creative_director' WHERE role = 'reviewer'")
        )
