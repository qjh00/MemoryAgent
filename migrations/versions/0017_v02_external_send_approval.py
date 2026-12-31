"""v02 external synthetic send approval

Revision ID: 0017_external_approval
Revises: 0016_knowledge_input_hash
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0017_external_approval"
down_revision = "0016_knowledge_input_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "external_send_approval",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("max_calls", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_via", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('FACT_EXTRACT', 'STYLE_REWRITE', 'KNOWLEDGE_ORGANIZE')",
            name="ck_external_approval_action",
        ),
        sa.CheckConstraint("max_calls >= 1", name="ck_external_approval_max_calls"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_external_approval_max_attempts"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED')", name="ck_external_approval_status"
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["app_user.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["policy_id"], ["budget_policy.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_external_send_approval_owner_id", "external_send_approval", ["owner_id"]
    )
    op.create_index(
        "ix_external_send_approval_policy_id", "external_send_approval", ["policy_id"]
    )
    op.create_table(
        "external_send_approval_item",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("approval_id", sa.String(length=36), nullable=False),
        sa.Column("source_record_id", sa.String(length=36), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(content_hash) = 64", name="ck_external_approval_hash"
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["external_send_approval.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"], ["source_record.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "approval_id", "source_record_id", name="uq_external_approval_record"
        ),
    )
    op.create_index(
        "ix_external_send_approval_item_approval_id",
        "external_send_approval_item",
        ["approval_id"],
    )
    op.create_index(
        "ix_external_send_approval_item_source_record_id",
        "external_send_approval_item",
        ["source_record_id"],
    )
    # 迁移环境在 SQLite batch 重建期间临时关闭外键，并在提交前执行
    # foreign_key_check；应用运行时的 RESTRICT 行为不变。
    with op.batch_alter_table("model_grant") as batch:
        batch.add_column(sa.Column("external_approval_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_model_grant_external_approval",
            "external_send_approval",
            ["external_approval_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index(
            "ix_model_grant_external_approval_id", ["external_approval_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("model_grant") as batch:
        batch.drop_index("ix_model_grant_external_approval_id")
        batch.drop_constraint("fk_model_grant_external_approval", type_="foreignkey")
        batch.drop_column("external_approval_id")
    op.drop_index(
        "ix_external_send_approval_item_source_record_id",
        table_name="external_send_approval_item",
    )
    op.drop_index(
        "ix_external_send_approval_item_approval_id",
        table_name="external_send_approval_item",
    )
    op.drop_table("external_send_approval_item")
    op.drop_index("ix_external_send_approval_policy_id", table_name="external_send_approval")
    op.drop_index("ix_external_send_approval_owner_id", table_name="external_send_approval")
    op.drop_table("external_send_approval")
