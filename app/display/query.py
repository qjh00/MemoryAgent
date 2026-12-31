from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.review.models import CurrentArchive


@dataclass(frozen=True)
class DisplayPage:
    items: list
    total: int
    page: int
    page_size: int

    @property
    def has_previous(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total


def normalize_query(q: str | None, *, max_chars: int = 200) -> str:
    value = (q or "").strip()
    if len(value) > max_chars:
        raise ValueError("query too long")
    return value


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _slice_page(items: list, page: int, page_size: int) -> DisplayPage:
    total = len(items)
    offset = (page - 1) * page_size
    return DisplayPage(items[offset:offset + page_size], total, page, page_size)


def search_daily_notes(
    session: Session,
    owner_id: str,
    *,
    q: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = 1,
    page_size: int = 50,
) -> DisplayPage:
    conditions = [
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
        SourceRecord.record_kind == "MEMORY",
        SourceRecord.memory_category == "DAILY_NOTE",
        SourceRecord.privacy_level == "NORMAL",
    ]
    if date_from is not None:
        conditions.append(SourceRecord.record_date >= date_from.isoformat())
    if date_to is not None:
        conditions.append(SourceRecord.record_date <= date_to.isoformat())
    query = select(SourceRecord, CurrentArchive).outerjoin(
        CurrentArchive,
        CurrentArchive.source_record_id == SourceRecord.id,
    ).where(*conditions)
    if q:
        needle = _like_escape(q)
        query = query.where(or_(
            SourceRecord.current_text.like(f"%{needle}%", escape="\\"),
            CurrentArchive.current_text.like(f"%{needle}%", escape="\\"),
        ))
    rows = list(session.execute(
        query.order_by(
            SourceRecord.record_date.desc(),
            SourceRecord.received_at.desc(),
            SourceRecord.id.desc(),
        )
    ).all())
    total = len(rows)
    offset = (page - 1) * page_size
    items = [
        {"record": record, "archive": archive}
        for record, archive in rows[offset:offset + page_size]
    ]
    return DisplayPage(items, total, page, page_size)


def recall_event_label(record: SourceRecord) -> str:
    precision = record.event_time_precision
    if precision == "DATE":
        return f"事件日 {record.event_time_value}"
    if precision == "MONTH":
        return f"事件月份 {record.event_time_value}"
    if precision == "YEAR":
        return f"事件年份 {record.event_time_value}"
    if precision == "AGE_RANGE":
        return "事件时间：年龄段（模糊）"
    if precision == "FUZZY":
        return "事件时间：模糊"
    return "事件时间未知"


def _event_period(record: SourceRecord) -> tuple[date, date] | None:
    precision = record.event_time_precision
    value = record.event_time_value or ""
    try:
        if precision == "DATE":
            parsed = date.fromisoformat(value)
            return parsed, parsed
        if precision == "MONTH" and len(value) == 7:
            year, month = int(value[:4]), int(value[5:7])
            last = calendar.monthrange(year, month)[1]
            return date(year, month, 1), date(year, month, last)
        if precision == "YEAR" and len(value) == 4:
            year = int(value)
            return date(year, 1, 1), date(year, 12, 31)
    except ValueError:
        return None
    return None


def search_recalls(
    session: Session,
    owner_id: str,
    *,
    q: str = "",
    event_from: date | None = None,
    event_to: date | None = None,
    page: int = 1,
    page_size: int = 50,
) -> DisplayPage:
    conditions = [
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
        SourceRecord.record_kind == "MEMORY",
        SourceRecord.memory_category == "RECALL",
        SourceRecord.privacy_level == "NORMAL",
    ]
    query = select(SourceRecord, CurrentArchive).outerjoin(
        CurrentArchive,
        CurrentArchive.source_record_id == SourceRecord.id,
    ).where(*conditions)
    if q:
        needle = _like_escape(q)
        query = query.where(or_(
            SourceRecord.current_text.like(f"%{needle}%", escape="\\"),
            CurrentArchive.current_text.like(f"%{needle}%", escape="\\"),
        ))
    rows = list(session.execute(query).all())
    dated: list[tuple[date, SourceRecord, CurrentArchive | None]] = []
    undated: list[tuple[SourceRecord, CurrentArchive | None]] = []
    has_range = event_from is not None or event_to is not None
    for record, archive in rows:
        period = _event_period(record)
        if period is None:
            if not has_range:
                undated.append((record, archive))
            continue
        start, end = period
        if event_from is not None and end < event_from:
            continue
        if event_to is not None and start > event_to:
            continue
        dated.append((start, record, archive))
    dated.sort(key=lambda item: (item[0], item[1].received_at), reverse=True)
    undated.sort(key=lambda item: (item[0].record_date, item[0].received_at), reverse=True)
    ordered = [
        {
            "record": record,
            "archive": archive,
            "event_label": recall_event_label(record),
            "has_event_date": True,
        }
        for _start, record, archive in dated
    ] + [
        {
            "record": record,
            "archive": archive,
            "event_label": recall_event_label(record),
            "has_event_date": False,
        }
        for record, archive in undated
    ]
    return _slice_page(ordered, page, page_size)


def search_knowledge_display(
    session: Session,
    owner_id: str,
    *,
    q: str = "",
    knowledge_type: str | None = None,
    tag: str | None = None,
    page: int = 1,
    page_size: int = 50,
):
    from app.knowledge.service import KnowledgeService

    rows = KnowledgeService(session).search(
        owner_id,
        knowledge_type=knowledge_type or None,
        tag=tag or None,
        keyword=q or None,
    )
    total = len(rows)
    offset = (page - 1) * page_size
    items = rows[offset:offset + page_size]
    return DisplayPage(items, total, page, page_size)
