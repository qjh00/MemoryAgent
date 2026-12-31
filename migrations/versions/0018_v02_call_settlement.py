"""v02 model call output settlement

Revision ID: 0018_call_settlement
Revises: 0017_external_approval
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0018_call_settlement"
down_revision = "0017_external_approval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_call") as batch:
        batch.add_column(sa.Column("reserved_output_tokens", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("settlement_status", sa.String(length=32), nullable=False, server_default="LEGACY")
        )
        batch.add_column(sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column("settlement_version", sa.Integer(), nullable=False, server_default="0")
        )
        batch.create_check_constraint(
            "ck_model_call_reserved_output", "reserved_output_tokens IS NULL OR reserved_output_tokens >= 0"
        )
        batch.create_check_constraint(
            "ck_model_call_settlement_status",
            "settlement_status IN ('LEGACY', 'PENDING', 'UNSENT_REFUNDED', 'ACTUAL', "
            "'ESTIMATED_USAGE_MISSING')",
        )
        batch.create_index("ix_model_call_settlement_status", ["settlement_status"])


def downgrade() -> None:
    with op.batch_alter_table("model_call") as batch:
        batch.drop_index("ix_model_call_settlement_status")
        batch.drop_constraint("ck_model_call_settlement_status", type_="check")
        batch.drop_constraint("ck_model_call_reserved_output", type_="check")
        batch.drop_column("settlement_version")
        batch.drop_column("settled_at")
        batch.drop_column("settlement_status")
        batch.drop_column("reserved_output_tokens")
