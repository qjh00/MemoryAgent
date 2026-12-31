from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class FactExtractionRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """一次成功且通过结构/证据校验的模型结果；不保存模型原始自由文本。"""

    __tablename__ = "fact_extraction_run"
    __table_args__ = (
        UniqueConstraint("item_id", "attempt_no", name="uq_fact_run_item_attempt"),
        Index("ix_fact_run_job", "job_id"),
    )

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_job.id", ondelete="RESTRICT"), nullable=False
    )
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_item.id", ondelete="RESTRICT"), nullable=False
    )
    source_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    unresolved_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    prompt_id: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class FactCandidate(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "fact_candidate"
    __table_args__ = (
        UniqueConstraint("run_id", "candidate_key", name="uq_fact_candidate_run_key"),
        Index("ix_fact_candidate_record_status", "source_record_id", "status"),
    )

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("fact_extraction_run.id", ondelete="RESTRICT"), nullable=False
    )
    job_id: Mapped[str] = mapped_column(String(36), nullable=False)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(36), nullable=False)
    candidate_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_REVIEW")
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False, default="LOCATABLE")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    event_key: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
