"""Map legacy reviewer accounts to the creative director role."""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect


revision: str = "b7e4c1d9a2f6"
down_revision: Union[str, None] = "a81360d61d5e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if "users" not in inspector.get_table_names():
        return
    role_constraint = next(
        (
            constraint
            for constraint in inspector.get_check_constraints("users")
            if constraint.get("name") == "ck_users_role"
        ),
        None,
    )
    expected_roles = (
        "role IN ('admin', 'producer', 'creative_director', 'editor', "
        "'marketer', 'qc_lead', 'legal_reviewer', 'client', 'reviewer')"
    )
    if role_constraint is None or expected_roles not in (role_constraint.get("sqltext") or ""):
        with op.batch_alter_table("users") as batch:
            if role_constraint is not None:
                batch.drop_constraint("ck_users_role", type_="check")
            batch.create_check_constraint("ck_users_role", expected_roles)
    op.execute("UPDATE users SET role = 'creative_director' WHERE role = 'reviewer'")


def downgrade() -> None:
    op.execute(
        "UPDATE users SET role = 'reviewer' "
        "WHERE role NOT IN ('admin', 'editor', 'reviewer')"
    )
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_role", type_="check")
        batch.create_check_constraint(
            "ck_users_role",
            "role IN ('admin', 'reviewer', 'editor')",
        )
