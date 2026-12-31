"""grant and budget baseline for T08

Revision ID: 0005_grant_budget
Revises: 0004_feishu
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision: str = "0005_grant_budget"
down_revision: str | None = "0004_feishu"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "budget_policy",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_test_only", sa.Boolean(), nullable=False),
        sa.Column("max_records_per_batch", sa.Integer(), nullable=False),
        sa.Column("max_calls_per_batch", sa.Integer(), nullable=False),
        sa.Column("max_total_calls", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens_per_batch", sa.Integer(), nullable=False),
        sa.Column("max_total_output_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens_per_call", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("cost_limit", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("is_active IN (0, 1)", name="ck_budget_policy_active"),
        sa.CheckConstraint("is_test_only IN (0, 1)", name="ck_budget_policy_test_only"),
        sa.CheckConstraint("max_records_per_batch >= 1", name="ck_budget_policy_records"),
        sa.CheckConstraint("max_calls_per_batch >= 1", name="ck_budget_policy_batch_calls"),
        sa.CheckConstraint("max_total_calls >= 0", name="ck_budget_policy_total_calls"),
        sa.CheckConstraint("max_output_tokens_per_batch >= 1", name="ck_budget_policy_batch_tokens"),
        sa.CheckConstraint("max_total_output_tokens >= 0", name="ck_budget_policy_total_tokens"),
        sa.CheckConstraint("output_tokens_per_call >= 1", name="ck_budget_policy_reserve_tokens"),
        sa.ForeignKeyConstraint(["owner_id"], ["app_user.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_budget_policy_owner_id", "budget_policy", ["owner_id"])

    op.create_table(
        "budget_usage",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("reserved_calls", sa.Integer(), nullable=False),
        sa.Column("consumed_calls", sa.Integer(), nullable=False),
        sa.Column("reserved_output_tokens", sa.Integer(), nullable=False),
        sa.Column("consumed_output_tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("reserved_calls >= 0", name="ck_budget_usage_reserved_calls"),
        sa.CheckConstraint("consumed_calls >= 0", name="ck_budget_usage_consumed_calls"),
        sa.CheckConstraint("reserved_output_tokens >= 0", name="ck_budget_usage_reserved_tokens"),
        sa.CheckConstraint("consumed_output_tokens >= 0", name="ck_budget_usage_consumed_tokens"),
        sa.ForeignKeyConstraint(["policy_id"], ["budget_policy.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_budget_usage_policy_id", "budget_usage", ["policy_id"], unique=True)

    op.create_table(
        "model_grant",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("schema_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("input_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("scope_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("excluded_strict_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("budget_policy_id", sa.String(length=36), nullable=True),
        sa.Column("budget_usage_id", sa.String(length=36), nullable=True),
        sa.Column("budget_state", sa.String(length=16), nullable=False),
        sa.Column("trace_id", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('FACT_EXTRACT', 'STYLE_REWRITE', 'KNOWLEDGE_ORGANIZE')",
            name="ck_model_grant_action",
        ),
        sa.CheckConstraint(
            "status IN ('PREVIEW', 'CONFIRMED', 'CANCELLED', 'EXPIRED', 'CONSUMED', 'REVOKED')",
            name="ck_model_grant_status",
        ),
        sa.CheckConstraint("record_count >= 0", name="ck_model_grant_record_count"),
        sa.CheckConstraint("excluded_strict_count >= 0", name="ck_model_grant_excluded_strict"),
        sa.CheckConstraint("length(request_fingerprint) = 64", name="ck_model_grant_fingerprint"),
        sa.CheckConstraint(
            "budget_state IN ('NONE', 'RESERVED', 'CONSUMED', 'RELEASED')",
            name="ck_model_grant_budget_state",
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["app_user.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["budget_policy_id"], ["budget_policy.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["budget_usage_id"], ["budget_usage.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_model_grant_owner_form_key"),
    )
    op.create_index("ix_model_grant_owner_id", "model_grant", ["owner_id"])
    op.create_index("ix_model_grant_status", "model_grant", ["status"])


def downgrade() -> None:
    op.drop_index("ix_model_grant_status", table_name="model_grant")
    op.drop_index("ix_model_grant_owner_id", table_name="model_grant")
    op.drop_table("model_grant")
    op.drop_index("ix_budget_usage_policy_id", table_name="budget_usage")

    op.drop_table("budget_usage")
    op.drop_index("ix_budget_policy_owner_id", table_name="budget_policy")
    op.drop_table("budget_policy")
