"""Store deterministic technical and audience-risk assessments."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "91f2c8a4d6e0"
down_revision: Union[str, None] = "7d3f0b2a1c9e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("review_jobs")}
    if "technical_status" not in columns:
        op.add_column(
            "review_jobs",
            sa.Column(
                "technical_status",
                sa.String(length=24),
                server_default="incomplete",
                nullable=False,
            ),
        )
    if "audience_risk" not in columns:
        op.add_column(
            "review_jobs",
            sa.Column(
                "audience_risk",
                sa.String(length=24),
                server_default="not_assessed",
                nullable=False,
            ),
        )


def downgrade() -> None:
    op.drop_column("review_jobs", "audience_risk")
    op.drop_column("review_jobs", "technical_status")
