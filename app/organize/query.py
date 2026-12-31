from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord

ORGANIZE_SECTIONS = {
    "unclassified": "消息分类",
    "daily": "每日小记整理",
    "recall": "回忆拾取整理",
    "knowledge": "知识目录整理",
}


@dataclass(frozen=True)
class RecordPage:
    items: list[SourceRecord]
    total: int
    page: int
    page_size: int

    @property
    def has_previous(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total


def _paginate(session, conditions, *, order_by, page: int, page_size: int) -> RecordPage:
    total = session.scalar(
        select(func.count()).select_from(SourceRecord).where(*conditions)
    ) or 0
    offset = (page - 1) * page_size
    if offset >= total:
        return RecordPage([], total, page, page_size)
    items = list(session.scalars(
        select(SourceRecord).where(*conditions).order_by(*order_by)
        .offset(offset).limit(page_size)
    ).all())
    return RecordPage(items, total, page, page_size)


def list_memory_records(
    session: Session,
    owner_id: str,
    memory_category: str,
    *,
    record_date: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> RecordPage:
    if memory_category not in {"DAILY_NOTE", "RECALL"}:
        raise ValueError("invalid memory_category")
    if page < 1:
        raise ValueError("invalid page")
    conditions = [
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
        SourceRecord.record_kind == "MEMORY",
        SourceRecord.memory_category == memory_category,
        SourceRecord.privacy_level == "NORMAL",
    ]
    if record_date:
        parsed = date.fromisoformat(record_date)
        if parsed.isoformat() != record_date:
            raise ValueError("invalid record_date")
        conditions.append(SourceRecord.record_date == record_date)
    order = [SourceRecord.record_date.desc(), SourceRecord.received_at.desc(), SourceRecord.id.desc()]
    return _paginate(session, conditions, order_by=order, page=page, page_size=page_size)


def list_classify_records(
    session: Session,
    owner_id: str,
    *,
    kind: str = "UNCLASSIFIED",
    privacy: str = "ALL",
    record_date: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> RecordPage:
    allowed_kinds = {"UNCLASSIFIED", "ALL", "DAILY_NOTE", "RECALL", "KNOWLEDGE"}
    if kind not in allowed_kinds:
        raise ValueError("invalid kind")
    if privacy not in {"ALL", "EXCLUDE_STRICT", "ONLY_STRICT"}:
        raise ValueError("invalid privacy")
    if page < 1:
        raise ValueError("invalid page")
    conditions = [
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
        # 严格私密只允许在隐私管理页查看，不进入任何整理列表。
        SourceRecord.privacy_level == "NORMAL",
    ]
    if kind == "UNCLASSIFIED":
        conditions.append(SourceRecord.record_kind == "UNCLASSIFIED")
    elif kind == "DAILY_NOTE":
        conditions.append(SourceRecord.record_kind == "MEMORY")
        conditions.append(SourceRecord.memory_category == "DAILY_NOTE")
    elif kind == "RECALL":
        conditions.append(SourceRecord.record_kind == "MEMORY")
        conditions.append(SourceRecord.memory_category == "RECALL")
    elif kind == "KNOWLEDGE":
        conditions.append(SourceRecord.record_kind == "KNOWLEDGE")
    if privacy == "EXCLUDE_STRICT":
        conditions.append(SourceRecord.privacy_level == "NORMAL")
    elif privacy == "ONLY_STRICT":
        conditions.append(SourceRecord.privacy_level == "STRICT")
    if record_date:
        parsed = date.fromisoformat(record_date)
        if parsed.isoformat() != record_date:
            raise ValueError("invalid record_date")
        conditions.append(SourceRecord.record_date == record_date)
    order = [SourceRecord.received_at.desc(), SourceRecord.id.desc()]
    return _paginate(session, conditions, order_by=order, page=page, page_size=page_size)
