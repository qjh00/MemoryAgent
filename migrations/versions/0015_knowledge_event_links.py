"""user-confirmed knowledge event links

Revision ID: 0015_knowledge_event_links
Revises: 0014_knowledge_suggestions
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0015_knowledge_event_links"
down_revision = "0014_knowledge_suggestions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_event_link",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("knowledge_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("archive_id", sa.String(36), sa.ForeignKey("current_archive.id"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("archive_version", sa.Integer(), nullable=False),
        sa.Column("archive_hash", sa.String(64), nullable=False),
        sa.Column("link_note", sa.String(300), nullable=True),
        sa.Column("created_by", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("knowledge_item_id", "archive_id", name="uq_knowledge_event_link"),
        sa.CheckConstraint("created_by = 'USER'", name="ck_knowledge_event_link_user"),
    )
    op.create_index("ix_knowledge_event_archive", "knowledge_event_link", ["archive_id"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_event_archive", table_name="knowledge_event_link")
    op.drop_table("knowledge_event_link")
