from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.identity.dependencies import get_db
from app.library.query import STATUS_LABELS, LibraryFilters, list_records
from app.web.reviews import _error
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/library")


def _parse_date(value: str | None, label: str):
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except ValueError as exc:
        raise ValueError(f"{label}格式无效") from exc


@router.get("")
def library_page(
    request: Request, q: str = "", status: str | None = "CONFIRMED",
    date_from: str = "", date_to: str = "", event_from: str = "", event_to: str = "",
    person_id: str = "", knowledge_type: str = "",
    page: int = 1, current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    status = status or None
    if status is not None and status not in STATUS_LABELS:
        return _error(request, 400, "状态无效", "请选择页面提供的内容状态。")
    if page < 1:
        return _error(request, 400, "页码无效", "页码必须从 1 开始。")
    if len(q) > 100:
        return _error(request, 400, "关键词过长", "普通关键词最多 100 个字符。")
    try:
        filters = LibraryFilters(
            date_from=_parse_date(date_from, "记录日开始"),
            date_to=_parse_date(date_to, "记录日结束"),
            event_from=_parse_date(event_from, "事件日期开始"),
            event_to=_parse_date(event_to, "事件日期结束"),
            status=status, query=q or None, page=page,
            person_id=person_id or None, knowledge_type=knowledge_type or None,
        )
        if filters.date_from and filters.date_to and filters.date_from > filters.date_to:
            raise ValueError("记录日开始不能晚于结束")
        if filters.event_from and filters.event_to and filters.event_from > filters.event_to:
            raise ValueError("事件日期开始不能晚于结束")
    except ValueError as exc:
        return _error(request, 400, "筛选条件无效", str(exc))
    from app.people.models import Person
    from app.knowledge.models import KNOWLEDGE_TYPES
    from app.knowledge.service import KnowledgeError

    people = list(session.scalars(select(Person).where(
        Person.owner_id == auth.owner_id, Person.identity_status == "CONFIRMED"
    ).order_by(Person.display_name)).all())
    if person_id and all(person.id != person_id for person in people):
        return _error(request, 400, "人物筛选无效", "请选择已确认且属于当前账号的人物。")
    if knowledge_type and knowledge_type not in KNOWLEDGE_TYPES:
        return _error(request, 400, "知识类型无效", "请选择页面提供的知识类型。")
    try:
        rows, total = list_records(session, auth.owner_id, filters)
    except KnowledgeError as exc:
        return _error(request, 400, "筛选条件无效", exc.code)
    confirmed_rows = [row for row in rows if row.review_status == "CONFIRMED"]
    return _render(request, "library/index.html", {
        "rows": rows, "confirmed_rows": confirmed_rows, "total": total,
        "labels": STATUS_LABELS, "filters": filters, "q": q,
        "date_from": date_from, "date_to": date_to,
        "event_from": event_from, "event_to": event_to, "status": status or "",
        "people": people, "knowledge_types": KNOWLEDGE_TYPES,
        "person_id": person_id, "knowledge_type": knowledge_type,
        "page": page, "has_next": page * 50 < total,
        "page_title": "档案库", "active": "settings",
    })
