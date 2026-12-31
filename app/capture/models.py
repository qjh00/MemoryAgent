from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    Base,
    CreatedAtMixin,
    UpdatedAtMixin,
    UUIDPrimaryKeyMixin,
)
from app.db.types import UtcDateTime

RECORD_KINDS = ("UNCLASSIFIED", "MEMORY", "KNOWLEDGE")
MEMORY_CATEGORIES = ("DAILY_NOTE", "RECALL")
PRIVACY_LEVELS = ("NORMAL", "STRICT")
EVENT_TIME_PRECISIONS = ("UNKNOWN", "YEAR", "MONTH", "DATE", "AGE_RANGE", "FUZZY")
EVENT_TIME_STATUSES = ("NONE", "USER_CONFIRMED", "CANDIDATE", "CONFLICT")
SOURCE_TYPES = ("WEB", "FEISHU")


class SourceRecord(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "source_record"
    __table_args__ = (
        CheckConstraint("owner_id <> ''", name="ck_source_record_owner_nonempty"),
        CheckConstraint("source_type IN ('WEB', 'FEISHU')", name="ck_source_record_source_type"),
        CheckConstraint(
            "record_kind IN ('UNCLASSIFIED', 'MEMORY', 'KNOWLEDGE')",
            name="ck_source_record_kind",
        ),
        CheckConstraint(
            "(record_kind = 'MEMORY' AND memory_category IS NOT NULL AND "
            "memory_category IN ('DAILY_NOTE', 'RECALL')) OR "
            "(record_kind <> 'MEMORY' AND memory_category IS NULL)",
            name="ck_source_record_memory_category",
        ),
        CheckConstraint(
            "privacy_level IN ('NORMAL', 'STRICT')",
            name="ck_source_record_privacy",
        ),
        CheckConstraint("length(current_text) > 0", name="ck_source_record_text_nonempty"),
        CheckConstraint(
            "length(content_hash) = 64 AND content_hash NOT GLOB '*[^0-9a-f]*'",
            name="ck_source_record_content_hash",
        ),
        CheckConstraint("content_version >= 1", name="ck_source_record_content_version"),
        CheckConstraint("version >= 1", name="ck_source_record_version"),
        CheckConstraint(
            "record_timezone = 'Asia/Shanghai'",
            name="ck_source_record_timezone",
        ),
        CheckConstraint(
            "event_time_precision IN "
            "('UNKNOWN', 'YEAR', 'MONTH', 'DATE', 'AGE_RANGE', 'FUZZY')",
            name="ck_source_record_event_precision",
        ),
        CheckConstraint(
            "event_time_status IN ('NONE', 'USER_CONFIRMED', 'CANDIDATE', 'CONFLICT')",
            name="ck_source_record_event_status",
        ),
        CheckConstraint(
            "(event_time_precision = 'UNKNOWN' AND event_time_value IS NULL) OR "
            "(event_time_precision = 'YEAR' AND event_time_value GLOB '[0-9][0-9][0-9][0-9]') OR "
            "(event_time_precision = 'MONTH' AND event_time_value GLOB "
            "'[0-9][0-9][0-9][0-9]-[0-9][0-9]') OR "
            "(event_time_precision = 'DATE' AND event_time_value GLOB "
            "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]') OR "
            "(event_time_precision IN ('AGE_RANGE', 'FUZZY') AND event_time_value IS NULL)",
            name="ck_source_record_event_value_shape",
        ),
        CheckConstraint(
            "(event_time_precision = 'UNKNOWN' AND event_time_status = 'NONE') OR "
            "(event_time_precision <> 'UNKNOWN' AND event_time_status <> 'NONE')",
            name="ck_source_record_event_status_match",
        ),
        Index(
            "ix_source_record_owner_date_received",
            "owner_id",
            "deleted_at",
            "record_date",
            "received_at",
        ),
        Index(
            "ix_source_record_owner_kind_date",
            "owner_id",
            "record_kind",
            "deleted_at",
            "record_date",
        ),
        Index(
            "ix_source_record_owner_privacy",
            "owner_id",
            "privacy_level",
            "deleted_at",
        ),
        Index(
            "ix_source_record_owner_memory_category",
            "owner_id",
            "record_kind",
            "memory_category",
            "deleted_at",
            "record_date",
        ),
        Index(
            "uq_source_feishu_message",
            "owner_id",
            "source_type",
            "source_connection_id",
            "platform_message_id",
            unique=True,
            sqlite_where=text(
                "source_type = 'FEISHU' AND platform_message_id IS NOT NULL"
            ),
        ),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(16), nullable=False, default="WEB")
    source_connection_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    platform_message_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    platform_event_id: Mapped[str | None] = mapped_column(String(256), nullable=True)

    record_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UNCLASSIFIED"
    )
    memory_category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    privacy_level: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    current_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    received_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    record_date: Mapped[str] = mapped_column(String(10), nullable=False)
    record_timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Asia/Shanghai"
    )

    event_time_precision: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UNKNOWN"
    )
    event_time_value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    event_time_text: Mapped[str | None] = mapped_column(String(200), nullable=True)
    event_time_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="NONE"
    )

    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    delete_scope_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
