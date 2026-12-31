from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.identity.dependencies import get_db
from app.review.service import ReviewError, ReviewService
from app.web.reviews import _error
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/archives")


@router.get("/{record_id}", response_class=HTMLResponse)
def archive_detail(
    request: Request, record_id: str,
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        record = ReviewService(session)._record(auth.owner_id, record_id)
        archive = ReviewService(session).get_archive(auth.owner_id, record_id)
    except ReviewError:
        return _error(request, 404, "未找到当前档案", "档案不存在、未确认或不属于当前用户。")
    return _render(request, "archives/detail.html", {
        "record": record, "archive": archive,
    })
