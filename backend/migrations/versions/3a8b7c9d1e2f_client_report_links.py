"""Add scoped client report links.

Revision ID: 3a8b7c9d1e2f
Revises: 19db3ab4a8f0
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "3a8b7c9d1e2f"
down_revision: Union[str, None] = "19db3ab4a8f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode() and "client_report_links" in inspect(op.get_bind()).get_table_names():
        return

    op.create_table(
        "client_report_links",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=128), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["review_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_client_report_links_token_hash"),
    )
    op.create_index(
        "ix_client_report_links_workspace_id",
        "client_report_links",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_client_report_links_workspace_job",
        "client_report_links",
        ["workspace_id", "job_id"],
        unique=False,
    )


def downgrade() -> None:
    if not context.is_offline_mode() and "client_report_links" not in inspect(op.get_bind()).get_table_names():
        return
    op.drop_index("ix_client_report_links_workspace_job", table_name="client_report_links")
    op.drop_index("ix_client_report_links_workspace_id", table_name="client_report_links")
    op.drop_table("client_report_links")
