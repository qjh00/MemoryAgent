from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class ModelGrant(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "model_grant"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_model_grant_owner_form_key"),
        CheckConstraint(
            "action IN ('FACT_EXTRACT', 'STYLE_REWRITE', 'KNOWLEDGE_ORGANIZE')",
            name="ck_model_grant_action",
        ),
        CheckConstraint(
            "status IN ('PREVIEW', 'CONFIRMED', 'CANCELLED', 'EXPIRED', 'CONSUMED', 'REVOKED')",
            name="ck_model_grant_status",
        ),
        CheckConstraint("record_count >= 0", name="ck_model_grant_record_count"),
        CheckConstraint("excluded_strict_count >= 0", name="ck_model_grant_excluded_strict"),
        CheckConstraint("length(request_fingerprint) = 64", name="ck_model_grant_fingerprint"),
        CheckConstraint(
            "budget_state IN ('NONE', 'RESERVED', 'CONSUMED', 'RELEASED')",
            name="ck_model_grant_budget_state",
        ),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PREVIEW", index=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    input_snapshot_json: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    scope_snapshot_json: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    request_options_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    excluded_strict_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    budget_policy_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("budget_policy.id", ondelete="RESTRICT"), nullable=True
    )
    budget_usage_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("budget_usage.id", ondelete="RESTRICT"), nullable=True
    )
    budget_state: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    external_approval_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("external_send_approval.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )


class ExternalSendApproval(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """One explicit owner approval for exact synthetic records and one model action."""

    __tablename__ = "external_send_approval"
    __table_args__ = (
        CheckConstraint(
            "action IN ('FACT_EXTRACT', 'STYLE_REWRITE', 'KNOWLEDGE_ORGANIZE')",
            name="ck_external_approval_action",
        ),
        CheckConstraint("max_calls >= 1", name="ck_external_approval_max_calls"),
        CheckConstraint("max_attempts >= 1", name="ck_external_approval_max_attempts"),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="ck_external_approval_status"),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    policy_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("budget_policy.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    max_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    approved_via: Mapped[str] = mapped_column(String(32), nullable=False)


class ExternalSendApprovalItem(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "external_send_approval_item"
    __table_args__ = (
        UniqueConstraint(
            "approval_id", "source_record_id", name="uq_external_approval_record"
        ),
        CheckConstraint("length(content_hash) = 64", name="ck_external_approval_hash"),
    )

    approval_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("external_send_approval.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
