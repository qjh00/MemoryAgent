from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.display.query import (
    normalize_query,
    search_daily_notes,
    search_knowledge_display,
    search_recalls,
)
from app.identity.dependencies import get_db
from app.knowledge.models import KNOWLEDGE_TYPE_LABELS, KNOWLEDGE_TYPES, KnowledgeTag
from app.knowledge.service import KnowledgeError, KnowledgeService
from app.web.date_controls import (
    DateControlError,
    build_page_href,
    empty_date_field,
    parse_date_range,
)
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/display")


def _error(request: Request, status: int, title: str, message: str):
    return _render(request, "error.html", {
        "status_code": status, "title": title, "message": message,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _bad_filters(request: Request):
    return _error(
        request, 422, "筛选条件无效",
        "日期格式需为 YYYY-MM-DD 且开始日期不能晚于结束日期，页码需为正整数。",
    )


def _query_too_long(request: Request):
    return _error(
        request, 400, "搜索条件无效", "搜索关键词最多 200 个字符，请缩短后重试。"
    )


def _page_number(page: str) -> int:
    if not isinstance(page, str) or not (page.isascii() and page.isdecimal()):
        raise ValueError("page")
    value = int(page)
    if value < 1:
        raise ValueError("page")
    return value


def _date_error_fields(
    exc: DateControlError, start_prefix: str, end_prefix: str
):
    failed_field = exc.field
    start_field = exc.start_field
    end_field = exc.end_field

    if start_field is None and failed_field is not None:
        if failed_field.prefix == start_prefix:
            start_field = failed_field
    if end_field is None and failed_field is not None:
        if failed_field.prefix == end_prefix:
            end_field = failed_field

    return (
        start_field or empty_date_field(start_prefix, "开始日期"),
        end_field or empty_date_field(end_prefix, "结束日期"),
    )


def _render_date_filter_error(
    request: Request,
    template_name: str,
    *,
    auth,
    page_title: str,
    active: str,
    q: str,
    exc: DateControlError,
    start_prefix: str,
    end_prefix: str,
):
    start_field, end_field = _date_error_fields(exc, start_prefix, end_prefix)
    has_filters = bool(
        q.strip() or start_field.value is not None or end_field.value is not None
    )
    return _render(request, template_name, {
        "csrf_token": auth.csrf_token,
        "page_title": page_title,
        "active": active,
        "page_data": None,
        "q": q,
        "start_field": start_field,
        "end_field": end_field,
        "filter_error": str(exc),
        "result_title": "筛选内容" if has_filters else "全部内容",
        "prev_href": "",
        "next_href": "",
    }, status_code=422)


@router.get("/daily", response_class=HTMLResponse)
def display_daily(
    request: Request, q: str = "", page: str = "1",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if len((q or "").strip()) > 200:
        return _query_too_long(request)
    try:
        query = normalize_query(q)
        parsed_page = _page_number(page)
        start_field, end_field = parse_date_range(
            request.query_params,
            start_prefix="date_from",
            end_prefix="date_to",
            start_label="记录日开始",
            end_label="记录日结束",
        )
    except DateControlError as exc:
        return _render_date_filter_error(
            request,
            "display/daily.html",
            auth=auth,
            page_title="展示 · 每日小记",
            active="display_daily",
            q=q,
            exc=exc,
            start_prefix="date_from",
            end_prefix="date_to",
        )
    except ValueError:
        return _bad_filters(request)

    parsed_from = start_field.value
    parsed_to = end_field.value
    page_data = search_daily_notes(
        session, auth.owner_id, q=query,
        date_from=parsed_from, date_to=parsed_to, page=parsed_page,
    )
    has_filters = bool(
        query or parsed_from is not None or parsed_to is not None
    )
    prev_href = (
        build_page_href("/display/daily", request.query_params, page_data.page - 1)
        if page_data.has_previous else ""
    )
    next_href = (
        build_page_href("/display/daily", request.query_params, page_data.page + 1)
        if page_data.has_next else ""
    )
    return _render(request, "display/daily.html", {
        "csrf_token": auth.csrf_token, "page_title": "展示 · 每日小记",
        "active": "display_daily", "page_data": page_data,
        "q": q,
        "start_field": start_field,
        "end_field": end_field,
        "filter_error": "",
        "result_title": "筛选内容" if has_filters else "全部内容",
        "prev_href": prev_href,
        "next_href": next_href,
    })


@router.get("/recall", response_class=HTMLResponse)
def display_recall(
    request: Request, q: str = "", page: str = "1",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if len((q or "").strip()) > 200:
        return _query_too_long(request)
    try:
        query = normalize_query(q)
        parsed_page = _page_number(page)
        start_field, end_field = parse_date_range(
            request.query_params,
            start_prefix="event_from",
            end_prefix="event_to",
            start_label="事件日期开始",
            end_label="事件日期结束",
        )
    except DateControlError as exc:
        return _render_date_filter_error(
            request,
            "display/recall.html",
            auth=auth,
            page_title="展示 · 回忆拾取",
            active="display_recall",
            q=q,
            exc=exc,
            start_prefix="event_from",
            end_prefix="event_to",
        )
    except ValueError:
        return _bad_filters(request)

    parsed_from = start_field.value
    parsed_to = end_field.value
    page_data = search_recalls(
        session, auth.owner_id, q=query,
        event_from=parsed_from, event_to=parsed_to, page=parsed_page,
    )
    has_filters = bool(
        query or parsed_from is not None or parsed_to is not None
    )
    prev_href = (
        build_page_href("/display/recall", request.query_params, page_data.page - 1)
        if page_data.has_previous else ""
    )
    next_href = (
        build_page_href("/display/recall", request.query_params, page_data.page + 1)
        if page_data.has_next else ""
    )
    return _render(request, "display/recall.html", {
        "csrf_token": auth.csrf_token, "page_title": "展示 · 回忆拾取",
        "active": "display_recall", "page_data": page_data,
        "q": q,
        "start_field": start_field,
        "end_field": end_field,
        "filter_error": "",
        "result_title": "筛选内容" if has_filters else "全部内容",
        "prev_href": prev_href,
        "next_href": next_href,
    })


@router.get("/knowledge", response_class=HTMLResponse)
def display_knowledge(
    request: Request, q: str = "", type: str = "", tag: str = "",
    page: str = "1",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if len((q or "").strip()) > 200:
        return _query_too_long(request)
    try:
        query = normalize_query(q)
        parsed_page = _page_number(page)
        if type and type not in KNOWLEDGE_TYPES:
            raise ValueError("type")
        page_data = search_knowledge_display(
            session, auth.owner_id, q=query,
            knowledge_type=type or None, tag=tag or None, page=parsed_page,
        )
    except KnowledgeError as exc:
        status = 400 if "TOO_LONG" in exc.code or "INVALID" in exc.code else 400
        return _error(request, status, "筛选条件无效", "知识搜索条件无效，请检查关键词、类型或标签。")
    except ValueError:
        return _bad_filters(request)
    item_ids = [item.id for item, _record in page_data.items]
    tags = list(session.scalars(select(KnowledgeTag).where(
        KnowledgeTag.knowledge_item_id.in_(item_ids)
    )).all()) if item_ids else []
    item_tags: dict[str, list] = {}
    for knowledge_tag in tags:
        item_tags.setdefault(knowledge_tag.knowledge_item_id, []).append(knowledge_tag)
    confirmed_tags = KnowledgeService(session).list_confirmed_tags(auth.owner_id)
    has_filters = bool(query or type or tag)
    prev_href = (
        build_page_href("/display/knowledge", request.query_params, page_data.page - 1)
        if page_data.has_previous else ""
    )
    next_href = (
        build_page_href("/display/knowledge", request.query_params, page_data.page + 1)
        if page_data.has_next else ""
    )
    return _render(request, "display/knowledge.html", {
        "csrf_token": auth.csrf_token, "page_title": "展示 · 知识目录",
        "active": "display_knowledge", "page_data": page_data,
        "q": q, "type": type, "tag": tag,
        "types": KNOWLEDGE_TYPES, "labels": KNOWLEDGE_TYPE_LABELS,
        "item_tags": item_tags, "confirmed_tags": confirmed_tags,
        "result_title": "筛选内容" if has_filters else "全部内容",
        "prev_href": prev_href,
        "next_href": next_href,
    })
