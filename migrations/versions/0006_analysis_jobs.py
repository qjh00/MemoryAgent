"""analysis jobs, attempts and metadata outbox for T09

Revision ID: 0006_analysis_jobs
Revises: 0005_grant_budget
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0006_analysis_jobs"
down_revision = "0005_grant_budget"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _time():
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "analysis_job",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("grant_id", sa.String(36), sa.ForeignKey("model_grant.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("initial_reserved_calls", sa.Integer(), nullable=False),
        sa.Column("initial_released_calls", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("trace_id", sa.String(100), nullable=False),
        sa.Column("worker_id", sa.String(100), nullable=True),
        sa.Column("lease_expires_at", _time(), nullable=True),
        sa.Column("lease_version", sa.Integer(), nullable=False),
        sa.Column("available_at", _time(), nullable=False),
        sa.Column("started_at", _time(), nullable=True),
        sa.Column("finished_at", _time(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("unknown_outcome", sa.Boolean(), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("created_at", _time(), nullable=False),
        sa.Column("updated_at", _time(), nullable=False),
        sa.CheckConstraint("max_attempts >= 1", name="ck_analysis_job_max_attempts"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_analysis_job_attempt_count"),
        sa.CheckConstraint("initial_reserved_calls >= 0", name="ck_analysis_job_initial_reserved"),
        sa.CheckConstraint("initial_released_calls >= 0", name="ck_analysis_job_initial_released"),
        sa.CheckConstraint("unknown_outcome IN (0, 1)", name="ck_analysis_job_unknown"),
        sa.CheckConstraint("cancel_requested IN (0, 1)", name="ck_analysis_job_cancel"),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_analysis_job_owner_form_key"),
    )
    op.create_index("ix_analysis_job_owner_id", "analysis_job", ["owner_id"])
    op.create_index("ix_analysis_job_status", "analysis_job", ["status"])
    op.create_index("ix_analysis_job_claim", "analysis_job", ["status", "available_at", "lease_expires_at"])

    op.create_table(
        "analysis_item",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("input_content_version", sa.Integer(), nullable=False),
        sa.Column("input_content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("result_ref", sa.String(200), nullable=True),
        sa.Column("started_at", _time(), nullable=True),
        sa.Column("finished_at", _time(), nullable=True),
        sa.Column("created_at", _time(), nullable=False),
        sa.Column("updated_at", _time(), nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_analysis_item_position"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_analysis_item_attempts"),
        sa.UniqueConstraint("job_id", "position", name="uq_analysis_item_job_position"),
        sa.UniqueConstraint("job_id", "source_record_id", name="uq_analysis_item_job_record"),
    )
    op.create_index("ix_analysis_item_source_record_id", "analysis_item", ["source_record_id"])
    op.create_index("ix_analysis_item_job_status", "analysis_item", ["job_id", "status"])

    op.create_table(
        "model_call",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("analysis_item.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("call_id", sa.String(36), nullable=False, unique=True),
        sa.Column("trace_id", sa.String(100), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("prompt_id", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_class", sa.String(40), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost", sa.Numeric(14, 6), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("started_at", _time(), nullable=False),
        sa.Column("finished_at", _time(), nullable=False),
        sa.Column("created_at", _time(), nullable=False),
        sa.CheckConstraint("attempt_no >= 1", name="ck_model_call_attempt"),
        sa.CheckConstraint("latency_ms >= 0", name="ck_model_call_latency"),
        sa.CheckConstraint("input_tokens IS NULL OR input_tokens >= 0", name="ck_model_call_input_tokens"),
        sa.CheckConstraint("output_tokens IS NULL OR output_tokens >= 0", name="ck_model_call_output_tokens"),
        sa.UniqueConstraint("item_id", "attempt_no", name="uq_model_call_item_attempt"),
    )
    op.create_index("ix_model_call_job_id", "model_call", ["job_id"])

    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(80), nullable=True),
        sa.Column("sent_at", _time(), nullable=True),
        sa.Column("created_at", _time(), nullable=False),
        sa.CheckConstraint("attempt_count >= 0", name="ck_notification_attempts"),
        sa.UniqueConstraint("job_id", "event_type", name="uq_notification_job_event"),
    )
    op.create_index("ix_notification_outbox_job_id", "notification_outbox", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_notification_outbox_job_id", table_name="notification_outbox")
    op.drop_table("notification_outbox")
    op.drop_index("ix_model_call_job_id", table_name="model_call")
    op.drop_table("model_call")
    op.drop_index("ix_analysis_item_job_status", table_name="analysis_item")
    op.drop_index("ix_analysis_item_source_record_id", table_name="analysis_item")
    op.drop_table("analysis_item")
    op.drop_index("ix_analysis_job_claim", table_name="analysis_job")
    op.drop_index("ix_analysis_job_status", table_name="analysis_job")
    op.drop_index("ix_analysis_job_owner_id", table_name="analysis_job")
    op.drop_table("analysis_job")
