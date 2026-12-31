from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.identity.dependencies import get_db
from app.styles.models import StyleCandidate
from app.styles.service import StyleError, StyleCandidateService
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code

router = APIRouter(prefix="/styles")

LABELS = {
    "BAIMIAO": "白描",
    "XINI": "细腻",
    "YOUMO": "幽默",
    "SHIYI": "诗意",
    "JIANJIE": "简洁",
    "SHENCHEN": "深沉",
    "HANXU": "含蓄",
    "WENROU": "温柔",
}


def _back_target(back: str) -> str:
    if back == "recall":
        return "/organize/recall/styles"
    if back == "daily":
        return "/organize/daily/styles"
    return "/styles"


def _inline_target(session: Session, back: str, inline: str, candidate_id: str, adopted: bool = False) -> str:
    if inline == "1" and back in {"daily", "recall"}:
        candidate = session.get(StyleCandidate, candidate_id)
        suffix = f"#record-{candidate.source_record_id}" if candidate is not None else ""
        query = "?style_adopted=1" if adopted else ""
        return f"/organize/{back}{query}{suffix}"
    return _back_target(back)


def _render_candidates(
    request: Request, auth, session: Session, *, status_code: int = 200,
    error: str | None = None, retry: dict | None = None,
    memory_category: str | None = None, back: str = "",
):
    query = select(StyleCandidate).where(StyleCandidate.owner_id == auth.owner_id)
    if memory_category is not None:
        source_ids = select(SourceRecord.id).where(
            SourceRecord.owner_id == auth.owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
            SourceRecord.record_kind == "MEMORY",
            SourceRecord.memory_category == memory_category,
        )
        query = query.where(StyleCandidate.source_record_id.in_(source_ids))
    candidates = list(session.scalars(
        query.order_by(StyleCandidate.created_at.desc(), StyleCandidate.id.desc())
    ).all())
    latest = StyleCandidateService.latest_by_style(candidates)
    current = [
        candidate for candidate in candidates
        if latest[(candidate.source_record_id, candidate.style)].id == candidate.id
        and candidate.status in {"PENDING", "EDITED"}
    ]
    history = [candidate for candidate in candidates if candidate not in current]
    if memory_category == "RECALL":
        back = "recall"
        active = "organize_recall"
        page_title = "回忆拾取风格页"
    elif memory_category == "DAILY_NOTE":
        back = "daily"
        active = "organize_daily"
        page_title = "每日小记风格页"
    else:
        active = "organize_daily"
        page_title = "风格页"
    return _render(request, "styles/list.html", {
        "csrf_token": auth.csrf_token,
        "candidates": current,
        "history_candidates": history,
        "history_count": len(history),
        "labels": LABELS,
        "error": error,
        "retry": retry,
        "back": back,
        "memory_category": memory_category,
        "active": active,
        "page_title": page_title,
    }, status_code=status_code)


def _not_found(request: Request):
    return _render(request, "error.html", {
        "status_code": 404, "title": "未找到风格候选",
        "message": "候选不存在、已随删除清除，或不属于当前用户。",
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=404)


@router.get("", response_class=HTMLResponse)
def list_candidates(
    request: Request, current=Depends(load_current_session),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return RedirectResponse("/organize/daily/styles", status_code=303)


@router.post("/{candidate_id}/edit")
def edit_candidate(
    request: Request, candidate_id: str, text: str = Form(...),
    back: str = Form(default=""), inline: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(request, "error.html", {
            "status_code": 403, "title": "表单已失效", "message": "请刷新后重试。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=403)
    try:
        StyleCandidateService(session).edit(auth.owner_id, candidate_id, text)
        session.commit()
    except StyleError as exc:
        session.rollback()
        if exc.code == "STYLE_CANDIDATE_NOT_FOUND":
            return _not_found(request)
        return _render(request, "error.html", {
            "status_code": 409, "title": "尚未保存",
            "message": f"风格候选未保存：{safe_error_code(exc.code)}。已处理的候选不能重复编辑。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=409)
    target = _inline_target(session, back, inline, candidate_id)
    return RedirectResponse(target, status_code=303)


@router.post("/{candidate_id}/discard")
def discard_candidate(
    request: Request, candidate_id: str, back: str = Form(default=""),
    inline: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(request, "error.html", {
            "status_code": 403, "title": "表单已失效", "message": "请刷新后重试。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=403)
    try:
        StyleCandidateService(session).discard(auth.owner_id, candidate_id)
        session.commit()
    except StyleError as exc:
        session.rollback()
        if exc.code == "STYLE_CANDIDATE_NOT_FOUND":
            return _not_found(request)
        raise
    target = _inline_target(session, back, inline, candidate_id)
    return RedirectResponse(target, status_code=303)


@router.post("/{candidate_id}/adopt")
def adopt_candidate(
    request: Request, candidate_id: str, form_key: str = Form(...),
    text: str | None = Form(default=None),
    acknowledge_replace: str | None = Form(default=None),
    back: str = Form(default=""), inline: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(request, "error.html", {
            "status_code": 403, "title": "表单已失效", "message": "请刷新后重试。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=403)
    try:
        draft_id = StyleCandidateService(session).adopt_to_review(
            auth.owner_id, candidate_id, idempotency_key=form_key,
            acknowledge_replace=acknowledge_replace == "yes", text=text,
        )
        session.commit()
    except StyleError as exc:
        session.rollback()
        if exc.code == "STYLE_CANDIDATE_NOT_FOUND":
            return _not_found(request)
        if exc.code == "STYLE_REPLACE_ACK_REQUIRED":
            return _render_candidates(
                request, auth, session, status_code=409,
                error="STYLE_REPLACE_ACK_REQUIRED：还没有替换审核草稿。请核对下方文本，并勾选确认替换后重试；本次没有生成正式档案。",
                retry={
                    "candidate_id": candidate_id,
                    "form_key": form_key,
                    "text": text or "",
                    "acknowledge_replace": acknowledge_replace == "yes",
                },
                memory_category=(
                    "RECALL" if back == "recall"
                    else "DAILY_NOTE" if back == "daily" else None
                ),
            )
        return _render(request, "error.html", {
            "status_code": 409, "title": "尚未送入审核",
            "message": f"风格候选未采用：{safe_error_code(exc.code)}。丢弃的候选不能采用；同键不能用于不同操作。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=409)
    from app.review.models import ReviewDraft

    draft = session.get(ReviewDraft, draft_id)
    if inline == "1" and back in {"daily", "recall"}:
        return RedirectResponse(
            f"/organize/{back}?style_adopted=1#record-{draft.source_record_id}",
            status_code=303,
        )
    return RedirectResponse(f"/reviews/{draft.source_record_id}", status_code=303)
