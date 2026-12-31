from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date as calendar_date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.capture.models import PRIVACY_LEVELS, RECORD_KINDS, SourceRecord

SEARCH_KINDS = ("ALL", *RECORD_KINDS)
SEARCH_PRIVACY = ("ALL", "EXCLUDE_STRICT", "ONLY_STRICT", *PRIVACY_LEVELS)
MAX_QUERY_CHARS = 200
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SearchValidationError(ValueError):
    pass


@dataclass(frozen=True)
class SearchResult:
    record: SourceRecord
    content_type: str
    excerpt: str


@dataclass(frozen=True)
class SearchPage:
    items: list[SearchResult]
    total: int
    page: int
    page_size: int
    searched: bool
    has_any_records: bool

    @property
    def has_previous(self) -> bool:
        return self.page > 1 and self.total > 0

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total


def _date(value: str | None, field: str) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
        raise SearchValidationError(f"invalid {field}")
    try:
        parsed = calendar_date.fromisoformat(value)
    except ValueError as exc:
        raise SearchValidationError(f"invalid {field}") from exc
    if parsed.isoformat() != value:
        raise SearchValidationError(f"invalid {field}")
    return value


def _positive_int(value: int, field: str, *, maximum: int | None = None) -> int:
    if type(value) is not int or value < 1 or (maximum is not None and value > maximum):
        raise SearchValidationError(f"invalid {field}")
    return value


def _excerpt(text: str, limit: int = 120) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"


def search_source_records(
    session: Session,
    owner_id: str,
    *,
    q: str = "",
    kind: str = "ALL",
    privacy: str = "ALL",
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> SearchPage:
    if not isinstance(q, str):
        raise SearchValidationError("invalid q")
    query_text = q.strip()
    if len(query_text) > MAX_QUERY_CHARS:
        raise SearchValidationError("q is too long")
    if kind not in SEARCH_KINDS:
        raise SearchValidationError("invalid kind")
    if privacy not in {"ALL", "EXCLUDE_STRICT", "ONLY_STRICT"}:
        raise SearchValidationError("invalid privacy")
    start = _date(date_from, "date_from")
    end = _date(date_to, "date_to")
    if start and end and start > end:
        raise SearchValidationError("date_from must not be after date_to")
    page = _positive_int(page, "page")
    page_size = _positive_int(page_size, "page_size", maximum=100)

    has_filters = kind != "ALL" or privacy != "ALL" or bool(start or end)
    searched = bool(query_text or has_filters)
    base_conditions = [
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
    ]
    has_any_records = False
    if not searched:
        total_any = session.scalar(
            select(func.count()).select_from(SourceRecord).where(*base_conditions)
        )
        has_any_records = bool(total_any)
        return SearchPage([], 0, page, page_size, False, has_any_records)

    conditions = list(base_conditions)
    if query_text:
        # LIKE 的 %、_ 和转义符只表示用户输入的字面字符；禁止原始 SQL 拼接。
        escaped = query_text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(SourceRecord.current_text.like(f"%{escaped}%", escape="\\"))
    if kind != "ALL":
        conditions.append(SourceRecord.record_kind == kind)
    if privacy == "EXCLUDE_STRICT":
        conditions.append(SourceRecord.privacy_level == "NORMAL")
    elif privacy == "ONLY_STRICT":
        conditions.append(SourceRecord.privacy_level == "STRICT")
    if start:
        conditions.append(SourceRecord.record_date >= start)
    if end:
        conditions.append(SourceRecord.record_date <= end)

    total = session.scalar(
        select(func.count()).select_from(SourceRecord).where(*conditions)
    ) or 0
    statement = (
        select(SourceRecord)
        .where(*conditions)
        .order_by(SourceRecord.received_at.desc(), SourceRecord.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    records = session.scalars(statement).all()
    return SearchPage(
        items=[
            SearchResult(
                record=record,
                content_type="SOURCE",
                excerpt=_excerpt(record.current_text),
            )
            for record in records
        ],
        total=total,
        page=page,
        page_size=page_size,
        searched=True,
        has_any_records=has_any_records,
    )
