"""deletion operations and tombstones

Revision ID: 0010_deletion
Revises: 0009_exports
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0010_deletion"
down_revision = "0009_exports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deletion_operation",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("archive_count", sa.Integer(), nullable=False),
        sa.Column("cleanup_status", sa.String(24), nullable=False),
        sa.Column("manifest_synced", sa.Boolean(), nullable=False),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_deletion_owner_form_key"),
    )
    op.create_index("ix_deletion_operation_owner_id", "deletion_operation", ["owner_id"])
    op.create_table(
        "deletion_tombstone",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("operation_id", sa.String(36), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("record_id", sa.String(36), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["operation_id"], ["deletion_operation.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "operation_id", "target_type", "target_id",
            name="uq_deletion_tombstone_operation_target",
        ),
    )
    for column in ("operation_id", "owner_id", "target_id", "record_id"):
        op.create_index(
            f"ix_deletion_tombstone_{column}", "deletion_tombstone", [column]
        )


def downgrade() -> None:
    for column in ("operation_id", "owner_id", "target_id", "record_id"):
        op.drop_index(f"ix_deletion_tombstone_{column}", table_name="deletion_tombstone")
    op.drop_table("deletion_tombstone")
    op.drop_index("ix_deletion_operation_owner_id", table_name="deletion_operation")
    op.drop_table("deletion_operation")
