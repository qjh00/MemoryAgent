from __future__ import annotations

import hashlib
import hmac
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_RECORD_MAX_CHARS
from app.capture.service import (
    CaptureService,
    CaptureValidationError,
    TextValidationError,
    FormKeyReusedError,
    validate_record_text,
    RecordNotFoundError,
    VersionConflictError,
)
from app.config import Settings
from app.records.update import RecordUpdateService
from app.web.routes import (
    CurrentSession,
    CSRF_COOKIE,
    _render,
    load_current_session,
)

router = APIRouter()
FORM_KEY_MAX_AGE = 1800


def _capture_service(request: Request, session: Session) -> CaptureService:
    settings: Settings = request.app.state.settings
    runtime = request.app.state.runtime
    return CaptureService(
        session,
        clock=runtime.clock,
        max_text_chars=settings.record_max_chars,
    )


def _valid_csrf(request: Request, auth: CurrentSession, form_token: str) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE, "")
    return bool(form_token and cookie_token) and hmac.compare_digest(
        cookie_token, form_token
    ) and hmac.compare_digest(auth.csrf_token, form_token)


def _sign_form_key(secret: str, key: str, issued_at: int) -> str:
    return hmac.new(
        secret.encode("utf-8"), f"{issued_at}.{key}".encode(), hashlib.sha256
    ).hexdigest()


def _now_epoch(request: Request) -> int:
    return int(request.app.state.runtime.clock().timestamp())


def _issue_form_key(request: Request) -> str:
    settings: Settings = request.app.state.settings
    key = secrets.token_urlsafe(24)
    issued = _now_epoch(request)
    signature = _sign_form_key(
        settings.session_secret or "dev-form-secret", key, issued
    )
    return f"{issued}.{key}.{signature}"


def _valid_form_key(request: Request, submitted: str) -> bool:
    settings: Settings = request.app.state.settings
    try:
        issued_text, key, signature = submitted.split(".", 2)
        issued = int(issued_text)
    except (ValueError, AttributeError):
        return False
    now = _now_epoch(request)
    if not (now - FORM_KEY_MAX_AGE <= issued <= now + 60):
        return False
    expected = _sign_form_key(settings.session_secret or "dev-form-secret", key, issued)
    return hmac.compare_digest(signature, expected)


CAPTURE_KINDS = {
    "daily": {
        "page_title": "记录 · 每日小记", "heading": "每日小记",
        "active": "record_daily", "action_url": "/records",
        "redirect_url": "/", "self_url": "/",
        "organize_url": "/organize/daily", "organize_label": "去每日小记整理",
        "hint": "记录今天发生的事，只写正文即可；分类整理留到整理板块。",
    },
    "recall": {
        "page_title": "记录 · 回忆拾取", "heading": "回忆拾取",
        "active": "record_recall", "action_url": "/records",
        "redirect_url": "/record/recall", "self_url": "/record/recall",
        "organize_url": "/organize/recall", "organize_label": "去回忆拾取整理",
        "hint": "记录回想起的过去发生的事；日期和人物可在整理阶段补充。",
    },
    "knowledge": {
        "page_title": "记录 · 知识目录", "heading": "知识目录",
        "active": "record_knowledge", "action_url": "/records",
        "redirect_url": "/record/knowledge", "self_url": "/record/knowledge",
        "organize_url": "/organize/knowledge", "organize_label": "去知识目录整理",
        "hint": "记下摘抄、感悟或文案，只写原文；类型、标签和来源在整理阶段处理。",
    },
}


def _capture_context(auth: CurrentSession, capture_kind: str = "daily", **overrides) -> dict:
    meta = CAPTURE_KINDS.get(capture_kind, CAPTURE_KINDS["daily"])
    return {
        "page_title": meta["page_title"],
        "heading": meta["heading"],
        "active": meta["active"],
        "capture_kind": capture_kind if capture_kind in CAPTURE_KINDS else "daily",
        "action_url": meta["action_url"],
        "self_url": meta["self_url"],
        "organize_url": meta["organize_url"],
        "organize_label": meta["organize_label"],
        "hint": meta["hint"],
        "csrf_token": auth.csrf_token,
        "form_key": "",
        "draft_text": "",
        "draft_strict": False,
        "form_error": None,
        "max_chars": Q07_RECORD_MAX_CHARS,
        "created": False,
        "strict_saved": False,
        **overrides,
    }


def _capture_page(
    request: Request, auth: CurrentSession, capture_kind: str, created: bool,
    strict_saved: bool = False,
):
    settings: Settings = request.app.state.settings
    return _render(
        request,
        "today.html",
        _capture_context(
            auth,
            capture_kind,
            form_key=_issue_form_key(request),
            max_chars=settings.record_max_chars,
            created=created,
            strict_saved=strict_saved,
        ),
    )


@router.get("/", response_class=HTMLResponse)
def today(
    request: Request,
    created: str | None = None,
    strict_saved: str | None = None,
    current=Depends(load_current_session),
) -> HTMLResponse:
    auth, _service, session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    return _capture_page(
        request, auth, "daily", created == "1", strict_saved == "1"
    )


@router.get("/record/recall", response_class=HTMLResponse)
def record_recall(
    request: Request, created: str | None = None,
    strict_saved: str | None = None,
    current=Depends(load_current_session),
) -> HTMLResponse:
    auth, _service, _session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    return _capture_page(
        request, auth, "recall", created == "1", strict_saved == "1"
    )


@router.get("/record/knowledge", response_class=HTMLResponse)
def record_knowledge(
    request: Request, created: str | None = None,
    strict_saved: str | None = None,
    current=Depends(load_current_session),
) -> HTMLResponse:
    auth, _service, _session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    return _capture_page(
        request, auth, "knowledge", created == "1", strict_saved == "1"
    )


@router.post("/records")
def create_record(
    request: Request,
    text: str = Form(default=""),
    form_key: str = Form(default=""),
    strict: str | None = Form(default=None),
    capture_kind: str = Form(default="daily"),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    settings: Settings = request.app.state.settings
    if not _valid_csrf(request, auth, csrf_token):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请返回记录页重新打开表单。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    if capture_kind not in CAPTURE_KINDS:
        return _render(
            request,
            "error.html",
            {
                "status_code": 400,
                "title": "记录类型无效",
                "message": "记录入口无效，请从每日小记、回忆拾取或知识目录页面重新提交。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=400,
        )
    meta = CAPTURE_KINDS[capture_kind]
    if not _valid_form_key(request, form_key):
        return _render(
            request,
            "today.html",
            _capture_context(
                auth,
                capture_kind,
                form_key=_issue_form_key(request),
                max_chars=settings.record_max_chars,
                draft_text=text,
                draft_strict=strict == "1",
                form_error="表单已过期，请重新提交；本次内容尚未保存。",
            ),
            status_code=422,
        )

    service = _capture_service(request, session)
    record_kind = "KNOWLEDGE" if capture_kind == "knowledge" else "MEMORY"
    memory_category = {
        "daily": "DAILY_NOTE", "recall": "RECALL", "knowledge": None,
    }[capture_kind]
    try:
        service.create_text_record(
            owner_id=auth.owner_id,
            text=text,
            form_key=form_key,
            privacy_level="STRICT" if strict == "1" else "NORMAL",
            record_kind=record_kind,
            memory_category=memory_category,
        )
        session.commit()
    except CaptureValidationError as exc:
        session.rollback()
        message = (
            "文字不能为空或只包含空白。"
            if isinstance(exc, TextValidationError) and "whitespace" in str(exc)
            else "内容不符合要求，请检查后重试。"
        )
        if "length" in str(exc):
            message = "文字超过本轮临时长度上限，请缩短后重试；原文未被截断。"
        return _render(
            request,
            "today.html",
            _capture_context(
                auth,
                capture_kind,
                form_key=_issue_form_key(request),
                max_chars=settings.record_max_chars,
                draft_text=text,
                draft_strict=strict == "1",
                form_error=message,
            ),
            status_code=400,
        )
    except FormKeyReusedError:
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 409,
                "title": "提交内容不一致",
                "message": "该表单键已用于另一份内容，为避免覆盖未保存内容，请返回记录页重新提交。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=409,
        )
    except SQLAlchemyError:
        session.rollback()
        raise

    if strict == "1":
        # 严格私密：留在原记录页、清空输入框，并弹出隐私提示；不自动跳转。
        return RedirectResponse(f"{meta['self_url']}?strict_saved=1", status_code=303)
    return RedirectResponse(f"{meta['redirect_url']}?created=1", status_code=303)


@router.get("/inbox", response_class=HTMLResponse)
def inbox(
    request: Request,
    kind: str = "UNCLASSIFIED",
    privacy: str = "ALL",
    date: str | None = None,
    page: str = "1",
    created: str | None = None,
    current=Depends(load_current_session),
):
    auth, _identity, _db = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    safe_kinds = {"UNCLASSIFIED", "ALL", "DAILY_NOTE", "RECALL", "KNOWLEDGE"}
    safe_privacy = {"ALL", "EXCLUDE_STRICT", "ONLY_STRICT"}
    params: dict[str, str] = {}
    if kind in safe_kinds:
        params["kind"] = kind
    if privacy in safe_privacy:
        params["privacy"] = privacy
    if date:
        from datetime import date as date_cls

        try:
            parsed = date_cls.fromisoformat(date)
            if parsed.isoformat() == date:
                params["record_date"] = date
        except ValueError:
            pass
    if page.isascii() and page.isdecimal() and int(page) >= 1:
        params["page"] = page
    if created == "1":
        params["classified"] = "1"
    location = "/organize/classify" + (f"?{urlencode(params)}" if params else "")
    return RedirectResponse(location, status_code=303)


@router.get("/records/{record_id}", response_class=HTMLResponse)
def record_detail(
    request: Request,
    record_id: str,
    saved: str | None = None,
    text_saved: str | None = None,
    text_unchanged: str | None = None,
    text_replayed: str | None = None,
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    service = _capture_service(request, session)
    try:
        record = service.get_owned_record(auth.owner_id, record_id)
    except RecordNotFoundError:
        from fastapi import HTTPException

        raise HTTPException(status_code=404)
    if record.privacy_level == "STRICT":
        session.rollback()
        return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
    has_knowledge_item = _has_knowledge_item(session, auth.owner_id, record.id)
    session.rollback()
    return _render(
        request,
        "records/detail.html",
        _detail_context(
            auth,
            record,
            has_knowledge_item=has_knowledge_item,
            saved=saved == "1",
            text_saved=text_saved == "1",
            text_unchanged=text_unchanged == "1",
            text_replayed=text_replayed == "1",
        ),
    )


def _has_knowledge_item(session: Session, owner_id: str, record_id: str) -> bool:
    from app.knowledge.models import KnowledgeItem

    return session.scalar(select(KnowledgeItem.id).where(
        KnowledgeItem.owner_id == owner_id,
        KnowledgeItem.source_record_id == record_id,
    ).limit(1)) is not None


def _record_active(record) -> str:
    if record.record_kind == "KNOWLEDGE":
        return "organize_knowledge"
    if record.record_kind == "MEMORY":
        return "organize_recall" if record.memory_category == "RECALL" else "organize_daily"
    return "organize_classify"


def _detail_context(auth: CurrentSession, record, **overrides) -> dict:
    return {
        "page_title": "记录详情",
        "active": _record_active(record),
        "csrf_token": auth.csrf_token,
        "record": record,
        "has_knowledge_item": False,
        "form": {},
        "form_error": None,
        "saved": False,
        **overrides,
    }


def _text_update_service(request: Request, session: Session) -> RecordUpdateService:
    settings: Settings = request.app.state.settings
    runtime = request.app.state.runtime
    return RecordUpdateService(
        session,
        clock=runtime.clock,
        max_text_chars=settings.record_max_chars,
    )


def _not_found() -> None:
    from fastapi import HTTPException

    raise HTTPException(status_code=404)


def _version_conflict(request: Request):
    return _render(
        request,
        "error.html",
        {
            "status_code": 409,
            "title": "记录已在其他页面变化",
            "message": "为避免覆盖正文或元数据，本次没有保存。请返回详情重新读取最新版本。",
            "request_id": getattr(request.state, "request_id", ""),
        },
        status_code=409,
    )


def _edit_context(request: Request, auth: CurrentSession, record, **overrides) -> dict:
    return {
        "page_title": "修改原话",
        "active": _record_active(record),
        "csrf_token": auth.csrf_token,
        "record": record,
        "max_chars": request.app.state.settings.record_max_chars,
        "form_key": "",
        "text": record.current_text,
        "expected_version": record.version,
        "expected_content_version": record.content_version,
        "form_error": None,
        **overrides,
    }


def _parse_expected_versions(expected_version: str, expected_content_version: str):
    if not (
        1 <= len(expected_version) <= 9
        and 1 <= len(expected_content_version) <= 9
        and expected_version.isascii()
        and expected_version.isdecimal()
        and expected_content_version.isascii()
        and expected_content_version.isdecimal()
    ):
        raise VersionConflictError("invalid expected versions")
    return int(expected_version), int(expected_content_version)


@router.get("/records/{record_id}/edit", response_class=HTMLResponse)
def edit_record_text(
    request: Request,
    record_id: str,
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    service = _capture_service(request, session)
    try:
        record = service.get_owned_record(auth.owner_id, record_id)
    except RecordNotFoundError:
        _not_found()
    if record.privacy_level == "STRICT":
        session.rollback()
        return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
    session.rollback()
    return _render(
        request,
        "records/edit.html",
        _edit_context(request, auth, record, form_key=_issue_form_key(request)),
    )


@router.post("/records/{record_id}/edit/preview", response_class=HTMLResponse)
def preview_record_text_edit(
    request: Request,
    record_id: str,
    text: str = Form(default=""),
    form_key: str = Form(default=""),
    expected_version: str = Form(default=""),
    expected_content_version: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请重新打开记录详情。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    service = _capture_service(request, session)
    update_service = _text_update_service(request, session)
    try:
        record = service.get_owned_record(auth.owner_id, record_id)
        if record.privacy_level == "STRICT":
            session.rollback()
            return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
        expected = _parse_expected_versions(expected_version, expected_content_version)
        if expected != (record.version, record.content_version):
            raise VersionConflictError("stale preview")
        validate_record_text(text, max_chars=update_service.max_text_chars)
    except RecordNotFoundError:
        session.rollback()
        _not_found()
    except VersionConflictError:
        session.rollback()
        return _version_conflict(request)
    except CaptureValidationError as exc:
        session.rollback()
        record = service.get_owned_record(auth.owner_id, record_id)
        message = (
            "文字不能为空或只包含空白，本次没有保存。"
            if "whitespace" in str(exc)
            else "文字超过本轮长度上限，请缩短后重试；原文未被截断或保存。"
        )
        return _render(
            request,
            "records/edit.html",
            _edit_context(
                request,
                auth,
                record,
                form_key=form_key if _valid_form_key(request, form_key) else _issue_form_key(request),
                text=text,
                expected_version=expected_version or record.version,
                expected_content_version=expected_content_version or record.content_version,
                form_error=message,
            ),
            status_code=422,
        )

    if not _valid_form_key(request, form_key):
        session.rollback()
        return _render(
            request,
            "records/edit.html",
            _edit_context(
                request,
                auth,
                record,
                form_key=_issue_form_key(request),
                text=text,
                expected_version=expected_version,
                expected_content_version=expected_content_version,
                form_error="表单已过期，请重新确认内容；本步没有保存。",
            ),
            status_code=422,
        )
    return _render(
        request,
        "records/edit_confirm.html",
        _edit_context(
            request,
            auth,
            record,
            form_key=form_key,
            text=text,
            expected_version=expected_version,
            expected_content_version=expected_content_version,
        ),
    )


@router.post("/records/{record_id}/edit/confirm")
def confirm_record_text_edit(
    request: Request,
    record_id: str,
    text: str = Form(default=""),
    form_key: str = Form(default=""),
    expected_version: str = Form(default=""),
    expected_content_version: str = Form(default=""),
    confirmed: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请重新打开记录详情。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    service = _capture_service(request, session)
    update_service = _text_update_service(request, session)
    try:
        record = service.get_owned_record(auth.owner_id, record_id)
        if record.privacy_level == "STRICT":
            session.rollback()
            return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
        if not _valid_form_key(request, form_key):
            return _render(
                request,
                "records/edit.html",
                _edit_context(
                    request,
                    auth,
                    record,
                    form_key=_issue_form_key(request),
                    text=text,
                    form_error="表单已过期，请重新检查并确认；本次没有保存。",
                ),
                status_code=422,
            )
        expected = _parse_expected_versions(expected_version, expected_content_version)
        if confirmed != "1":
            return _render(
                request,
                "records/edit_confirm.html",
                _edit_context(
                    request,
                    auth,
                    record,
                    form_key=form_key,
                    text=text,
                    expected_version=expected[0],
                    expected_content_version=expected[1],
                    form_error="请明确确认已了解风险，并勾选“我已了解风险并确认修改”后再保存；本次没有写入。",
                ),
                status_code=422,
            )
        update_result = update_service.update_text(
            owner_id=auth.owner_id,
            record_id=record_id,
            expected_version=expected[0],
            expected_content_version=expected[1],
            text=text,
            form_key=form_key,
        )
        session.commit()
    except RecordNotFoundError:
        session.rollback()
        _not_found()
    except (VersionConflictError, FormKeyReusedError):
        session.rollback()
        return _version_conflict(request)
    except CaptureValidationError as exc:
        session.rollback()
        record = service.get_owned_record(auth.owner_id, record_id)
        return _render(
            request,
            "records/edit.html",
            _edit_context(
                request,
                auth,
                record,
                form_key=form_key if _valid_form_key(request, form_key) else _issue_form_key(request),
                text=text,
                form_error="正文为空或超过长度上限，本次没有保存。请修正后重试。",
            ),
            status_code=422,
        )
    except SQLAlchemyError:
        # commit 异常时无法仅凭异常判断事务是否已落库，不能断言“没有保存”。
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 503,
                "title": "保存结果需要核对",
                "message": "数据库在确认保存时出现异常，无法确定是否已经写入。请返回详情核对正文和版本；不要假定失败而反复覆盖。",
                "request_id": getattr(request.state, "request_id", ""),
                "detail_url": f"/records/{record_id}",
            },
            status_code=503,
        )
    if update_result.replayed:
        notice = "text_replayed=1"
    elif update_result.changed:
        notice = "text_saved=1"
    else:
        notice = "text_unchanged=1"
    return RedirectResponse(f"/records/{record_id}?{notice}", status_code=303)


@router.post("/records/{record_id}/edit/cancel")
def cancel_record_text_edit(
    request: Request,
    record_id: str,
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请返回记录详情重新打开表单。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    service = _capture_service(request, session)
    try:
        record = service.get_owned_record(auth.owner_id, record_id)
    except RecordNotFoundError:
        session.rollback()
        _not_found()
    if record.privacy_level == "STRICT":
        session.rollback()
        return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
    session.rollback()
    return RedirectResponse(f"/records/{record_id}", status_code=303)


@router.post("/records/{record_id}/metadata")
def update_record_metadata(
    request: Request,
    record_id: str,
    expected_version: int = Form(...),
    record_kind: str = Form(...),
    privacy_level: str = Form(...),
    memory_category: str = Form(default=""),
    event_time_precision: str = Form(...),
    event_time_value: str = Form(default=""),
    event_time_text: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
):
    auth, _identity, session = current
    if auth is None:
        from app.web.routes import require_page_session

        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请重新打开记录详情。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    service = _capture_service(request, session)
    if record_kind != "MEMORY":
        # 非“人生记忆”时服务端直接忽略记忆子类型，不接受表单残留值。
        memory_category = ""
    try:
        existing_record = service.get_owned_record(auth.owner_id, record_id)
        if existing_record.privacy_level == "STRICT":
            session.rollback()
            return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
        record = service.update_metadata(
            owner_id=auth.owner_id,
            record_id=record_id,
            expected_version=expected_version,
            record_kind=record_kind,
            memory_category=memory_category or None,
            privacy_level=privacy_level,
            event_time_precision=event_time_precision,
            event_time_value=event_time_value or None,
            event_time_text=event_time_text or None,
        )
        session.commit()
    except RecordNotFoundError:
        session.rollback()
        from fastapi import HTTPException

        raise HTTPException(status_code=404)
    except VersionConflictError:
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 409,
                "title": "记录已在其他页面变化",
                "message": "为避免覆盖修改，本次没有保存。请返回详情重新读取最新版本。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=409,
        )
    except CaptureValidationError as exc:
        session.rollback()
        if getattr(exc, "code", "") == "RECORD_STRICT_BLOCKED":
            return RedirectResponse("/manage/privacy?strict_blocked=1", status_code=303)
        if str(exc) == "KNOWLEDGE_KIND_LOCKED":
            current_record = service.get_owned_record(auth.owner_id, record_id)
            return _render(
                request,
                "records/detail.html",
                _detail_context(
                    auth, current_record, has_knowledge_item=True,
                    form={
                        "record_kind": current_record.record_kind,
                        "memory_category": memory_category,
                        "privacy_level": privacy_level,
                        "event_time_precision": event_time_precision,
                        "event_time_value": event_time_value,
                        "event_time_text": event_time_text,
                        "expected_version": expected_version,
                    },
                    form_error="KNOWLEDGE_KIND_LOCKED：已有知识条目的记录不能改成人生记忆或未分类；本次整份元数据均未保存，原文和知识条目未改变。",
                ),
                status_code=409,
            )
        try:
            current_record = service.get_owned_record(auth.owner_id, record_id)
        except RecordNotFoundError:
            from fastapi import HTTPException

            raise HTTPException(status_code=404)
        form = {
            "record_kind": record_kind,
            "memory_category": memory_category,
            "privacy_level": privacy_level,
            "event_time_precision": event_time_precision,
            "event_time_value": event_time_value,
            "event_time_text": event_time_text,
            "expected_version": expected_version,
        }
        return _render(
            request,
            "records/detail.html",
            _detail_context(
                auth,
                current_record,
                form=form,
                form_error="事件时间或枚举值不符合要求，请检查后重试；原文未改变。",
            ),
            status_code=422,
        )
    except SQLAlchemyError:
        session.rollback()
        raise
    return RedirectResponse(f"/records/{record_id}?saved=1", status_code=303)
