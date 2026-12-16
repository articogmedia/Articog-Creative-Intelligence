"""Add review mode to review jobs.

Revision ID: 19db3ab4a8f0
Revises: 64e4a1daee25
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "19db3ab4a8f0"
down_revision: Union[str, None] = "64e4a1daee25"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column(
            "review_jobs",
            sa.Column(
                "review_mode",
                sa.String(length=24),
                server_default="standard",
                nullable=False,
            ),
        )
        return
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("review_jobs")}
    if "review_mode" not in columns:
        op.add_column(
            "review_jobs",
            sa.Column(
                "review_mode",
                sa.String(length=24),
                server_default="standard",
                nullable=False,
            ),
        )


def downgrade() -> None:
    if context.is_offline_mode():
        op.drop_column("review_jobs", "review_mode")
        return
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("review_jobs")}
    if "review_mode" in columns:
        op.drop_column("review_jobs", "review_mode")
