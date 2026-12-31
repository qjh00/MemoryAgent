from __future__ import annotations

import logging
import secrets
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from anyio.to_thread import run_sync
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.exports.service import ExportError, ExportScope, ExportService
from app.identity.dependencies import get_db
from app.web.grants import _valid_csrf
from app.web.reviews import _error
from app.web.routes import _render, load_current_session, require_page_session
from app.web.date_controls import DateControlError, empty_date_field, parse_date_range
from app.web.safe_display import safe_error_code

router = APIRouter(prefix="/exports")
logger = logging.getLogger("memory_agent.export_cleanup")

FORM_VALIDATION_ERROR_CODES = {
    "EXPORT_SECTIONS_INVALID",
    "EXPORT_FORMAT_INVALID",
    "EXPORT_DATE_RANGE_INVALID",
}


@dataclass(frozen=True)
class ExportFormData:
    scope_type: str
    csrf_token: str
    record_day: str
    record_ids: str
    sections: tuple[str, ...]
    export_format: str
    date_from_raw: str
    date_to_raw: str
    date_from_field: object
    date_to_field: object
    date_error: DateControlError | None = None

    def to_scope(self) -> ExportScope:
        if self.scope_type == "SECTION_RANGE":
            if self.date_error is not None:
                raise self.date_error
            return ExportScope(
                "SECTION_RANGE",
                sections=tuple(self.sections),
                date_from=self.date_from_field.value,
                date_to=self.date_to_field.value,
                export_format=self.export_format or "MARKDOWN",
            )
        if self.scope_type == "DAY":
            if not self.record_day:
                raise ExportError("EXPORT_SCOPE_INVALID")
            return ExportScope("DAY", record_day=date.fromisoformat(self.record_day))
        ids = tuple(value.strip() for value in self.record_ids.splitlines() if value.strip())
        return ExportScope("RECORDS", record_ids=ids)


async def read_export_form(request: Request) -> ExportFormData:
    form = await request.form()
    date_error: DateControlError | None = None
    try:
        date_from_field, date_to_field = parse_date_range(
            form,
            start_prefix="date_from",
            end_prefix="date_to",
            start_label="开始日期",
            end_label="结束日期",
        )
    except DateControlError as exc:
        date_error = exc
        date_from_field = (
            exc.start_field
            or exc.field
            or empty_date_field("date_from", "开始日期")
        )
        date_to_field = exc.end_field or empty_date_field("date_to", "结束日期")
    return ExportFormData(
        scope_type=str(form.get("scope_type", "")),
        csrf_token=str(form.get("csrf_token", "")),
        record_day=str(form.get("record_day", "")),
        record_ids=str(form.get("record_ids", "")),
        sections=tuple(form.getlist("sections")),
        export_format=str(form.get("export_format", "MARKDOWN")),
        date_from_raw=str(form.get("date_from", "")),
        date_to_raw=str(form.get("date_to", "")),
        date_from_field=date_from_field,
        date_to_field=date_to_field,
        date_error=date_error,
    )


def _root(request: Request) -> Path:
    configured = getattr(request.app.state, "export_root", None)
    return Path(configured) if configured is not None else Path("exports")


@router.get("")
def export_page(
    request: Request, current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render(request, "exports/new.html", {
        "csrf_token": auth.csrf_token, "preview": None,
        "page_title": "数据导出", "active": "exports",
        "date_from_field": empty_date_field("date_from", "开始日期"),
        "date_to_field": empty_date_field("date_to", "结束日期"),
        "selected_sections": ("DAILY", "RECALL", "KNOWLEDGE"),
        "selected_format": "MARKDOWN",
    })


@router.post("/preview")
def preview_export(
    request: Request,
    form_data: ExportFormData = Depends(read_export_form),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, form_data.csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    try:
        scope = form_data.to_scope()
        preview = ExportService(session, export_root=_root(request)).preview(auth.owner_id, scope)
    except DateControlError as exc:
        return _error(request, 422, "日期范围无效", str(exc))
    except ExportError as exc:
        status_code = 422 if exc.code in FORM_VALIDATION_ERROR_CODES else 400
        title = "导出条件无效" if status_code == 422 else "无法预览导出"
        return _error(
            request, status_code, title,
            f"范围无效、日期格式不正确或包含不可见记录（{safe_error_code(exc.code)}）；请核对后重试。",
        )
    except ValueError:
        return _error(
            request, 400, "无法预览导出",
            "范围无效、日期格式不正确或包含不可见记录（EXPORT_SCOPE_INVALID）；请核对后重试。",
        )
    return _render(request, "exports/preview.html", {
        "csrf_token": auth.csrf_token, "preview": preview,
        "scope": scope, "form_data": form_data,
        "scope_type": form_data.scope_type,
        "record_day": form_data.record_day, "record_ids": form_data.record_ids,
        "sections": form_data.sections, "export_format": form_data.export_format,
        "date_from_field": form_data.date_from_field,
        "date_to_field": form_data.date_to_field,
        "request_hash": scope.request_hash(),
        "idempotency_key": "web-export-" + secrets.token_urlsafe(24),
        "page_title": "预览导出范围", "active": "exports",
    })


@router.post("")
def create_export(
    request: Request,
    idempotency_key: str = Form(...),
    form_data: ExportFormData = Depends(read_export_form),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, form_data.csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    try:
        scope = form_data.to_scope()
        service = ExportService(session, export_root=_root(request))
        preview = service.preview(auth.owner_id, scope)
        if preview.get("too_large"):
            raise ExportError("EXPORT_RANGE_TOO_LARGE")
        if preview["record_count"] == 0:
            raise ExportError("EXPORT_EMPTY_SCOPE")
        job = service.create(auth.owner_id, scope, idempotency_key)
        session.commit()
    except Exception as exc:
        session.rollback()
        if isinstance(exc, DateControlError):
            return _error(request, 422, "日期范围无效", str(exc))
        # service.create 已处理生成阶段异常；这里处理 commit 失败等“文件已写出
        # 但任务未持久化”的窗口，避免产生无法撤销、无人追踪的 ZIP。
        if "job" in locals() and job is not None and getattr(job, "id", None):
            shutil.rmtree(_root(request) / job.id, ignore_errors=True)
        if isinstance(exc, ExportError):
            status_code = 422 if exc.code in FORM_VALIDATION_ERROR_CODES else 400
            title = "导出条件无效" if status_code == 422 else "导出未生成"
            return _error(
                request, status_code, title,
                f"请检查日期、范围、重复提交或记录可见性（{safe_error_code(exc.code)}）；本次未生成可用导出。",
            )
        if isinstance(exc, ValueError):
            code = safe_error_code(getattr(exc, "code", ""))
            return _error(
                request, 400, "导出未生成",
                f"请检查日期、范围、重复提交或记录可见性（{code}）；本次未生成可用导出。",
            )
        logger.error("export_create_commit_failed error_type=%s", type(exc).__name__)
        return _error(request, 503, "导出暂未完成", "数据库未能保存导出任务，本次文件已清理，请稍后重试。")
    return RedirectResponse(f"/exports/{job.id}", status_code=303)


@router.get("/{export_id}")
def export_detail(
    request: Request, export_id: str, current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    from app.exports.models import ExportJob

    job = session.get(ExportJob, export_id)
    if job is None or job.owner_id != auth.owner_id:
        return _error(request, 404, "导出不存在", "文件不存在、已过期或不属于当前用户。")
    return _render(request, "exports/detail.html", {
        "job": job, "csrf_token": auth.csrf_token,
        "page_title": "导出任务", "active": "exports",
    })


@router.get("/{export_id}/download")
def download_export_get(export_id: str):
    return JSONResponse(
        {"detail": "下载需要从导出详情页使用 POST 表单并校验 CSRF。"}, status_code=405
    )


@router.post("/{export_id}/download")
def download_export(
    request: Request, export_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新导出详情页后重试。")
    service = ExportService(session, export_root=_root(request))
    try:
        path, job = service.get_download(auth.owner_id, export_id)
        session.commit()
    except ExportError as exc:
        session.rollback()
        code = safe_error_code(exc.code, fallback="EXPORT_DOWNLOAD_UNAVAILABLE")
        return _error(
            request, 404, "无法下载",
            f"导出不存在、已过期、已下载或文件缺失（{code}）。",
        )

    def cleanup_sync() -> None:
        directory = path.parent
        try:
            path.unlink(missing_ok=True)
            shutil.rmtree(directory, ignore_errors=False)
        except OSError as exc:
            # 文件可能仍被系统占用；保留 READY 与路径，并明确记录清理失败。
            logger.error(
                "export_file_cleanup_failed export_id=%s error_type=%s",
                export_id, type(exc).__name__,
            )
            return
        try:
            factory = request.app.state.runtime.session_factory
            with factory() as db:
                from app.exports.models import ExportJob

                current_job = db.get(ExportJob, export_id)
                if current_job is not None:
                    current_job.downloaded_at = service.clock()
                    current_job.status = "DOWNLOADED"
                    current_job.file_path = None
                    db.commit()
        except Exception as exc:  # noqa: BLE001 - 响应已发出，不能再向客户端改状态
            logger.error(
                "export_download_mark_failed export_id=%s error_type=%s",
                export_id, type(exc).__name__,
            )

    async def cleanup() -> None:
        await run_sync(cleanup_sync)

    return FileResponse(
        path, media_type="application/zip",
        filename=f"memory-export-{export_id}.zip", background=cleanup,
    )
