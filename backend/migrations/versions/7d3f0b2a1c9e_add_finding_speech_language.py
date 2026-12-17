"""Store detected speech language on findings."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "7d3f0b2a1c9e"
down_revision: Union[str, None] = "62c9d3f0e811"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("findings")}
    if "speech_language" not in columns:
        op.add_column("findings", sa.Column("speech_language", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "speech_language")
