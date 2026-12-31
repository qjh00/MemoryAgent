from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import AuditService
from app.capture.models import SourceRecord
from app.capture.service import CaptureService, RecordNotFoundError
from app.db.versioning import VersionConflictError
from app.identity.dependencies import get_db
from app.identity.service import IdentityError
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/manage")


def _error(request: Request, status: int, title: str, message: str):
    return _render(request, "error.html", {
        "status_code": status, "title": title, "message": message,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


PRIVACY_KINDS = ("all", "daily", "recall", "knowledge")
PRIVACY_KIND_LABELS = {
    "all": "全部",
    "daily": "每日小记",
    "recall": "回忆拾取",
    "knowledge": "知识目录",
}


def _privacy_kind(record: SourceRecord) -> str:
    if record.record_kind == "KNOWLEDGE":
        return "knowledge"
    if record.record_kind == "MEMORY" and record.memory_category == "RECALL":
        return "recall"
    if record.record_kind == "MEMORY":
        return "daily"
    return "other"


def _privacy_kind_label(record: SourceRecord) -> str:
    return {
        "daily": "每日小记",
        "recall": "回忆拾取",
        "knowledge": "知识目录",
        "other": "未分类",
    }[_privacy_kind(record)]


def _strict_records(session: Session, owner_id: str) -> list[SourceRecord]:
    return list(session.scalars(select(SourceRecord).where(
        SourceRecord.owner_id == owner_id,
        SourceRecord.privacy_level == "STRICT",
        SourceRecord.deleted_at.is_(None),
    ).order_by(
        SourceRecord.record_date.desc(), SourceRecord.received_at.desc(), SourceRecord.id.desc()
    )).all())


def _privacy_counts(records: list[SourceRecord]) -> dict[str, int]:
    counts = {kind: 0 for kind in PRIVACY_KINDS}
    counts["all"] = len(records)
    for record in records:
        kind = _privacy_kind(record)
        if kind in counts:
            counts[kind] += 1
    return counts


def _render_privacy(
    request: Request, auth, session: Session, *, kind: str = "all",
    error: str | None = None, status_code: int = 200,
    unlock_error: str | None = None, unstrict_done: bool = False,
    blocked_notice: bool = False,
):
    unlocked = auth.session_record.privacy_unlocked_at is not None
    all_records = _strict_records(session, auth.owner_id) if unlocked else []
    counts = _privacy_counts(all_records)
    records = (
        [record for record in all_records if _privacy_kind(record) == kind]
        if unlocked and kind != "all"
        else all_records
    )
    response = _render(request, "manage/privacy.html", {
        "csrf_token": auth.csrf_token,
        "page_title": "隐私管理",
        "active": "manage_privacy",
        "privacy_unlocked": unlocked,
        "records": records,
        "counts": counts,
        "kind": kind,
        "kind_labels": PRIVACY_KIND_LABELS,
        "privacy_kind_label": _privacy_kind_label,
        "error": error,
        "unlock_error": unlock_error,
        "unstrict_done": unstrict_done,
        "blocked_notice": blocked_notice,
        "idle_lock_minutes": request.app.state.settings.idle_lock_seconds // 60,
    }, status_code=status_code)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


@router.get("/privacy", response_class=HTMLResponse)
def privacy_manage(
    request: Request, kind: str = "all", unstrict: str = "", strict_blocked: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if kind not in PRIVACY_KINDS:
        raise HTTPException(status_code=422, detail="不支持的隐私记录分类。")
    return _render_privacy(
        request, auth, session, kind=kind, unstrict_done=unstrict == "1",
        blocked_notice=strict_blocked == "1",
    )


@router.post("/privacy/unlock", response_class=HTMLResponse)
def privacy_unlock(
    request: Request, password: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, service, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    locked_until, _failures = service.login_lock()
    if locked_until is not None:
        return _render_privacy(
            request, auth, session, status_code=429,
            unlock_error="密码错误次数过多，暂时锁定，请稍后再试。",
        )
    owner_id = service.verify_credentials(password)
    if owner_id is None or owner_id != auth.owner_id:
        locked, _until = service.record_failed_login()
        AuditService(session).record(
            owner_id=None, actor_type="SYSTEM", action="LOGIN_FAILED",
            entity_type="AUTH_SESSION", metadata={"retryable": True},
        )
        if locked:
            AuditService(session).record(
                owner_id=None, actor_type="SYSTEM", action="LOGIN_LOCKED",
                entity_type="AUTH_SESSION", metadata={"retryable": True},
            )
        session.commit()
        message = (
            "失败次数已达上限，密码验证暂时锁定。" if locked
            else "密码不正确，无法解锁隐私专区。"
        )
        return _render_privacy(request, auth, session, status_code=401, unlock_error=message)

    service.clear_login_failures()
    service.mark_privacy_unlocked(auth.session_record)
    AuditService(session).record(
        owner_id=auth.owner_id, actor_type="USER", action="PRIVACY_UNLOCKED",
        entity_type="AUTH_SESSION", entity_id=auth.session_record.id,
        metadata={"section": "privacy", "reason": "credential_check", "status": "unlocked"},
    )
    session.commit()
    return RedirectResponse("/manage/privacy", status_code=303)


@router.post("/privacy/lock", response_class=HTMLResponse)
def privacy_lock(
    request: Request, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, service, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    service.lock_privacy(auth.session_record)
    AuditService(session).record(
        owner_id=auth.owner_id, actor_type="USER", action="PRIVACY_LOCKED",
        entity_type="AUTH_SESSION", entity_id=auth.session_record.id,
        metadata={"section": "privacy", "reason": "manual_lock", "status": "locked"},
    )
    session.commit()
    return RedirectResponse("/manage/privacy", status_code=303)


@router.post("/privacy/{record_id}/unstrict", response_class=HTMLResponse)
def privacy_unstrict(
    request: Request, record_id: str, expected_version: int = Form(default=0),
    confirm_unstrict: str = Form(default=""), csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    if auth.session_record.privacy_unlocked_at is None:
        return _error(request, 403, "隐私专区已锁定", "请先输入密码一次解锁，再执行解除严格私密操作。")
    if confirm_unstrict.lower() not in {"on", "1", "true", "yes"}:
        return _error(request, 400, "未确认解除", "解除严格私密前必须勾选确认；本次未修改。")
    try:
        record = CaptureService(session).get_owned_record(auth.owner_id, record_id)
        if record.privacy_level != "STRICT":
            session.rollback()
            return _error(request, 404, "隐私记录不存在", "记录不存在、已删除或不属于当前用户。")
        CaptureService(session).update_metadata(
            owner_id=auth.owner_id, record_id=record_id,
            expected_version=expected_version, record_kind=record.record_kind,
            memory_category=record.memory_category, privacy_level="NORMAL",
            event_time_precision=record.event_time_precision,
            event_time_value=record.event_time_value,
            event_time_text=record.event_time_text,
        )
        session.commit()
    except RecordNotFoundError:
        session.rollback()
        return _error(request, 404, "隐私记录不存在", "记录不存在、已删除或不属于当前用户。")
    except VersionConflictError:
        session.rollback()
        return _error(request, 409, "记录已变化", "记录版本已更新，请刷新页面核对后再操作。")
    return RedirectResponse("/manage/privacy", status_code=303)


@router.get("/security", response_class=HTMLResponse)
def security_page(
    request: Request, password_changed: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render_security(
        request, auth, session, password_changed=password_changed == "1"
    )


def _render_security(
    request: Request, auth, session: Session, *, password_changed: bool = False,
    error: str | None = None, status_code: int = 200,
):
    return _render(request, "manage/security.html", {
        "csrf_token": auth.csrf_token,
        "page_title": "账号安全",
        "active": "manage_security",
        "idle_lock_minutes": request.app.state.settings.idle_lock_seconds // 60,
        "password_changed": password_changed,
        "error": error,
        "current_password": "",
        "feishu_enabled": bool(request.app.state.settings.feishu_enabled),
    }, status_code=status_code)


@router.post("/security/password", response_class=HTMLResponse)
def change_password(
    request: Request, current_password: str = Form(default=""),
    new_password: str = Form(default=""), confirm_password: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, service, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新页面后重试。")
    if new_password != confirm_password:
        return _render_security(
            request, auth, session, status_code=422,
            error="两次输入的新密码不一致，尚未修改。",
        )
    try:
        service.change_password(
            auth.owner_id,
            current_session_id=auth.session_record.id,
            current_password=current_password,
            new_password=new_password,
        )
        session.commit()
    except IdentityError as exc:
        if exc.code == "CURRENT_PASSWORD_INVALID":
            session.commit()
            return _render_security(
                request, auth, session, status_code=401,
                error="当前密码不正确；连续失败会暂时锁定验证。",
            )
        session.rollback()
        if exc.code == "LOGIN_LOCKED":
            return _render_security(
                request, auth, session, status_code=429,
                error="密码错误次数过多，暂时锁定，请稍后再试。",
            )
        if exc.code == "PASSWORD_UNCHANGED":
            return _render_security(
                request, auth, session, status_code=400,
                error="新密码不能与当前密码相同。",
            )
        return _render_security(
            request, auth, session, status_code=422,
            error="新密码不符合长度要求（至少 12 位、最多 1024 位），尚未修改。",
        )
    return RedirectResponse("/manage/security?password_changed=1", status_code=303)
