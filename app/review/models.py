from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class ReviewDraft(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "review_draft"
    __table_args__ = (
        UniqueConstraint("source_record_id", name="uq_review_draft_record"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    uncertainty_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    form_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class CurrentArchive(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "current_archive"
    __table_args__ = (
        UniqueConstraint("source_record_id", name="uq_current_archive_record"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_record_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_record.id", ondelete="RESTRICT"), nullable=False
    )
    current_text: Mapped[str] = mapped_column(Text, nullable=False)
    event_time_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    uncertainty_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    draft_version: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    confirmed_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    confirm_key: Mapped[str] = mapped_column(String(200), nullable=False)

    source_links: Mapped[list["ArchiveSourceLink"]] = relationship(
        back_populates="archive", cascade="all, delete-orphan"
    )


class ArchiveSourceLink(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "archive_source_link"

    archive_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("current_archive.id", ondelete="RESTRICT"), nullable=False,
        index=True,
    )
    source_record_id: Mapped[str] = mapped_column(String(36), nullable=False)
    candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False)
    start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    is_user_added: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    archive: Mapped[CurrentArchive] = relationship(back_populates="source_links")
