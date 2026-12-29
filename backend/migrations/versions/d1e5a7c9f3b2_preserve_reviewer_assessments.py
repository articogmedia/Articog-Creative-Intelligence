"""Preserve reviewer-specific claims when findings are merged."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1e5a7c9f3b2"
down_revision: Union[str, None] = "c4f6e8a0b2d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column(
            "reviewer_assessments",
            sa.JSON(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("findings", "reviewer_assessments")
