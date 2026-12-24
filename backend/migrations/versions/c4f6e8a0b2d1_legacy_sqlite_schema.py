"""Bring legacy schemas up to the current additive schema."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text


revision: str = "c4f6e8a0b2d1"
down_revision: Union[str, None] = "72a6c1d9e4f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_missing_column(table_name: str, column: sa.Column) -> None:
    inspector = inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return
    columns = {item["name"] for item in inspector.get_columns(table_name)}
    if column.name not in columns:
        op.add_column(table_name, column)


def upgrade() -> None:
    bind = op.get_bind()
    if "ai_response_cache" not in inspect(bind).get_table_names():
        op.create_table(
            "ai_response_cache",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("workspace_id", sa.String(128), nullable=False),
            sa.Column("operation", sa.String(64), nullable=False),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("model", sa.String(128), nullable=False),
            sa.Column("prompt_version", sa.Integer(), nullable=False),
            sa.Column("rubric_version", sa.Integer(), nullable=False),
            sa.Column("prompt_hash", sa.String(64), nullable=False),
            sa.Column("response_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "workspace_id",
                "operation",
                "content_hash",
                "model",
                "prompt_version",
                "rubric_version",
                "prompt_hash",
                name="uq_ai_response_cache_key",
            ),
        )
    cache_indexes = {
        item["name"] for item in inspect(bind).get_indexes("ai_response_cache")
    }
    if "ix_ai_response_cache_workspace_id" not in cache_indexes:
        op.create_index(
            "ix_ai_response_cache_workspace_id",
            "ai_response_cache",
            ["workspace_id"],
        )

    additions = {
        "projects": [
            sa.Column("retention_days", sa.Integer(), nullable=False, server_default="30"),
        ],
        "assets": [
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        ],
        "review_jobs": [
            sa.Column("review_mode", sa.String(24), nullable=False, server_default="standard"),
            sa.Column(
                "technical_status",
                sa.String(24),
                nullable=False,
                server_default="incomplete",
            ),
            sa.Column(
                "audience_risk",
                sa.String(24),
                nullable=False,
                server_default="not_assessed",
            ),
            sa.Column("check_results_json", sa.JSON(), nullable=False, server_default=text("'[]'")),
            sa.Column("ai_usage_json", sa.JSON(), nullable=False, server_default=text("'[]'")),
            sa.Column("rubric_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("estimated_cost_micros", sa.Integer(), nullable=True),
            sa.Column("estimated_duration_seconds", sa.Integer(), nullable=True),
            sa.Column("cost_limit_micros", sa.Integer(), nullable=True),
            sa.Column("delivery_profile_id", sa.String(64), nullable=True),
            sa.Column("delivery_profile_json", sa.JSON(), nullable=True),
            sa.Column("reference_master_asset_id", sa.String(36), nullable=True),
        ],
        "findings": [
            sa.Column("category", sa.String(32), nullable=False, server_default="technical"),
            sa.Column(
                "human_verification_required",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
            sa.Column("merged_sources", sa.JSON(), nullable=False, server_default=text("'[]'")),
            sa.Column(
                "verification_status",
                sa.String(24),
                nullable=False,
                server_default="not_required",
            ),
            sa.Column(
                "verification_source",
                sa.String(24),
                nullable=False,
                server_default="original",
            ),
            sa.Column("dedupe_key", sa.String(64), nullable=True),
            sa.Column("ai_generated_shot", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("regeneration_prompt", sa.Text(), nullable=True),
            sa.Column("speech_language", sa.String(24), nullable=True),
            sa.Column("rubric_version", sa.Integer(), nullable=False, server_default="1"),
        ],
        "evidence": [
            sa.Column("end_seconds", sa.Float(), nullable=True),
            sa.Column("evidence_class", sa.String(1), nullable=False, server_default="A"),
            sa.Column("reviewer", sa.String(120), nullable=True),
        ],
        "review_approvals": [
            sa.Column("reviewer_user_id", sa.String(36), nullable=True),
        ],
        "reviewer_decisions": [
            sa.Column("reviewer_user_id", sa.String(36), nullable=True),
        ],
        "outcome_records": [
            sa.Column("asset_id", sa.String(36), nullable=True),
            sa.Column("creative_version_hash", sa.String(64), nullable=True),
            sa.Column("platform_account", sa.String(240), nullable=True),
            sa.Column("goal", sa.String(240), nullable=True),
            sa.Column("metric_definition", sa.String(500), nullable=True),
            sa.Column("observation_horizon", sa.String(120), nullable=True),
            sa.Column("spend", sa.String(120), nullable=True),
            sa.Column("audience", sa.String(500), nullable=True),
            sa.Column("placements", sa.String(500), nullable=True),
            sa.Column("consent", sa.Boolean(), nullable=True),
            sa.Column("client_id", sa.String(128), nullable=True),
            sa.Column("media_hash", sa.String(64), nullable=True),
            sa.Column("version", sa.Integer(), nullable=True),
            sa.Column(
                "pre_release_findings_json",
                sa.JSON(),
                nullable=False,
                server_default=text("'[]'"),
            ),
        ],
    }
    for table_name, columns in additions.items():
        for column in columns:
            _add_missing_column(table_name, column)

    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if "findings" in tables:
        finding_columns = {item["name"] for item in inspector.get_columns("findings")}
        if {"dedupe_key", "id"}.issubset(finding_columns):
            bind.execute(text("UPDATE findings SET dedupe_key = id WHERE dedupe_key IS NULL"))
        if "severity" in finding_columns:
            bind.execute(
                text(
                    """
                    UPDATE findings
                    SET severity = CASE
                        WHEN severity IN ('critical', 'high', 'must_fix') THEN 'must_fix'
                        WHEN severity IN ('medium', 'should_fix') THEN 'should_fix'
                        ELSE 'can_accept'
                    END
                    """
                )
            )
        if "recommendation" in finding_columns:
            bind.execute(
                text(
                    "UPDATE findings SET recommendation = "
                    "'Review the measured evidence and confirm whether corrective action is required.' "
                    "WHERE recommendation IS NULL"
                )
            )
    if "evidence" in tables:
        evidence_columns = {item["name"] for item in inspector.get_columns("evidence")}
        if {"end_seconds", "start_seconds"}.issubset(evidence_columns):
            bind.execute(
                text("UPDATE evidence SET end_seconds = start_seconds WHERE end_seconds IS NULL")
            )
    if "users" in tables:
        bind.execute(
            text("UPDATE users SET role = 'creative_director' WHERE role = 'reviewer'")
        )

    indexes = {
        item["name"]
        for item in inspect(bind).get_indexes("findings")
    } if "findings" in tables else set()
    if (
        "findings" in tables
        and "uq_findings_job_dedupe" not in indexes
        and {"workspace_id", "job_id", "dedupe_key"}.issubset(
            {item["name"] for item in inspect(bind).get_columns("findings")}
        )
    ):
        op.create_index(
            "uq_findings_job_dedupe",
            "findings",
            ["workspace_id", "job_id", "dedupe_key"],
            unique=True,
        )


def downgrade() -> None:
    # Keep legacy data intact if this compatibility revision is reverted.
    pass
