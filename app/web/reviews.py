from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.identity.dependencies import get_db
from app.review.service import ReviewError, ReviewService
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code
from app.workflows.models import FactCandidate, FactExtractionRun

router = APIRouter(prefix="/reviews")


def _error(request, status, title, message):
    return _render(request, "error.html", {
        "status_code": status, "title": title, "message": message,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _context(request, auth, session, record_id, *, error=None, status_code=200):
    record = session.scalar(select(SourceRecord).where(
        SourceRecord.id == record_id, SourceRecord.owner_id == auth.owner_id
    ))
    if record is None or record.deleted_at is not None or record.privacy_level != "NORMAL":
        return None
    if record.record_kind == "KNOWLEDGE":
        active = "organize_knowledge"
    elif record.record_kind == "MEMORY":
        active = "organize_recall" if record.memory_category == "RECALL" else "organize_daily"
    else:
        active = "organize_classify"
    service = ReviewService(session)
    try:
        draft = service.get_draft(auth.owner_id, record_id)
    except ReviewError as exc:
        if exc.code != "REVIEW_DRAFT_NOT_FOUND":
            raise
        try:
            draft = service.initialize_from_latest_run(auth.owner_id, record_id)
            session.commit()
        except ReviewError as init_exc:
            if init_exc.code != "REVIEW_NO_CANDIDATES":
                raise
            session.rollback()
            draft = None
    candidates = []
    unresolved = []
    if draft is not None:
        candidates = session.scalars(
            select(FactCandidate).where(FactCandidate.run_id == draft.run_id)
        ).all() if draft.run_id else []
        run = session.get(FactExtractionRun, draft.run_id) if draft.run_id else None
    else:
        # 只读展示当前原文版本的最近一次整理疑问；没有候选时不创建空草稿。
        run = session.scalar(select(FactExtractionRun).where(
            FactExtractionRun.source_record_id == record_id,
            FactExtractionRun.content_hash == record.content_hash,
        ).order_by(FactExtractionRun.created_at.desc()).limit(1))
    if run is not None:
        unresolved = list(run.unresolved_json or [])
    archive = None
    try:
        archive = service.get_archive(auth.owner_id, record_id)
    except ReviewError:
        pass
    return _render(request, "reviews/detail.html", {
        "csrf_token": auth.csrf_token, "record": record, "draft": draft,
        "candidates": candidates, "unresolved_only": unresolved,
        "archive": archive, "error": error,
        "page_title": "核对事实候选", "active": active,
        "status_code": status_code,
    }, status_code=status_code)


@router.get("/{record_id}", response_class=HTMLResponse)
def review_detail(
    request: Request, record_id: str,
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    page = _context(request, auth, session, record_id)
    if page is None:
        return _error(request, 404, "未找到记录", "记录不存在、已删除或不属于当前用户。")
    return page


@router.post("/{record_id}/save")
def save_review(
    request: Request, record_id: str, text: str = Form(...),
    version: int = Form(...), action: str = Form(default="SAVE"),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    try:
        ReviewService(session).save(
            auth.owner_id, record_id, text=text, version=version, action=action
        )
        session.commit()
    except ReviewError as exc:
        session.rollback()
        if exc.code == "REVIEW_NOT_FOUND":
            return _error(request, 404, "未找到记录", "记录不存在或不属于当前用户。")
        code = safe_error_code(exc.code)
        return _error(request, 409, "修改未保存", f"审核状态冲突：{code}。请重新打开页面核对最新内容。")
    return RedirectResponse(f"/reviews/{record_id}", status_code=303)


@router.post("/{record_id}/confirm")
def confirm_review(
    request: Request, record_id: str, text: str = Form(...),
    version: int = Form(...), confirm_key: str = Form(...),
    acknowledge_overwrite: str | None = Form(default=None),
    preserve_unknown: str | None = Form(default=None),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    try:
        ReviewService(session).confirm(
            auth.owner_id, record_id, text=text, version=version,
            confirm_key=confirm_key,
            acknowledge_overwrite=acknowledge_overwrite == "yes",
            preserve_unknown=preserve_unknown == "yes",
        )
        session.commit()
    except ReviewError as exc:
        session.rollback()
        if exc.code == "REVIEW_NOT_FOUND":
            return _error(request, 404, "未找到记录", "记录不存在或不属于当前用户。")
        messages = {
            "REVIEW_SOURCE_CHANGED": "原文或隐私范围已变化，本次不能确认；请重新生成或人工核对。",
            "REVIEW_DRAFT_CONFLICT": "草稿已在其他页面更新，本次没有覆盖新修改。",
            "REVIEW_OVERWRITE_ACK_REQUIRED": "已有当前确认版，必须勾选覆盖提示后才能替换。",
            "REVIEW_UNKNOWN_ACK_REQUIRED": "草稿含未知或模糊时间，必须明确保留这些标记后才能确认。",
        }
        if exc.code == "REVIEW_DRAFT_NOT_FOUND":
            return _error(
                request, 409, "还不能确认",
                "这条记录尚未生成可核对的事实候选，不能直接创建正式档案。请先运行整理，或返回收件箱保留原话。",
            )
        code = safe_error_code(exc.code)
        return _error(request, 409, "尚未确认", messages.get(exc.code, f"确认未完成：{code}"))
    return RedirectResponse(f"/archives/{record_id}", status_code=303)
