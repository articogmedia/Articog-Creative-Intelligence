"""Add workspace-scoped film scene records."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "62c9d3f0e811"
down_revision: Union[str, None] = "b7e4c1d9a2f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "film_scenes" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "film_scenes",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workspace_id", sa.String(length=128), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("scene_id", sa.String(length=120), nullable=False),
            sa.Column("story_order", sa.Integer(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("story_pass_hash", sa.String(length=64), nullable=True),
            sa.Column("shot_pass_hash", sa.String(length=64), nullable=True),
            sa.Column("data_json", sa.JSON(), nullable=False),
            sa.Column("intentional_reason", sa.Text(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "workspace_id",
                "project_id",
                "scene_id",
                name="uq_film_scene",
            ),
        )
    indexes = {index["name"] for index in inspect(op.get_bind()).get_indexes("film_scenes")}
    if "ix_film_scenes_story_order" not in indexes:
        op.create_index(
            "ix_film_scenes_story_order",
            "film_scenes",
            ["workspace_id", "project_id", "story_order"],
        )
    if "ix_film_scenes_workspace_id" not in indexes:
        op.create_index("ix_film_scenes_workspace_id", "film_scenes", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_film_scenes_workspace_id", table_name="film_scenes")
    op.drop_index("ix_film_scenes_story_order", table_name="film_scenes")
    op.drop_table("film_scenes")
