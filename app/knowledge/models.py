from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime

KNOWLEDGE_TYPES = ("BOOK_EXCERPT", "LIFE_INSIGHT", "COPYWRITING")
KNOWLEDGE_TYPE_LABELS = {
    "BOOK_EXCERPT": "书籍摘抄",
    "LIFE_INSIGHT": "人生感悟",
    "COPYWRITING": "文案记录",
}
KNOWLEDGE_TYPE_ORIGIN = {
    "BOOK_EXCERPT": "EXTERNAL_CONTENT",
    "LIFE_INSIGHT": "PERSONAL_SUMMARY",
    "COPYWRITING": "EXTERNAL_CONTENT",
}
ORIGIN_CLASSES = ("PERSONAL_SUMMARY", "EXTERNAL_CONTENT")
SOURCE_STATUSES = ("UNKNOWN", "USER_PROVIDED", "CANDIDATE", "USER_CONFIRMED")
REVIEW_STATUSES = ("DRAFT", "PENDING", "CONFIRMED", "LATER", "REJECTED")


class KnowledgeItem(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "knowledge_item"
    __table_args__ = (
        UniqueConstraint("source_record_id", name="uq_knowledge_item_record"),
        CheckConstraint("knowledge_type IN ('BOOK_EXCERPT','LIFE_INSIGHT','COPYWRITING')", name="ck_knowledge_type"),
        CheckConstraint("origin_class IN ('PERSONAL_SUMMARY','EXTERNAL_CONTENT')", name="ck_knowledge_origin"),
        CheckConstraint("source_status IN ('UNKNOWN','USER_PROVIDED','CANDIDATE','USER_CONFIRMED')", name="ck_knowledge_source_status"),
        CheckConstraint("review_status IN ('DRAFT','PENDING','CONFIRMED','LATER','REJECTED')", name="ck_knowledge_review"),
        Index("ix_knowledge_owner_type", "owner_id", "knowledge_type", "review_status"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_record.id"), nullable=False)
    knowledge_type: Mapped[str] = mapped_column(String(32), nullable=False)
    origin_class: Mapped[str] = mapped_column(String(24), nullable=False)
    source_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source_author: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    page_or_location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_status: Mapped[str] = mapped_column(String(20), nullable=False, default="UNKNOWN")
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="CONFIRMED")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class KnowledgeTag(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "knowledge_tag"
    __table_args__ = (
        UniqueConstraint("knowledge_item_id", "name", name="uq_knowledge_tag_name"),
        CheckConstraint("status IN ('CANDIDATE','CONFIRMED','REJECTED')", name="ck_knowledge_tag_status"),
        CheckConstraint("origin IN ('USER','AI')", name="ck_knowledge_tag_origin"),
        Index("ix_knowledge_tag_confirmed", "name", "status"),
    )

    knowledge_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_item.id"), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="CONFIRMED")
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="USER")
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class KnowledgeTagPreset(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "knowledge_tag_preset"
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_knowledge_tag_preset_owner_name"),
        Index("ix_knowledge_tag_preset_owner", "owner_id"),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
