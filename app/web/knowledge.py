from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.capture.service import CaptureService, CaptureValidationError
from app.identity.dependencies import get_db
from app.knowledge.models import (
    KNOWLEDGE_TYPE_LABELS,
    KNOWLEDGE_TYPES,
    KnowledgeItem,
    KnowledgeTag,
)
from app.knowledge.service import KnowledgeError, KnowledgeService, KnowledgeSourceInput
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/knowledge")
organize_router = APIRouter(prefix="/organize/knowledge")

TYPE_LABELS = dict(KNOWLEDGE_TYPE_LABELS)


def _source_from_form(**values):
    return KnowledgeSourceInput(**values)


def _collect_tags(tags: list[str] | str | None, tags_manual: str = "") -> list[str]:
    raw: list[str] = []
    if isinstance(tags, str):
        raw.append(tags)
    elif tags:
        raw.extend(tags)
    if tags_manual:
        raw.append(tags_manual)
    result: list[str] = []
    for chunk in raw:
        for part in chunk.replace("，", ",").split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in result:
                result.append(cleaned)
    return result


def _error(
    request: Request, code: str, status: int = 409, *,
    title: str = "知识条目未保存", message: str | None = None,
    recovery_url: str = "/organize/knowledge", recovery_label: str = "返回知识目录整理",
):
    return _render(request, "error.html", {
        "status_code": status, "title": title,
        "message": message or "知识正文不会被改写。请检查类型、来源长度、标签和重复条目后重试。",
        "error_code": code,
        "recovery_url": recovery_url, "recovery_label": recovery_label,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


@router.get("", response_class=HTMLResponse)
def list_knowledge_legacy(request: Request, current=Depends(load_current_session)):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    suffix = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"/organize/knowledge{suffix}", status_code=303)


@organize_router.get("", response_class=HTMLResponse)
def list_knowledge(
    request: Request, type: str | None = None, source: str | None = None,
    tag: str | None = None, q: str | None = None,
    date_from: str = "", date_to: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    from app.web.library import _parse_date

    try:
        parsed_dates = {
            "date_from": _parse_date(date_from, "记录日开始"),
            "date_to": _parse_date(date_to, "记录日结束"),
        }
        if parsed_dates["date_from"] and parsed_dates["date_to"] and parsed_dates["date_from"] > parsed_dates["date_to"]:
            raise ValueError("记录日开始不能晚于结束")
        rows = KnowledgeService(session).search(
            auth.owner_id, knowledge_type=type, source=source, tag=tag, keyword=q,
            **parsed_dates,
        )
    except KnowledgeError as exc:
        message = (
            "知识搜索关键词最多 200 个字符，请缩短后重试。"
            if exc.code == "KNOWLEDGE_QUERY_TOO_LONG" else None
        )
        return _error(request, exc.code, 400, message=message)
    except ValueError as exc:
        date_messages = {
            "记录日开始不能晚于结束": "开始日期不能晚于结束日期",
        }
        message = date_messages.get(str(exc), "请检查日期格式，使用 YYYY-MM-DD（年-月-日）")
        return _error(
            request, "FILTER_DATE_INVALID", 400,
            title="筛选日期有误",
            message=f"{message}。本次没有执行筛选，请返回修改日期。",
        )
    from sqlalchemy import select

    item_ids = [item.id for item, _record in rows]
    tags = list(session.scalars(select(KnowledgeTag).where(
        KnowledgeTag.knowledge_item_id.in_(item_ids)
    )).all()) if item_ids else []
    item_tags = {}
    for knowledge_tag in tags:
        item_tags.setdefault(knowledge_tag.knowledge_item_id, []).append(knowledge_tag)

    filters = {
        "type": type or "",
        "source": source or "",
        "tag": tag or "",
        "q": q or "",
        "date_from": date_from,
        "date_to": date_to,
    }
    knowledge_service = KnowledgeService(session)
    pending_records = knowledge_service.list_backfill_records(auth.owner_id)
    preset_tags = knowledge_service.list_preset_tags(auth.owner_id)
    confirmed_tags = knowledge_service.list_confirmed_tags(auth.owner_id)
    from app.web.organize import _model_status

    return _render(request, "knowledge/list.html", {
        "page_title": "知识目录整理",
        "model_status": _model_status(request),
        "active": "organize_knowledge",
        "section": "knowledge",
        "pending_records": pending_records,
        "preset_tags": preset_tags,
        "preset_tag_names": [preset.name for preset in preset_tags],
        "confirmed_tags": confirmed_tags,
        "csrf_token": auth.csrf_token, "rows": rows, "types": KNOWLEDGE_TYPES,
        "labels": TYPE_LABELS, "item_tags": item_tags,
        "date_from": date_from, "date_to": date_to,
        "filters": filters,
    })


@organize_router.post("/{record_id}/classify")
def backfill_record(
    request: Request, record_id: str, knowledge_type: str = Form(...),
    origin_class: str | None = Form(default=None), tags: list[str] = Form(default=[]),
    tags_manual: str = Form(default=""),
    title: str = Form(default=""), author: str = Form(default=""),
    reference: str = Form(default=""), source_version: str = Form(default=""),
    location: str = Form(default=""), note: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        KnowledgeService(session).backfill_from_knowledge_record(
            auth.owner_id, record_id, knowledge_type=knowledge_type,
            origin_class=origin_class, source=_source_from_form(
                title=title, author=author, reference=reference,
                version=source_version, location=location, note=note,
            ), tags=_collect_tags(tags, tags_manual),
        )
        session.commit()
    except KnowledgeError as exc:
        session.rollback()
        status = 404 if exc.code in {"KNOWLEDGE_RECORD_NOT_FOUND", "KNOWLEDGE_NOT_FOUND"} else 400
        return _error(request, exc.code, status)
    return RedirectResponse("/organize/knowledge?backfilled=1", status_code=303)


@router.post("")
def create_knowledge(
    request: Request, text: str = Form(...), knowledge_type: str = Form(...),
    origin_class: str | None = Form(default=None), tags: list[str] = Form(default=[]),
    tags_manual: str = Form(default=""),
    title: str = Form(default=""), author: str = Form(default=""),
    reference: str = Form(default=""), source_version: str = Form(default=""),
    location: str = Form(default=""), note: str = Form(default=""),
    form_key: str = Form(...), csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        # 知识记录复用 CaptureService 的原文校验和幂等保存；不调用任何模型。
        from app.web.records import _valid_form_key

        if not _valid_form_key(request, form_key):
            return _error(request, "FORM_KEY_EXPIRED", 422)
        record = CaptureService(session).create_text_record(
            owner_id=auth.owner_id, text=text, form_key=form_key,
            privacy_level="NORMAL", record_kind="KNOWLEDGE",
        )
        service = KnowledgeService(session)
        service.create_from_record(
            auth.owner_id, record.id, knowledge_type=knowledge_type,
            origin_class=origin_class,
            source=_source_from_form(
                title=title, author=author, reference=reference,
                version=source_version, location=location, note=note,
            ),
            tags=_collect_tags(tags, tags_manual),
        )
        session.commit()
    except (CaptureValidationError, KnowledgeError) as exc:
        session.rollback()
        return _error(request, getattr(exc, "code", "KNOWLEDGE_TEXT_INVALID"), 400)
    return RedirectResponse("/organize/knowledge", status_code=303)


@router.post("/{item_id}/classification")
def update_classification(
    request: Request, item_id: str, knowledge_type: str = Form(...),
    origin_class: str | None = Form(default=None), csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        KnowledgeService(session).update_classification(
            auth.owner_id, item_id,
            knowledge_type=knowledge_type, origin_class=origin_class,
        )
        session.commit()
    except KnowledgeError as exc:
        session.rollback()
        status = 404 if exc.code == "KNOWLEDGE_NOT_FOUND" else 400
        return _error(request, exc.code, status)
    return RedirectResponse(
        f"/organize/knowledge?item_id={item_id}#knowledge-{item_id}", status_code=303
    )


@router.post("/{item_id}/source")
def update_source(
    request: Request, item_id: str, title: str = Form(default=""),
    author: str = Form(default=""), reference: str = Form(default=""),
    source_version: str = Form(default=""), location: str = Form(default=""),
    note: str = Form(default=""), confirm_unknown: str | None = Form(default=None),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        KnowledgeService(session).update_source(
            auth.owner_id, item_id, _source_from_form(
                title=title, author=author, reference=reference,
                version=source_version, location=location, note=note,
            ), confirm_unknown=confirm_unknown == "yes",
        )
        session.commit()
    except KnowledgeError as exc:
        session.rollback()
        return _error(request, exc.code, 404 if exc.code == "KNOWLEDGE_NOT_FOUND" else 400)
    return RedirectResponse(
        f"/organize/knowledge?item_id={item_id}#knowledge-{item_id}", status_code=303
    )


@router.post("/{item_id}/tags")
def add_tags(
    request: Request, item_id: str, tags: list[str] = Form(default=[]),
    tags_manual: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        KnowledgeService(session).add_confirmed_tags(
            auth.owner_id, item_id, _collect_tags(tags, tags_manual)
        )
        session.commit()
    except KnowledgeError as exc:
        session.rollback()
        status = 404 if exc.code == "KNOWLEDGE_NOT_FOUND" else 400
        return _error(request, exc.code, status)
    return RedirectResponse("/organize/knowledge", status_code=303)


@router.post("/tags/{tag_id}/delete")
def delete_tag(
    request: Request, tag_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID", 403)
    try:
        KnowledgeService(session).remove_tag(auth.owner_id, tag_id)
        session.commit()
    except KnowledgeError as exc:
        session.rollback()
        return _error(request, exc.code, 404)
    return RedirectResponse("/knowledge", status_code=303)
