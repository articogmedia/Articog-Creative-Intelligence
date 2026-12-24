"""Store pre-release findings with outcome records."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "0e5b7c9a1d3f"
down_revision: Union[str, None] = "91f2c8a4d6e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("outcome_records")}
    if "pre_release_findings_json" not in columns:
        op.add_column(
            "outcome_records",
            sa.Column(
                "pre_release_findings_json",
                sa.JSON(),
                server_default=sa.text("'[]'"),
                nullable=False,
            ),
        )


def downgrade() -> None:
    op.drop_column("outcome_records", "pre_release_findings_json")
