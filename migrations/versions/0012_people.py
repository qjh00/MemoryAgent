"""people and source mentions

Revision ID: 0012_people
Revises: 0011_style_candidates
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0012_people"
down_revision = "0011_style_candidates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "person",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("identity_status", sa.String(16), nullable=False),
        sa.Column("canonical_person_id", sa.String(36), nullable=True),
        sa.Column("review_note", sa.String(300), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("identity_status IN ('CANDIDATE','CONFIRMED','IGNORED','LATER')", name="ck_person_status"),
        sa.CheckConstraint("canonical_person_id IS NULL", name="ck_person_no_auto_merge"),
    )
    op.create_index("ix_person_owner_status", "person", ["owner_id", "identity_status"])
    op.create_table(
        "person_mention",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("person_id", sa.String(36), sa.ForeignKey("person.id"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("fact_candidate_id", sa.String(36), nullable=True),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("mention_text", sa.String(100), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('CANDIDATE','CONFIRMED','IGNORED','LATER','STALE')", name="ck_person_mention_status"),
        sa.UniqueConstraint("person_id", "source_record_id", "start_offset", "end_offset", name="uq_person_mention_offset"),
    )
    op.create_index("ix_person_mention_record", "person_mention", ["source_record_id", "status"])
    op.create_index("ix_person_mention_person", "person_mention", ["person_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_person_mention_person", table_name="person_mention")
    op.drop_index("ix_person_mention_record", table_name="person_mention")
    op.drop_table("person_mention")
    op.drop_index("ix_person_owner_status", table_name="person")
    op.drop_table("person")
