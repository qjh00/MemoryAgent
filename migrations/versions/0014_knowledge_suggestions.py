"""knowledge suggestions and deterministic similarity hints

Revision ID: 0014_knowledge_suggestions
Revises: 0013_knowledge
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0014_knowledge_suggestions"
down_revision = "0013_knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_suggestion",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("knowledge_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("suggested_type", sa.String(32), nullable=False),
        sa.Column("suggested_origin", sa.String(24), nullable=False),
        sa.Column("source_json", sa.JSON(), nullable=False),
        sa.Column("prompt_id", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('PENDING','ACCEPTED','EDITED','REJECTED','LATER')", name="ck_knowledge_suggestion_status"),
    )
    op.create_index("ix_knowledge_suggestion_item", "knowledge_suggestion", ["knowledge_item_id", "status"])
    op.create_table(
        "knowledge_similarity",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("left_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("right_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("method", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("normalized_hash", sa.String(64), nullable=False),
        sa.Column("ignored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("left_item_id", "right_item_id", "method", name="uq_knowledge_similarity_pair"),
        sa.CheckConstraint("status IN ('PENDING','IGNORED')", name="ck_knowledge_similarity_status"),
        sa.CheckConstraint("method = 'NORMALIZED_EXACT'", name="ck_knowledge_similarity_method"),
    )


def downgrade() -> None:
    op.drop_table("knowledge_similarity")
    op.drop_index("ix_knowledge_suggestion_item", table_name="knowledge_suggestion")
    op.drop_table("knowledge_suggestion")
