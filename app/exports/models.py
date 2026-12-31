from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class ExportJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "export_job"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_export_owner_form_key"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    record_count: Mapped[int] = mapped_column(nullable=False, default=0)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    downloaded_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    manifest_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
