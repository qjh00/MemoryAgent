"""knowledge items and tags

Revision ID: 0013_knowledge
Revises: 0012_people
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0013_knowledge"
down_revision = "0012_people"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_item",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("knowledge_type", sa.String(32), nullable=False),
        sa.Column("origin_class", sa.String(24), nullable=False),
        sa.Column("source_title", sa.String(300), nullable=True),
        sa.Column("source_author", sa.String(200), nullable=True),
        sa.Column("source_reference", sa.String(500), nullable=True),
        sa.Column("source_version", sa.String(100), nullable=True),
        sa.Column("page_or_location", sa.String(100), nullable=True),
        sa.Column("source_note", sa.String(500), nullable=True),
        sa.Column("source_status", sa.String(20), nullable=False),
        sa.Column("review_status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_record_id", name="uq_knowledge_item_record"),
        sa.CheckConstraint("knowledge_type IN ('QUOTE','PERSONAL_EXPERIENCE','EXTERNAL_EXPERIENCE','BOOK_EXCERPT')", name="ck_knowledge_type"),
        sa.CheckConstraint("origin_class IN ('PERSONAL_SUMMARY','EXTERNAL_CONTENT')", name="ck_knowledge_origin"),
        sa.CheckConstraint("source_status IN ('UNKNOWN','USER_PROVIDED','CANDIDATE','USER_CONFIRMED')", name="ck_knowledge_source_status"),
        sa.CheckConstraint("review_status IN ('DRAFT','PENDING','CONFIRMED','LATER','REJECTED')", name="ck_knowledge_review"),
    )
    op.create_index("ix_knowledge_owner_type", "knowledge_item", ["owner_id", "knowledge_type", "review_status"])
    op.create_table(
        "knowledge_tag",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("knowledge_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("origin", sa.String(8), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("knowledge_item_id", "name", name="uq_knowledge_tag_name"),
        sa.CheckConstraint("status IN ('CANDIDATE','CONFIRMED','REJECTED')", name="ck_knowledge_tag_status"),
        sa.CheckConstraint("origin IN ('USER','AI')", name="ck_knowledge_tag_origin"),
    )
    op.create_index("ix_knowledge_tag_confirmed", "knowledge_tag", ["name", "status"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_tag_confirmed", table_name="knowledge_tag")
    op.drop_table("knowledge_tag")
    op.drop_index("ix_knowledge_owner_type", table_name="knowledge_item")
    op.drop_table("knowledge_item")
