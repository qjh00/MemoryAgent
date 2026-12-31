from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class BudgetPolicy(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "budget_policy"
    __table_args__ = (
        CheckConstraint("is_active IN (0, 1)", name="ck_budget_policy_active"),
        CheckConstraint("is_test_only IN (0, 1)", name="ck_budget_policy_test_only"),
        CheckConstraint("max_records_per_batch >= 1", name="ck_budget_policy_records"),
        CheckConstraint("max_calls_per_batch >= 1", name="ck_budget_policy_batch_calls"),
        CheckConstraint("max_total_calls >= 0", name="ck_budget_policy_total_calls"),
        CheckConstraint("max_output_tokens_per_batch >= 1", name="ck_budget_policy_batch_tokens"),
        CheckConstraint("max_total_output_tokens >= 0", name="ck_budget_policy_total_tokens"),
        CheckConstraint("output_tokens_per_call >= 1", name="ck_budget_policy_reserve_tokens"),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_test_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_records_per_batch: Mapped[int] = mapped_column(Integer, nullable=False)
    max_calls_per_batch: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_output_tokens_per_batch: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens_per_call: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    cost_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    usage: Mapped["BudgetUsage"] = relationship(
        back_populates="policy", uselist=False, cascade="all, delete-orphan"
    )


class BudgetUsage(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "budget_usage"
    __table_args__ = (
        CheckConstraint("reserved_calls >= 0", name="ck_budget_usage_reserved_calls"),
        CheckConstraint("consumed_calls >= 0", name="ck_budget_usage_consumed_calls"),
        CheckConstraint("reserved_output_tokens >= 0", name="ck_budget_usage_reserved_tokens"),
        CheckConstraint("consumed_output_tokens >= 0", name="ck_budget_usage_consumed_tokens"),
        Index("ix_budget_usage_policy_id", "policy_id", unique=True),
    )

    policy_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("budget_policy.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reserved_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consumed_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consumed_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    policy: Mapped[BudgetPolicy] = relationship(back_populates="usage")
