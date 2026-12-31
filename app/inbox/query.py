from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord

KINDS = ("ALL", "UNCLASSIFIED", "MEMORY", "KNOWLEDGE")
PRIVACY_FILTERS = ("ALL", "EXCLUDE_STRICT", "ONLY_STRICT")


@dataclass(frozen=True)
class InboxPage:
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


def _base_conditions(owner_id: str):
    return [SourceRecord.owner_id == owner_id, SourceRecord.deleted_at.is_(None)]


def list_inbox_records(
    session: Session,
    owner_id: str,
    *,
    kind: str = "UNCLASSIFIED",
    privacy: str = "ALL",
    record_date: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> InboxPage:
    if kind not in KINDS:
        raise ValueError("invalid kind filter")
    if privacy not in PRIVACY_FILTERS:
        raise ValueError("invalid privacy filter")
    if record_date:
        try:
            parsed = date.fromisoformat(record_date)
        except ValueError as exc:
            raise ValueError("invalid record_date filter") from exc
        if parsed.isoformat() != record_date:
            raise ValueError("invalid record_date filter")
    if not isinstance(page, int) or page < 1:
        raise ValueError("invalid page")
    if not isinstance(page_size, int) or not 1 <= page_size <= 100:
        raise ValueError("invalid page_size")

    conditions = _base_conditions(owner_id)
    if kind != "ALL":
        conditions.append(SourceRecord.record_kind == kind)
    if privacy == "EXCLUDE_STRICT":
        conditions.append(SourceRecord.privacy_level == "NORMAL")
    elif privacy == "ONLY_STRICT":
        conditions.append(SourceRecord.privacy_level == "STRICT")
    if record_date:
        conditions.append(SourceRecord.record_date == record_date)

    total = session.scalar(
        select(func.count()).select_from(SourceRecord).where(*conditions)
    ) or 0
    offset = (page - 1) * page_size
    if offset >= total:
        # 避免把超大 Python 整数绑定到 SQLite OFFSET 时溢出；
        # 深页码本来就没有结果，无需执行第二条查询。
        return InboxPage(items=[], total=total, page=page, page_size=page_size)
    items = list(
        session.scalars(
            select(SourceRecord)
            .where(*conditions)
            .order_by(SourceRecord.received_at.desc(), SourceRecord.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()
    )
    return InboxPage(items=items, total=total, page=page, page_size=page_size)


def list_model_candidate_records(session: Session, owner_id: str) -> list[SourceRecord]:
    """未来模型打包的强制基础过滤；本轮不执行授权检查或模型调用。"""
    return list(
        session.scalars(
            select(SourceRecord).where(
                *_base_conditions(owner_id),
                SourceRecord.record_kind.in_(("MEMORY", "KNOWLEDGE")),
                SourceRecord.privacy_level == "NORMAL",
            )
        ).all()
    )
