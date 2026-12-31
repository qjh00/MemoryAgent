from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class Biography(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """R2-D: 人物阶段传记长文草稿与审核记录。

    存储 CurrentArchive 合成后的 AI 长文结果，与原档案表解耦，
    避免 CurrentArchive 的 source_record_id NOT NULL + FK 限制。
    """

    __tablename__ = "biography"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'CONFIRMED', 'REJECTED')",
            name="ck_biography_status",
        ),
        UniqueConstraint("owner_id", "stage_name", name="uq_biography_owner_stage"),
        Index("ix_biography_owner_status", "owner_id", "status"),
    )

    # —— 业务字段 ——
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    stage_name: Mapped[str] = mapped_column(String(100), nullable=False)
    archive_ids: Mapped[str] = mapped_column(
        String(2000), nullable=False
    )  # JSON array of CurrentArchive.id
    markdown: Mapped[str] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    review_notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    # —— Prompt 审计（强制追踪版本与指纹）——
    source_prompt_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_prompt_version: Mapped[str] = mapped_column(String(16), nullable=False)
    source_prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    # —— 模型审计 ——
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
