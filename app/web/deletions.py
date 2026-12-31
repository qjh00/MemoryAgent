from __future__ import annotations

import secrets
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.deletion.models import DeletionOperation
from app.deletion.service import (
    DELETION_SECTIONS,
    DeletionError,
    DeletionScope,
    DeletionService,
)
from app.identity.dependencies import get_db
from app.web.exports import _root as export_root
from app.web.grants import _valid_csrf
from app.web.reviews import _error
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code

router = APIRouter(prefix="/deletions")


def _service(request: Request, session: Session) -> DeletionService:
    configured = getattr(request.app.state, "deletion_manifest_path", None)
    manifest = Path(configured) if configured else Path("data/deletion-log/deletions.jsonl")
    backup_root = getattr(request.app.state, "deletion_backup_root", None)
    backup_service = getattr(request.app.state, "deletion_backup_service", None)
    database_path = getattr(request.app.state, "deletion_database_path", None)
    if database_path is None:
        settings = getattr(request.app.state, "settings", None)
        database_path = getattr(settings, "database_path", None)
    secondary_root = getattr(request.app.state, "deletion_secondary_root", None)
    if secondary_root is None:
        settings = getattr(request.app.state, "settings", None)
        secondary_root = getattr(settings, "backup_secondary_root", None)
    return DeletionService(
        session,
        manifest_path=manifest,
        export_root=export_root(request),
        backup_service=backup_service,
        backup_root=Path(backup_root) if backup_root is not None else None,
        database_path=Path(database_path) if database_path is not None else None,
        secondary_root=secondary_root,
    )


def _require_section(section: str) -> str:
    if section not in DELETION_SECTIONS:
        raise DeletionError("DELETION_SECTION_INVALID")
    return section


def _scope(
    scope_type: str, mode: str, record_day: str, record_ids: str, section: str
) -> DeletionScope:
    section = _require_section(section)
    if scope_type == "DAY":
        return DeletionScope(
            scope_type, record_day=date.fromisoformat(record_day), mode=mode, section=section
        )
    if scope_type == "ALL":
        return DeletionScope(scope_type, mode=mode, section=section)
    ids = tuple(value.strip() for value in record_ids.splitlines() if value.strip())
    return DeletionScope("RECORDS", record_ids=ids, mode=mode, section=section)


def _record_section(record) -> str:
    if record.record_kind == "KNOWLEDGE":
        return "knowledge"
    if record.record_kind == "MEMORY":
        return "recall" if record.memory_category == "RECALL" else "daily"
    return "unclassified"


@router.get("")
def deletion_page(
    request: Request, section: str = "",
    current=Depends(load_current_session), session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if section not in DELETION_SECTIONS:
        return _error(
            request, 400, "无法打开删除页",
            "删除数据入口限定在整理板块的四个部分中，请从对应整理页进入。",
        )
    return _render(request, "deletions/new.html", {
        "csrf_token": auth.csrf_token, "page_title": "删除数据", "active": "organize",
        "section": section, "section_label": DELETION_SECTIONS[section],
    })


@router.get("/records/{record_id}")
def delete_record_page(
    request: Request, record_id: str, mode: str = "RECORD",
    current=Depends(load_current_session), session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    from app.capture.models import SourceRecord
    from sqlalchemy import select

    record = session.scalar(select(SourceRecord).where(
        SourceRecord.id == record_id, SourceRecord.owner_id == auth.owner_id,
        SourceRecord.deleted_at.is_(None),
    ))
    if record is None:
        return _error(request, 404, "记录不存在", "记录不存在、已删除或不属于当前用户。")
    if record.privacy_level == "STRICT":
        return _error(
            request, 403, "严格私密记录不可在此删除",
            "严格私密记录只保存在隐私管理中，请先到「管理 · 隐私」查看或解除严格私密。",
        )
    section = _record_section(record)
    scope = DeletionScope(
        "RECORDS", record_ids=(record_id,), mode=mode, section=section
    )
    try:
        preview = _service(request, session).preview(auth.owner_id, scope)
    except DeletionError as exc:
        return _error(
            request, 400, "无法预览删除范围",
            f"删除模式或记录范围无效（{safe_error_code(exc.code)}）；请核对后重试。",
        )
    return _render(request, "deletions/confirm.html", {
        "csrf_token": auth.csrf_token, "preview": preview,
        "scope_type": "RECORDS", "mode": mode, "record_day": "",
        "record_ids": record_id, "section": section,
        "section_label": DELETION_SECTIONS[section],
        "idempotency_key": "web-delete-" + secrets.token_urlsafe(24),
        "page_title": "确认删除", "active": "organize",
    })


@router.post("/preview")
def preview_deletion(
    request: Request, scope_type: str = Form(...), mode: str = Form(default="RECORD"),
    record_day: str = Form(default=""), record_ids: str = Form(default=""),
    section: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    try:
        scope = _scope(scope_type, mode, record_day, record_ids, section)
        preview = _service(request, session).preview(auth.owner_id, scope)
    except (ValueError, DeletionError) as exc:
        code = getattr(exc, "code", "DELETION_SCOPE_INVALID")
        return _error(
            request, 400, "无法预览删除范围",
            f"范围无效、日期格式不正确、超出本板块范围或包含不可见记录（{safe_error_code(code)}）；请核对后重试。",
        )
    return _render(request, "deletions/confirm.html", {
        "csrf_token": auth.csrf_token, "preview": preview,
        "scope_type": scope_type, "mode": mode,
        "record_day": record_day, "record_ids": record_ids,
        "section": section, "section_label": DELETION_SECTIONS[section],
        "idempotency_key": "web-delete-" + secrets.token_urlsafe(24),
        "page_title": "确认删除", "active": "organize",
    })


@router.post("")
def execute_deletion(
    request: Request, scope_type: str = Form(...), mode: str = Form(default="RECORD"),
    record_day: str = Form(default=""), record_ids: str = Form(default=""),
    section: str = Form(default=""),
    idempotency_key: str = Form(...), confirmation: str = Form(default=""),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    try:
        scope = _scope(scope_type, mode, record_day, record_ids, section)
        service = _service(request, session)
        operation = service.execute(
            auth.owner_id, scope, idempotency_key, confirmation=confirmation
        )
        session.commit()
        if operation.status == "COMMITTED" and not operation.manifest_synced:
            try:
                service.sync_manifest(operation.id)
                session.commit()
            except OSError:
                session.rollback()
        if operation.cleanup_status == "PENDING":
            service.cleanup_after_commit(operation.id)
            session.commit()
    except (ValueError, DeletionError) as exc:
        session.rollback()
        code = getattr(exc, "code", "")
        if code == "DELETION_NOT_VISIBLE":
            status = 404
        elif code in {
            "DELETION_BACKUP_FAILED",
            "DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION",
            "DELETION_BACKUP_DATABASE_PATH_UNAVAILABLE",
            "DELETION_BACKUP_TRANSACTION_UNREADABLE",
        }:
            status = 503
        else:
            status = 400
        if code == "DELETION_BACKUP_FAILED":
            detail = "删除前备份未成功，本次删除和导出撤销均未执行。请检查本地 backup/ 目录和磁盘空间后重试；不要把本次操作视为已删除。"
        elif code == "DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION":
            detail = "当前会话存在未提交修改，无法形成一致的删除前恢复点；本次未删除。请刷新页面后重新核对并提交。"
        elif code in {
            "DELETION_BACKUP_DATABASE_PATH_UNAVAILABLE",
            "DELETION_BACKUP_TRANSACTION_UNREADABLE",
        }:
            detail = "无法确认数据库备份位置或事务状态，本次高影响删除未执行。请检查运行配置后重试。"
        else:
            safe_code = safe_error_code(code, fallback="DELETION_REJECTED")
            detail = f"请核对范围、日期、确认短语和重复提交（{safe_code}）；本次删除未执行。"
        return _error(request, status, "删除未执行", detail)
    return RedirectResponse(f"/deletions/{operation.id}", status_code=303)


@router.get("/{operation_id}")
def deletion_detail(
    request: Request, operation_id: str, current=Depends(load_current_session),
    session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    operation = session.get(DeletionOperation, operation_id)
    if operation is None or operation.owner_id != auth.owner_id:
        return _error(request, 404, "删除操作不存在", "操作不存在或不属于当前用户。")
    return _render(request, "deletions/detail.html", {
        "csrf_token": auth.csrf_token, "operation": operation,
        "page_title": "删除结果", "active": "organize",
    })


@router.post("/{operation_id}/sync-manifest")
def sync_manifest(
    request: Request, operation_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session=Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    operation = session.get(DeletionOperation, operation_id)
    if operation is None or operation.owner_id != auth.owner_id:
        return _error(request, 404, "删除操作不存在", "操作不存在或不属于当前用户。")
    try:
        _service(request, session).sync_manifest(operation.id)
        session.commit()
    except OSError:
        session.rollback()
        return _error(request, 503, "清单暂未写入", "数据库删除已生效，但独立清单写入失败。请稍后重试；不要认为已经同步。")
    return RedirectResponse(f"/deletions/{operation.id}", status_code=303)
