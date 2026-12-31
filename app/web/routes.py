from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import AuditService
from app.capture.models import SourceRecord
from app.capture.time import UTC8
from app.config import Settings
from app.identity.dependencies import get_db, get_identity_service
from app.identity.models import AuthSession
from app.identity.service import AuthContext, IdentityService
from app.web.forms import (
    issue_login_csrf,
    safe_next_path,
    safe_unlock_next_path,
    verify_login_csrf,
)
from app.web.templates import create_templates

router = APIRouter()
templates = create_templates()
SESSION_COOKIE = "memory_session"
CSRF_COOKIE = "memory_csrf"
LOGIN_CSRF_COOKIE = "memory_login_csrf"


@dataclass
class CurrentSession:
    owner_id: str
    csrf_token: str
    token: str
    session_record: AuthSession
    idle_locked: bool = False


def _cookie_kwargs(settings: Settings) -> dict:
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": settings.cookie_secure,
        "path": "/",
    }


def _render(request: Request, name: str, context: dict, status_code: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name=name,
        context={"request": request, **context},
        status_code=status_code,
    )


def _login_redirect(next_path: str | None = None) -> RedirectResponse:
    location = "/login"
    if next_path and next_path != "/":
        location += "?next=" + quote(next_path, safe="")
    return RedirectResponse(location, status_code=303)


def _request_token(request: Request) -> str:
    return request.cookies.get(SESSION_COOKIE, "")


def load_current_session(
    request: Request,
    session: Session = Depends(get_db),
) -> tuple[CurrentSession | None, IdentityService, Session]:
    service = get_identity_service(request, session)
    token = _request_token(request)
    if not token:
        return None, service, session
    try:
        context = service.authenticate_session(token)
    except SQLAlchemyError:
        session.rollback()
        raise
    if context is None:
        # authenticate_session 可能已因禁用 owner 或绑定不一致写入撤销时间，
        # 这里必须提交该安全状态；不能连同撤销一起回滚。
        session.commit()
        return None, service, session
    locked = service.is_idle_locked(context.session)
    if locked:
        # 闲置锁发生时立即作废隐私专区解锁时间，避免重新通过全局解锁后
        # 仍保留敏感页的一次解锁状态。
        if context.session.privacy_unlocked_at is not None:
            context.session.privacy_unlocked_at = None
            session.commit()
        if request.url.path not in {"/unlock", "/logout"}:
            session.rollback()
            raise WebSessionLocked(request.url.path, method=request.method)
    csrf_token = request.cookies.get(CSRF_COOKIE, "")
    if not csrf_token or not service.validate_csrf(token, csrf_token):
        if request.url.path == "/unlock" and request.method == "POST":
            # 解锁使用独立的短期登录 CSRF；这里交由解锁 handler 校验。
            return (
                CurrentSession(
                    owner_id=context.owner_id,
                    csrf_token=csrf_token,
                    token=token,
                    session_record=context.session,
                    idle_locked=locked,
                ),
                service,
                session,
            )
        # Cookie 中的 CSRF 缺失时不能渲染可提交表单；会话本身仍可用于 GET，
        # 但所有 POST 都会失败。为简化恢复，这里按未认证处理。
        return None, service, session
    if not locked and request.method in {"GET", "HEAD"}:
        # 只有页面访问续期。POST 不写 last_seen_at：否则会在业务事务中留下
        # 待提交变更，既干扰提交故障注入，也会阻断删除前的一致性备份。
        service.touch_session(context.session)
        session.commit()
    return (
        CurrentSession(context.owner_id, csrf_token, token, context.session, locked),
        service,
        session,
    )


def require_page_session(
    request: Request,
    current: tuple[CurrentSession | None, IdentityService, Session] = Depends(load_current_session),
) -> CurrentSession:
    auth, service, session = current
    if auth is None:
        raise WebAuthenticationRequired(request.url.path)
    return auth


class WebAuthenticationRequired(Exception):
    def __init__(self, path: str) -> None:
        self.path = safe_next_path(path)


class WebSessionLocked(Exception):
    def __init__(self, path: str, *, method: str = "GET") -> None:
        self.path = safe_unlock_next_path(path, method=method)


def _is_api(request: Request) -> bool:
    return request.url.path == "/api" or request.url.path.startswith("/api/")


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    next: str | None = None,
    current=Depends(load_current_session),
) -> Response:
    auth, service, session = current
    if auth is not None:
        session.rollback()
        if auth.idle_locked:
            raise WebSessionLocked(request.url.path, method=request.method)
        return RedirectResponse("/", status_code=303)
    settings: Settings = request.app.state.settings
    safe_next = safe_next_path(next)
    try:
        initialized = service.is_initialized()
    except SQLAlchemyError:
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 503,
                "title": "服务暂不可用",
                "message": "无法读取身份初始化状态，请确认数据库已迁移后重试。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=503,
        )
    token, signed_cookie = issue_login_csrf(settings.session_secret or "dev-only-login-csrf-secret")
    response = _render(
        request,
        "login.html",
        {
            "initialized": initialized,
            "csrf_token": token,
            "next_path": safe_next,
            "error": None,
        },
    )
    response.set_cookie(
        LOGIN_CSRF_COOKIE,
        signed_cookie,
        max_age=600,
        **_cookie_kwargs(settings),
    )
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return response


@router.post("/login")
def login_submit(
    request: Request,
    password: str = Form(default=""),
    csrf_token: str = Form(default=""),
    next: str = Form(default="/"),
    session: Session = Depends(get_db),
) -> Response:
    settings: Settings = request.app.state.settings
    safe_next = safe_next_path(next or request.query_params.get("next"))

    def login_form(error: str | None, status: int) -> HTMLResponse:
        token, signed_cookie = issue_login_csrf(
            settings.session_secret or "dev-only-login-csrf-secret"
        )
        response = _render(
            request,
            "login.html",
            {
                "initialized": True,
                "csrf_token": token,
                "next_path": safe_next,
                "error": error,
            },
            status_code=status,
        )
        response.set_cookie(
            LOGIN_CSRF_COOKIE, signed_cookie, max_age=600, **_cookie_kwargs(settings)
        )
        return response

    if not verify_login_csrf(
        settings.session_secret or "dev-only-login-csrf-secret",
        form_token=csrf_token,
        cookie_value=request.cookies.get(LOGIN_CSRF_COOKIE),
    ):
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请返回登录页重新打开表单。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )

    service = get_identity_service(request, session)
    try:
        if not service.is_initialized():
            session.rollback()
            return _render(
                request,
                "login.html",
                {
                    "initialized": False,
                    "csrf_token": "",
                    "next_path": safe_next,
                    "error": None,
                },
                status_code=409,
            )
        locked_until, _failures = service.login_lock()
        if locked_until is not None:
            session.rollback()
            return login_form("登录尝试过多，请稍后再试；默认锁定 15 分钟。", 429)

        owner_id = service.verify_credentials(password)
        if owner_id is None:
            locked, until = service.record_failed_login()
            AuditService(session).record(
                owner_id=None,
                actor_type="SYSTEM",
                action="LOGIN_FAILED",
                entity_type="AUTH_SESSION",
                metadata={"retryable": True},
            )
            if locked:
                AuditService(session).record(
                    owner_id=None,
                    actor_type="SYSTEM",
                    action="LOGIN_LOCKED",
                    entity_type="AUTH_SESSION",
                    metadata={"retryable": True},
                )
            session.commit()
            if locked:
                return login_form("失败次数已达上限，登录暂时锁定 15 分钟。", 401)
            return login_form("密码不正确，请重试。", 401)

        service.clear_login_failures()
        token, raw_csrf, _record = service.create_session(owner_id)
        AuditService(session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="LOGIN_SUCCEEDED",
            entity_type="AUTH_SESSION",
        )
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        raise

    response = RedirectResponse(safe_next, status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_seconds,
        **_cookie_kwargs(settings),
    )
    response.set_cookie(
        CSRF_COOKIE,
        raw_csrf,
        max_age=settings.session_ttl_seconds,
        **_cookie_kwargs(settings),
    )
    response.delete_cookie(LOGIN_CSRF_COOKIE, path="/")
    return response


def _render_unlock(
    request: Request,
    *,
    next_path: str,
    error: str | None,
    status_code: int,
    logout_csrf: str,
) -> HTMLResponse:
    settings: Settings = request.app.state.settings
    token, signed_cookie = issue_login_csrf(
        settings.session_secret or "dev-only-login-csrf-secret"
    )
    response = _render(
        request,
        "unlock.html",
        {
            "csrf_token": token,
            "next_path": next_path,
            "error": error,
            "logout_csrf": logout_csrf,
        },
        status_code=status_code,
    )
    response.set_cookie(
        LOGIN_CSRF_COOKIE,
        signed_cookie,
        max_age=600,
        **_cookie_kwargs(settings),
    )
    return response


@router.get("/unlock", response_class=HTMLResponse)
def unlock_page(
    request: Request,
    next: str | None = None,
    current=Depends(load_current_session),
) -> Response:
    auth, _service, session = current
    safe_next = safe_unlock_next_path(next)
    if auth is None:
        session.rollback()
        return _login_redirect(safe_next)
    if not auth.idle_locked:
        session.rollback()
        return RedirectResponse(safe_next, status_code=303)
    session.rollback()
    return _render_unlock(
        request,
        next_path=safe_next,
        error=None,
        status_code=200,
        logout_csrf=auth.csrf_token,
    )


@router.post("/unlock")
def unlock_submit(
    request: Request,
    password: str = Form(default=""),
    csrf_token: str = Form(default=""),
    next: str = Form(default="/"),
    current=Depends(load_current_session),
) -> Response:
    auth, service, session = current
    # 原始 POST 已在 WebSessionLocked 中映射为安全 GET；这里只校验隐藏目标。
    safe_next = safe_unlock_next_path(next)
    if auth is None:
        session.rollback()
        return _login_redirect(safe_next)

    settings: Settings = request.app.state.settings
    if not verify_login_csrf(
        settings.session_secret or "dev-only-login-csrf-secret",
        form_token=csrf_token,
        cookie_value=request.cookies.get(LOGIN_CSRF_COOKIE),
    ):
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "表单已失效",
                "message": "CSRF 校验失败，请返回解锁页重新打开表单。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )

    if not auth.idle_locked:
        session.rollback()
        return RedirectResponse(safe_next, status_code=303)

    try:
        locked_until, _failures = service.login_lock()
        if locked_until is not None:
            session.rollback()
            return _render_unlock(
                request,
                next_path=safe_next,
                error="密码错误次数过多，请稍后再试。",
                status_code=429,
                logout_csrf=auth.csrf_token,
            )

        owner_id = service.verify_credentials(password)
        if owner_id is None or owner_id != auth.owner_id:
            locked, until = service.record_failed_login()
            AuditService(session).record(
                owner_id=None,
                actor_type="SYSTEM",
                action="LOGIN_FAILED",
                entity_type="AUTH_SESSION",
                metadata={"retryable": True},
            )
            if locked:
                AuditService(session).record(
                    owner_id=None,
                    actor_type="SYSTEM",
                    action="LOGIN_LOCKED",
                    entity_type="AUTH_SESSION",
                    metadata={"retryable": True},
                )
            session.commit()
            message = (
                "失败次数已达上限，密码验证暂时锁定 15 分钟。"
                if locked
                else "密码不正确，请重试。"
            )
            return _render_unlock(
                request,
                next_path=safe_next,
                error=message,
                status_code=401,
                logout_csrf=auth.csrf_token,
            )

        service.clear_login_failures()
        service.unlock_session(auth.session_record)
        AuditService(session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="SESSION_UNLOCKED",
            entity_type="AUTH_SESSION",
        )
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        raise

    response = RedirectResponse(safe_next, status_code=303)
    response.delete_cookie(LOGIN_CSRF_COOKIE, path="/")
    return response


@router.post("/logout")
def logout(
    request: Request,
    csrf_token: str = Form(default=""),
    session: Session = Depends(get_db),
) -> Response:
    token = _request_token(request)
    service = get_identity_service(request, session)
    csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
    csrf_valid = bool(csrf_cookie) and hmac.compare_digest(csrf_cookie, csrf_token)
    context = (
        service.authenticate_session(token, csrf_token=csrf_token)
        if token and csrf_valid
        else None
    )
    if context is None:
        session.rollback()
        return _render(
            request,
            "error.html",
            {
                "status_code": 403,
                "title": "无法退出",
                "message": "会话已失效或 CSRF 校验失败，请重新登录。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=403,
        )
    if context.session.privacy_unlocked_at is not None:
        context.session.privacy_unlocked_at = None
    service.revoke_session(token)
    AuditService(session).record(
        owner_id=context.owner_id,
        actor_type="USER",
        action="LOGOUT_SUCCEEDED",
        entity_type="AUTH_SESSION",
    )
    session.commit()
    response = RedirectResponse("/login", status_code=303)
    settings: Settings = request.app.state.settings
    response.delete_cookie(SESSION_COOKIE, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return response


PAGES = {
    "/": ("today", "今日", "今日概览", "这里将按记录日展示需要你关注的记录、待确认事项和已确认档案。", "今日还是空的", "记忆捕获和整理流程将在 T04 之后接入。"),
    "/inbox": ("inbox", "收件箱", "收件箱", "未经确认的捕获会先进入收件箱，原文不会被 AI 覆盖。", "暂无已接入的捕获来源", "飞书与文字捕获将在后续任务实现。"),
    "/calendar": ("calendar", "日历", "日历视图", "未来可按 UTC+8 记录日查看历史记录和每日摘要。", "暂无可浏览的日期", "事件时间与日视图尚未接入。"),
    "/settings": ("settings", "我的", "安全与隐私", "当前提供单用户 Web 登录、会话空闲锁定和基础安全状态。", "更多设置将随功能开放", "空闲超时后需重新输入密码；密码修改、静态加密和通知隐藏尚未提供。"),
}


@router.get("/api/auth/check")
def api_auth_check(
    current=Depends(load_current_session),
) -> dict[str, bool]:
    auth, _service, _session = current
    if auth is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=401, detail="authentication required")
    return {"authenticated": True}


@router.get("/calendar", response_class=HTMLResponse)
def calendar(request: Request, current=Depends(load_current_session)):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    # R3：独立日历入口移除；按日期回看移到展示板块的每日小记。
    return RedirectResponse("/display/daily", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, current=Depends(load_current_session)):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return RedirectResponse("/manage/security", status_code=303)


@router.get("/settings/privacy", response_class=HTMLResponse)
def privacy_page(request: Request, current=Depends(load_current_session)):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return RedirectResponse("/manage/privacy", status_code=303)


def _page(request: Request, auth: CurrentSession, path: str) -> HTMLResponse:
    active, title, heading, description, empty_title, empty_detail = PAGES[path]
    settings: Settings = request.app.state.settings
    return _render(
        request,
        "placeholder.html",
        {
            "page_title": title,
            "active": active,
            "heading": heading,
            "eyebrow": "MEMORY AGENT / " + active.upper(),
            "description": description,
            "empty_title": empty_title,
            "empty_detail": empty_detail,
            "csrf_token": auth.csrf_token,
            "feishu_configured": bool(
                settings.feishu_enabled
                and settings.feishu_app_id
                and settings.feishu_app_secret
                and settings.feishu_allowed_open_id
                and settings.feishu_allowed_chat_id
            ),
        },
    )
