from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime

JOB_STATUSES = (
    "QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL_SUCCESS", "FAILED_RETRYABLE",
    "FAILED_FINAL", "UNKNOWN_OUTCOME", "CANCEL_REQUESTED", "CANCELLED",
    "BUDGET_BLOCKED", "SECURITY_BLOCKED", "NEEDS_REVIEW",
)
ITEM_STATUSES = (
    "QUEUED", "RUNNING", "SUCCEEDED", "FAILED_RETRYABLE", "FAILED_FINAL",
    "UNKNOWN_OUTCOME", "CANCELLED", "BUDGET_BLOCKED", "SECURITY_BLOCKED",
)


class AnalysisJob(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "analysis_job"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_analysis_job_owner_form_key"),
        CheckConstraint("max_attempts >= 1", name="ck_analysis_job_max_attempts"),
        CheckConstraint("attempt_count >= 0", name="ck_analysis_job_attempt_count"),
        CheckConstraint("initial_reserved_calls >= 0", name="ck_analysis_job_initial_reserved"),
        CheckConstraint("initial_released_calls >= 0", name="ck_analysis_job_initial_released"),
        CheckConstraint("unknown_outcome IN (0, 1)", name="ck_analysis_job_unknown"),
        CheckConstraint("cancel_requested IN (0, 1)", name="ck_analysis_job_cancel"),
        Index("ix_analysis_job_claim", "status", "available_at", "lease_expires_at"),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    grant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("model_grant.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="v1",
        comment="任务创建时固定的 Prompt 版本；重试时继续用同一版本，不随 registry active 变化",
    )
    request_options_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="QUEUED", index=True)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    initial_reserved_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    initial_released_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    lease_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unknown_outcome: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)

    items: Mapped[list["AnalysisItem"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="AnalysisItem.position"
    )


class AnalysisItem(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "analysis_item"
    __table_args__ = (
        UniqueConstraint("job_id", "position", name="uq_analysis_item_job_position"),
        UniqueConstraint("job_id", "source_record_id", name="uq_analysis_item_job_record"),
        CheckConstraint("position >= 0", name="ck_analysis_item_position"),
        CheckConstraint("attempt_count >= 0", name="ck_analysis_item_attempts"),
        Index("ix_analysis_item_job_status", "job_id", "status"),
    )

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False
    )
    source_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    input_content_version: Mapped[int] = mapped_column(Integer, nullable=False)
    input_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="QUEUED")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    result_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    job: Mapped[AnalysisJob] = relationship(back_populates="items")
    calls: Mapped[list["ModelCall"]] = relationship(
        primaryjoin="and_(AnalysisItem.id == foreign(ModelCall.item_id))",
        order_by="ModelCall.attempt_no", viewonly=True,
    )


class ModelCall(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "model_call"
    __table_args__ = (
        UniqueConstraint("item_id", "attempt_no", name="uq_model_call_item_attempt"),
        CheckConstraint("attempt_no >= 1", name="ck_model_call_attempt"),
        CheckConstraint("latency_ms >= 0", name="ck_model_call_latency"),
        CheckConstraint("input_tokens IS NULL OR input_tokens >= 0", name="ck_model_call_input_tokens"),
        CheckConstraint("output_tokens IS NULL OR output_tokens >= 0", name="ck_model_call_output_tokens"),
        CheckConstraint(
            "reserved_output_tokens IS NULL OR reserved_output_tokens >= 0",
            name="ck_model_call_reserved_output",
        ),
        CheckConstraint(
            "settlement_status IN ('LEGACY', 'PENDING', 'UNSENT_REFUNDED', 'ACTUAL', "
            "'ESTIMATED_USAGE_MISSING')",
            name="ck_model_call_settlement_status",
        ),
        Index("ix_model_call_settlement_status", "settlement_status"),
    )

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_item.id", ondelete="RESTRICT"), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    call_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_id: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_class: Mapped[str | None] = mapped_column(String(40), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reserved_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    settlement_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="LEGACY", server_default="LEGACY"
    )
    settled_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    settlement_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class NotificationOutbox(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("job_id", "event_type", name="uq_notification_job_event"),
        CheckConstraint("attempt_count >= 0", name="ck_notification_attempts"),
    )

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
