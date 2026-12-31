"""fact extraction runs and pending candidates for T10

Revision ID: 0007_fact_candidates
Revises: 0006_analysis_jobs
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0007_fact_candidates"
down_revision = "0006_analysis_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _time():
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "fact_extraction_run",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("analysis_item.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("unresolved_json", sa.JSON(), nullable=False),
        sa.Column("prompt_id", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", _time(), nullable=False),
        sa.UniqueConstraint("item_id", "attempt_no", name="uq_fact_run_item_attempt"),
    )
    op.create_index("ix_fact_run_job", "fact_extraction_run", ["job_id"])

    op.create_table(
        "fact_candidate",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("fact_extraction_run.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("source_record_id", sa.String(36), nullable=False),
        sa.Column("candidate_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("evidence_status", sa.String(24), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("event_key", sa.String(80), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("reviewed_at", _time(), nullable=True),
        sa.Column("created_at", _time(), nullable=False),
        sa.UniqueConstraint("run_id", "candidate_key", name="uq_fact_candidate_run_key"),
    )
    op.create_index(
        "ix_fact_candidate_record_status", "fact_candidate", ["source_record_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_fact_candidate_record_status", table_name="fact_candidate")
    op.drop_table("fact_candidate")
    op.drop_index("ix_fact_run_job", table_name="fact_extraction_run")
    op.drop_table("fact_extraction_run")
