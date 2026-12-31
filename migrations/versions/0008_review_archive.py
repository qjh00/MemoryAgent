"""review drafts, current archives and source links for T11

Revision ID: 0008_review_archive
Revises: 0007_fact_candidates
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0008_review_archive"
down_revision = "0007_fact_candidates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _time():
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "review_draft",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("uncertainty_json", sa.JSON(), nullable=False),
        sa.Column("source_content_hash", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("form_key", sa.String(200), nullable=True),
        sa.Column("reviewed_at", _time(), nullable=True),
        sa.Column("created_at", _time(), nullable=False),
        sa.Column("updated_at", _time(), nullable=False),
        sa.UniqueConstraint("source_record_id", name="uq_review_draft_record"),
    )
    op.create_index("ix_review_draft_owner_id", "review_draft", ["owner_id"])

    op.create_table(
        "current_archive",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("current_text", sa.Text(), nullable=False),
        sa.Column("event_time_json", sa.JSON(), nullable=False),
        sa.Column("uncertainty_json", sa.JSON(), nullable=False),
        sa.Column("source_content_hash", sa.String(64), nullable=False),
        sa.Column("draft_version", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", _time(), nullable=False),
        sa.Column("confirm_key", sa.String(200), nullable=False),
        sa.Column("created_at", _time(), nullable=False),
        sa.Column("updated_at", _time(), nullable=False),
        sa.UniqueConstraint("source_record_id", name="uq_current_archive_record"),
    )
    op.create_index("ix_current_archive_owner_id", "current_archive", ["owner_id"])

    op.create_table(
        "archive_source_link",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("archive_id", sa.String(36), sa.ForeignKey("current_archive.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_record_id", sa.String(36), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=True),
        sa.Column("evidence_status", sa.String(24), nullable=False),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("is_user_added", sa.Boolean(), nullable=False),
        sa.Column("created_at", _time(), nullable=False),
    )
    op.create_index("ix_archive_source_link_archive_id", "archive_source_link", ["archive_id"])


def downgrade() -> None:
    op.drop_index("ix_archive_source_link_archive_id", table_name="archive_source_link")
    op.drop_table("archive_source_link")
    op.drop_index("ix_current_archive_owner_id", table_name="current_archive")
    op.drop_table("current_archive")
    op.drop_index("ix_review_draft_owner_id", table_name="review_draft")
    op.drop_table("review_draft")
