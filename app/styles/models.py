from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class StyleRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "style_run"
    __table_args__ = (
        CheckConstraint(
            "style IN ('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI', 'JIANJIE', 'SHENCHEN', 'HANXU', 'WENROU')",
            name="ck_style_run_code",
        ),
        CheckConstraint(
            "source_type IN ('ORIGINAL', 'ARCHIVE')", name="ck_style_run_source"
        ),
        CheckConstraint(
            "status IN ('CANDIDATE_PENDING', 'FAILED')", name="ck_style_run_status"
        ),
    )

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("analysis_job.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("analysis_item.id"), nullable=False, index=True)
    source_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_record.id"), nullable=False, index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    style: Mapped[str] = mapped_column(String(16), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    archive_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    uncertainty_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_id: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class StyleCandidate(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "style_candidate"
    __table_args__ = (
        CheckConstraint(
            "style IN ('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI', 'JIANJIE', 'SHENCHEN', 'HANXU', 'WENROU')",
            name="ck_style_candidate_code",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'EDITED', 'ADOPTED', 'DISCARDED')",
            name="ck_style_candidate_status",
        ),
        UniqueConstraint("run_id", name="uq_style_candidate_run"),
    )

    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("style_run.id"), nullable=False)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("analysis_job.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("analysis_item.id"), nullable=False, index=True)
    source_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_record.id"), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    style: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    edited_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    uncertainty_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    adopted_draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
