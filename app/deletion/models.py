from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class DeletionOperation(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "deletion_operation"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_deletion_owner_form_key"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    archive_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cleanup_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    manifest_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class DeletionTombstone(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "deletion_tombstone"
    __table_args__ = (
        UniqueConstraint(
            "operation_id", "target_type", "target_id",
            name="uq_deletion_tombstone_operation_target",
        ),
    )

    operation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deletion_operation.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    record_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    deleted_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
