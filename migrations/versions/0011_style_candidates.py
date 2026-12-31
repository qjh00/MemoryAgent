"""style runs and candidates

Revision ID: 0011_style_candidates
Revises: 0010_deletion
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0011_style_candidates"
down_revision = "0010_deletion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "model_grant",
        sa.Column("request_options_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.add_column(
        "analysis_job",
        sa.Column("request_options_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_table(
        "style_run",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id"), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("analysis_item.id"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("style", sa.String(16), nullable=False),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("archive_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("uncertainty_note", sa.Text(), nullable=True),
        sa.Column("prompt_id", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("style IN ('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI')", name="ck_style_run_code"),
        sa.CheckConstraint("source_type IN ('ORIGINAL', 'ARCHIVE')", name="ck_style_run_source"),
        sa.CheckConstraint("status IN ('CANDIDATE_PENDING', 'FAILED')", name="ck_style_run_status"),
    )
    for column in ("job_id", "item_id", "source_record_id"):
        op.create_index(f"ix_style_run_{column}", "style_run", [column])
    op.create_table(
        "style_candidate",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("style_run.id"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id"), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("analysis_item.id"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("style", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column("uncertainty_note", sa.Text(), nullable=True),
        sa.Column("adopted_draft_id", sa.String(36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("style IN ('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI')", name="ck_style_candidate_code"),
        sa.CheckConstraint("status IN ('PENDING', 'EDITED', 'ADOPTED', 'DISCARDED')", name="ck_style_candidate_status"),
        sa.UniqueConstraint("run_id", name="uq_style_candidate_run"),
    )
    for column in ("job_id", "item_id", "source_record_id", "owner_id"):
        op.create_index(f"ix_style_candidate_{column}", "style_candidate", [column])


def downgrade() -> None:
    op.drop_column("analysis_job", "request_options_json")
    op.drop_column("model_grant", "request_options_json")
    for column in ("job_id", "item_id", "source_record_id", "owner_id"):
        op.drop_index(f"ix_style_candidate_{column}", table_name="style_candidate")
    op.drop_table("style_candidate")
    for column in ("job_id", "item_id", "source_record_id"):
        op.drop_index(f"ix_style_run_{column}", table_name="style_run")
    op.drop_table("style_run")
