from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.identity.dependencies import get_db
from app.library.query import (
    STATUS_LABELS,
    LibraryFilters,
    list_records,
    status_counts,
)
from app.web.reviews import _error
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/days")


@router.get("/{day}")
def day_detail(
    request: Request, day: str, status: str | None = None,
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        record_date = date.fromisoformat(day)
        if record_date.isoformat() != day:
            raise ValueError
    except ValueError:
        return _error(request, 404, "日期无效", "请使用 YYYY-MM-DD 格式。")
    if status is not None and status not in STATUS_LABELS:
        return _error(request, 400, "状态无效", "请选择页面提供的内容状态。")
    filters = LibraryFilters(record_date=record_date, status=status)
    rows, total = list_records(session, auth.owner_id, filters)
    counts = status_counts(session, auth.owner_id, record_date=record_date)
    return _render(request, "days/detail.html", {
        "day": record_date, "rows": rows, "total": total, "counts": counts,
        "labels": STATUS_LABELS, "selected_status": status,
        "previous_day": record_date - timedelta(days=1),
        "next_day": record_date + timedelta(days=1),
        "page_title": f"{record_date.isoformat()} 逐日整理",
        "active": "calendar",
    })
