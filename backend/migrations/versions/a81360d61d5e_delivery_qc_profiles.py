"""Add buyer profile data to delivery-QC jobs.

Revision ID: a81360d61d5e
Revises: 3a8b7c9d1e2f
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "a81360d61d5e"
down_revision: Union[str, None] = "3a8b7c9d1e2f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = (
        set()
        if context.is_offline_mode()
        else {column["name"] for column in inspect(op.get_bind()).get_columns("review_jobs")}
    )
    additions = (
        ("delivery_profile_id", sa.String(length=64)),
        ("delivery_profile_json", sa.JSON()),
        ("reference_master_asset_id", sa.String(length=36)),
    )
    for column_name, column_type in additions:
        if context.is_offline_mode() or column_name not in columns:
            op.add_column(
                "review_jobs",
                sa.Column(column_name, column_type, nullable=True),
            )


def downgrade() -> None:
    if context.is_offline_mode():
        columns = {
            "delivery_profile_id",
            "delivery_profile_json",
            "reference_master_asset_id",
        }
    else:
        columns = {
            column["name"]
            for column in inspect(op.get_bind()).get_columns("review_jobs")
        }
    for column_name in (
        "reference_master_asset_id",
        "delivery_profile_json",
        "delivery_profile_id",
    ):
        if column_name in columns:
            op.drop_column("review_jobs", column_name)
