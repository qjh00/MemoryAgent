from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class Person(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "person"
    __table_args__ = (
        CheckConstraint("identity_status IN ('CANDIDATE','CONFIRMED','IGNORED','LATER')", name="ck_person_status"),
        CheckConstraint(
            "relationship_category IN ('FAMILY','PARTNER','FRIEND','CLASSMATE','TEACHER','COLLEAGUE','BUSINESS','NEIGHBOR','OTHER','UNKNOWN')",
            name="ck_person_relationship_category",
        ),
        Index("ix_person_owner_status", "owner_id", "identity_status"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    identity_status: Mapped[str] = mapped_column(String(16), nullable=False, default="CANDIDATE")
    # 高级合并功能在详情页底部维护；未合并人物该字段为空。
    canonical_person_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nickname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    gender: Mapped[str | None] = mapped_column(String(16), nullable=True)
    relationship_category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNKNOWN", server_default="UNKNOWN"
    )
    relationship: Mapped[str | None] = mapped_column(String(100), nullable=True)
    birthday: Mapped[str | None] = mapped_column(String(20), nullable=True)
    zodiac: Mapped[str | None] = mapped_column(String(20), nullable=True)
    personality: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class PersonMention(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "person_mention"
    __table_args__ = (
        UniqueConstraint("person_id", "source_record_id", "start_offset", "end_offset", name="uq_person_mention_offset"),
        CheckConstraint("status IN ('CANDIDATE','CONFIRMED','IGNORED','LATER','STALE')", name="ck_person_mention_status"),
        Index("ix_person_mention_record", "source_record_id", "status"),
        Index("ix_person_mention_person", "person_id", "status"),
    )

    person_id: Mapped[str] = mapped_column(String(36), ForeignKey("person.id"), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_record.id"), nullable=False)
    fact_candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    content_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    mention_text: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="CANDIDATE")
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class PersonMergeHistory(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """R2-B: 手动合并历史，用于幂等和撤销。"""
    __tablename__ = "person_merge_history"
    __table_args__ = (
        Index("ix_person_merge_history_owner", "owner_id", "created_at"),
        UniqueConstraint("owner_id", "target_person_id", "source_hash", name="uq_person_merge_idempotent"),
    )

    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    target_person_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_person_ids: Mapped[str] = mapped_column(String(2000), nullable=False)  # JSON array
    mention_snapshot: Mapped[str] = mapped_column(Text, nullable=False)  # JSON array
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256 of sorted source_ids
