"""Add immutable workspace buyer delivery profile versions."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "72a6c1d9e4f0"
down_revision: Union[str, None] = "0e5b7c9a1d3f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "delivery_profile_versions" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "delivery_profile_versions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workspace_id", sa.String(length=128), nullable=False),
            sa.Column("profile_id", sa.String(length=64), nullable=False),
            sa.Column("version_number", sa.Integer(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("profile_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "workspace_id",
                "profile_id",
                "version_number",
                name="uq_delivery_profile_version",
            ),
        )
    indexes = {
        index["name"]
        for index in inspect(op.get_bind()).get_indexes("delivery_profile_versions")
    }
    if "ix_delivery_profile_versions_workspace_id" not in indexes:
        op.create_index(
            "ix_delivery_profile_versions_workspace_id",
            "delivery_profile_versions",
            ["workspace_id"],
        )
    if "ix_delivery_profile_active" not in indexes:
        op.create_index(
            "ix_delivery_profile_active",
            "delivery_profile_versions",
            ["workspace_id", "profile_id", "active"],
        )


def downgrade() -> None:
    op.drop_index("ix_delivery_profile_active", table_name="delivery_profile_versions")
    op.drop_index("ix_delivery_profile_versions_workspace_id", table_name="delivery_profile_versions")
    op.drop_table("delivery_profile_versions")
