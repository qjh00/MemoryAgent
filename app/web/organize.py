from __future__ import annotations

import secrets
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.budget.service import BudgetError, BudgetService
from app.capture.service import (
    CaptureService,
    CaptureValidationError,
    RecordNotFoundError,
)
from app.db.versioning import VersionConflictError
from app.identity.dependencies import get_db
from app.jobs.models import AnalysisJob
from app.jobs.service import JobError, JobService
from app.model_gateway.runtime import gateway_identity
from app.organize.query import (
    ORGANIZE_SECTIONS,
    RecordPage,
    list_classify_records,
    list_memory_records,
)
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code
from app.web.styles import LABELS as STYLE_LABELS
from app.web.styles import _render_candidates

router = APIRouter(prefix="/organize")

KIND_LABELS = {
    "UNCLASSIFIED": "未分类",
    "DAILY_NOTE": "每日小记",
    "RECALL": "回忆拾取",
    "KNOWLEDGE": "知识目录",
}
CLASSIFY_TARGETS = (
    ("DAILY_NOTE", "每日小记"),
    ("RECALL", "回忆拾取"),
    ("KNOWLEDGE", "知识目录"),
)
ACTION_LABELS = {
    "FACT_EXTRACT": "提取事实/人物候选",
    "STYLE_REWRITE": "生成风格候选",
}
JOB_STATUS_LABELS = {
    "QUEUED": "排队中",
    "RUNNING": "处理中",
    "CANCEL_REQUESTED": "取消中",
    "SUCCEEDED": "已完成",
    "PARTIAL_SUCCESS": "部分完成",
    "NEEDS_REVIEW": "待确认",
    "FAILED_RETRYABLE": "等待重试",
    "FAILED_FINAL": "失败",
    "UNKNOWN_OUTCOME": "结果未知",
    "CANCELLED": "已取消",
    "BUDGET_BLOCKED": "预算阻断",
    "SECURITY_BLOCKED": "安全阻断",
}
TERMINAL_JOB_STATUSES = {
    "SUCCEEDED",
    "PARTIAL_SUCCESS",
    "NEEDS_REVIEW",
    "FAILED_FINAL",
    "UNKNOWN_OUTCOME",
    "CANCELLED",
    "BUDGET_BLOCKED",
    "SECURITY_BLOCKED",
}
JOB_STATUS_GUIDANCE = {
    "BUDGET_BLOCKED": "预算、额度或外发审批次数不足。请检查预算策略与审批额度后，再决定是否重新发起；当前不会自动调用模型。",
    "SECURITY_BLOCKED": "安全策略拦截了本次处理。严格私密记录不会进入整理，请前往隐私管理核对记录范围。",
    "FAILED_FINAL": "任务已达到最大尝试次数。可打开任务详情查看安全错误码，修正记录、授权或模型配置后重新发起。",
    "UNKNOWN_OUTCOME": "模型供应方返回了不确定结果，系统不会盲目重复扣费。请先在任务详情核对调用记录。",
    "CANCELLED": "任务已取消，未继续执行后续处理。",
    "NEEDS_REVIEW": "候选已生成，需要你在当前卡片或确认页核对后才会写入正式档案。",
    "PARTIAL_SUCCESS": "部分子项已完成、部分子项未完成。请查看子项状态和错误码，再处理失败部分。",
    "SUCCEEDED": "任务已完成，可查看生成结果。",
}
WORKER_START_HINT = (
    "Worker 未在 Web 进程内开启。请在项目根目录另开 PowerShell 运行 "
    r"powershell -ExecutionPolicy Bypass -File .\scripts\start-local.ps1 -Port 8989"
    "；也可以单独启动 Worker。"
)
INLINE_ERROR_MESSAGES = {
    "BUDGET_POLICY_REQUIRED": "尚未配置可用于当前模型的预算策略，未创建任务，也未调用模型。",
    "BUDGET_BLOCKED": "预算不足或已到期，未创建任务，也未调用模型。",
    "EXTERNAL_APPROVAL_REQUIRED": "当前真实模型需要匹配的外发审批，未创建任务，也未调用模型。",
    "EXTERNAL_APPROVAL_MISMATCH": "外发审批与当前记录不匹配，未创建任务，也未调用模型。",
    "EXTERNAL_APPROVAL_BUDGET_BLOCKED": "外发审批次数不足，未创建任务，也未调用模型。",
    "EXTERNAL_APPROVAL_AMBIGUOUS": "存在多条匹配的外发审批，无法安全选择，未创建任务。",
    "GRANT_INVALID_SELECTION": "这条记录不能用于该整理（可能不是普通隐私、类型不符或已删除）。",
    "GRANT_SCOPE_CHANGED": "记录内容、分类、隐私或版本已变化，请重新点击生成。",
    "GRANT_FINGERPRINT_MISMATCH": "授权信息不匹配，请重新点击生成。",
    "GRANT_EXPIRED": "确认已过期，请重新点击生成。",
    "GRANT_STATE_INVALID": "这个授权已处理或状态不允许本次操作。",
    "GRANT_IDEMPOTENCY_REUSED": "本次确认已用于其他授权，请重新点击生成。",
    "JOB_ALREADY_EXISTS": "这个授权已经创建过任务，已返回原任务状态。",
    "JOB_INVALID_ATTEMPTS": "任务参数无效，未创建任务。",
    "JOB_GRANT_NOT_READY": "授权尚未就绪，未创建任务。",
    "LOCAL_REAL_CALLS_DISABLED": "当前不是本地开发真实模型模式，未调用模型。",
    "EXTERNAL_APPROVAL_SCOPE_INVALID": "本地自动外发审批只支持普通隐私的单条人生记忆记录。",
}


def record_type_label(record) -> str:
    if record.record_kind == "MEMORY":
        return KIND_LABELS.get(record.memory_category or "", "记忆")
    return KIND_LABELS.get(record.record_kind, record.record_kind)


def _error(request: Request, status: int, title: str, message: str):
    return _render(request, "error.html", {
        "status_code": status, "title": title, "message": message,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _bad_filters(request: Request, message: str = "日期格式需为 YYYY-MM-DD，页码需为正整数。"):
    return _error(request, 422, "筛选条件无效", message)


def _parse_page(page: str) -> int:
    if not isinstance(page, str) or not (page.isascii() and page.isdecimal()):
        raise ValueError("invalid page")
    value = int(page)
    if value < 1:
        raise ValueError("invalid page")
    return value


def _parse_record_date(value: str) -> str | None:
    if not value:
        return None
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("invalid record_date")
    return value


def _model_status(request: Request) -> dict:
    settings = request.app.state.settings
    provider, model = gateway_identity(settings)
    is_real = provider != "fake"
    return {
        "is_real": is_real,
        "provider": provider,
        "model": model,
        "runtime_mode": settings.model_runtime_mode,
        "calls_enabled": bool(settings.model_calls_enabled),
        "worker_autostart": bool(settings.worker_autostart),
        "poll_interval_seconds": int(settings.worker_poll_interval_seconds),
        "label": (
            f"真实模型（{provider} / {model}）"
            if is_real else "本地假模型（fake / fake-model）"
        ),
    }


def _safe_job_error_code(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return safe_error_code(value)


def _job_status_payload(job: AnalysisJob, *, worker_autostart: bool) -> dict:
    items = [
        {
            "id": item.id,
            "status": item.status,
            "status_label": JOB_STATUS_LABELS.get(item.status, "未知状态"),
            "error_code": _safe_job_error_code(item.error_code),
        }
        for item in job.items
    ]
    result_urls = [f"/analysis/jobs/{job.id}"]
    if job.action == "FACT_EXTRACT":
        for item in job.items:
            review_url = f"/reviews/{item.source_record_id}"
            if review_url not in result_urls:
                result_urls.append(review_url)
    worker_hint = (
        WORKER_START_HINT
        if job.status == "QUEUED" and not worker_autostart
        else ""
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "status_label": JOB_STATUS_LABELS.get(job.status, "未知状态"),
        "terminal": job.status in TERMINAL_JOB_STATUSES,
        "action": job.action,
        "action_label": ACTION_LABELS.get(job.action, job.action),
        "error_code": _safe_job_error_code(job.error_code),
        "guidance": JOB_STATUS_GUIDANCE.get(job.status, ""),
        "items": items,
        "job_url": f"/analysis/jobs/{job.id}",
        "result_urls": result_urls,
        "worker_autostart": bool(worker_autostart),
        "worker_hint": worker_hint,
    }


@router.get("/jobs/{job_id}/status")
def organize_job_status(
    request: Request,
    job_id: str,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        job = JobService(session).get_for_owner(auth.owner_id, job_id)
    except JobError:
        return JSONResponse(
            status_code=404,
            content={"detail": "任务不存在或无权访问"},
        )
    settings = request.app.state.settings
    return JSONResponse(_job_status_payload(
        job,
        worker_autostart=bool(settings.worker_autostart),
    ))


def _memory_category_for_section(section: str) -> str | None:
    return {"daily": "DAILY_NOTE", "recall": "RECALL"}.get(section)


def _page_url(section: str, params: dict) -> str:
    filtered = {key: value for key, value in params.items() if value not in (None, "")}
    query = urlencode(filtered)
    return f"/organize/{section}" + (f"?{query}" if query else "")


def _deletion_service(request: Request, session: Session):
    from app.web.deletions import _service as build_deletion_service

    return build_deletion_service(request, session)


@router.get("/classify", response_class=HTMLResponse)
def classify_page(
    request: Request, classified: str = "", deleted: str = "",
    delete_error: str = "", page: str = "1",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        parsed_page = _parse_page(page)
    except ValueError:
        return _bad_filters(request)
    # 本板块只保留未分类的普通隐私记录；严格私密与已分类记录不在此展示。
    page_data = list_classify_records(
        session, auth.owner_id, kind="UNCLASSIFIED", privacy="EXCLUDE_STRICT",
        record_date=None, page=parsed_page,
    )
    return _render(request, "organize/classify.html", {
        "csrf_token": auth.csrf_token,
        "page_title": "消息分类",
        "active": "organize_classify",
        "section": "unclassified",
        "section_label": ORGANIZE_SECTIONS["unclassified"],
        "page_data": page_data,
        "classified": classified == "1",
        "deleted": deleted == "1",
        "delete_error": delete_error == "1",
        "targets": CLASSIFY_TARGETS,
        "kind_labels": KIND_LABELS,
        "type_label": record_type_label,
        "model_status": _model_status(request),
    })


@router.post("/classify/{record_id}")
def classify_record(
    request: Request, record_id: str, target: str = Form(...),
    expected_version: int = Form(default=0), return_kind: str = Form(default="UNCLASSIFIED"),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    if return_kind not in {"UNCLASSIFIED", "ALL", "DAILY_NOTE", "RECALL", "KNOWLEDGE"}:
        return_kind = "UNCLASSIFIED"
    try:
        CaptureService(session).classify_record(
            owner_id=auth.owner_id, record_id=record_id,
            expected_version=expected_version, target=target,
        )
        session.commit()
    except RecordNotFoundError:
        session.rollback()
        return _error(request, 404, "记录不存在", "记录不存在、已删除或不属于当前用户。")
    except VersionConflictError:
        session.rollback()
        return _error(request, 409, "记录已变化", "记录版本已更新，请刷新页面核对后再分类。")
    except CaptureValidationError as exc:
        session.rollback()
        if exc.code == "RECORD_STRICT_BLOCKED":
            return _error(
                request, 403, "严格私密记录不可分类",
                "严格私密内容只保存在隐私管理中，请先到「管理 · 隐私」查看或解除严格私密。",
            )
        status = 409 if exc.code == "KNOWLEDGE_KIND_LOCKED" else 400
        message = (
            "该记录已有知识条目，不能直接改成每日小记或回忆拾取；请先在知识目录整理中处理。"
            if exc.code == "KNOWLEDGE_KIND_LOCKED"
            else "分类目标无效，请选择每日小记、回忆拾取或知识目录。"
        )
        return _error(request, status, "分类未保存", message)
    return RedirectResponse(
        f"/organize/classify?kind={return_kind}&classified=1", status_code=303
    )


@router.post("/classify/{record_id}/delete")
def classify_delete_record(
    request: Request, record_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    from app.deletion.service import DeletionError, DeletionScope

    try:
        record = CaptureService(session).get_owned_record(auth.owner_id, record_id)
        if record.privacy_level != "NORMAL" or record.record_kind != "UNCLASSIFIED":
            session.rollback()
            return RedirectResponse("/organize/classify?delete_error=1", status_code=303)
        scope = DeletionScope(
            "RECORDS", record_ids=(record_id,), mode="RECORD", section="unclassified"
        )
        service = _deletion_service(request, session)
        operation = service.execute(
            auth.owner_id, scope,
            "inline-delete-" + secrets.token_urlsafe(24),
            confirmation="",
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
    except (RecordNotFoundError, ValueError, DeletionError):
        session.rollback()
        return RedirectResponse("/organize/classify?delete_error=1", status_code=303)
    return RedirectResponse("/organize/classify?deleted=1", status_code=303)


def _style_candidates_by_record(
    session: Session, owner_id: str, record_ids: list[str]
) -> dict[str, list]:
    if not record_ids:
        return {}
    from app.styles.models import StyleCandidate
    from app.styles.service import StyleCandidateService

    candidates = list(session.scalars(select(StyleCandidate).where(
        StyleCandidate.owner_id == owner_id,
        StyleCandidate.source_record_id.in_(record_ids),
    ).order_by(StyleCandidate.created_at.desc(), StyleCandidate.id.desc())).all())
    latest = StyleCandidateService.latest_by_style(candidates)
    grouped: dict[str, list] = {}
    for candidate in candidates:
        key = (candidate.source_record_id, candidate.style)
        if latest.get(key) is not None and latest[key].id != candidate.id:
            continue
        if candidate.status not in {"PENDING", "EDITED"}:
            continue
        grouped.setdefault(candidate.source_record_id, []).append(candidate)
    return grouped


def _inline_preview(
    session: Session, owner_id: str, grant_id: str, record_id: str, back: str
) -> dict | None:
    from app.grants.models import ExternalSendApproval, ModelGrant
    from app.grants.service import GrantError, GrantService

    if not grant_id or not record_id:
        return None
    try:
        grant = GrantService(session).get_for_owner(owner_id, grant_id)
    except GrantError:
        return None
    if grant.status != "PREVIEW":
        return None
    from app.capture.models import SourceRecord

    record = session.scalar(select(SourceRecord).where(
        SourceRecord.id == record_id,
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
    ))
    if record is None or record.privacy_level != "NORMAL":
        return None
    excerpt = " ".join((record.current_text or "").split())[:48]
    budget_text = None
    try:
        policy = BudgetService(session).active_policy_for_identity(
            owner_id, provider=grant.provider, model=grant.model
        )
        usage = policy.usage
        if usage is not None:
            remaining = max(
                0, policy.max_total_calls - usage.reserved_calls - usage.consumed_calls
            )
            budget_text = (
                f"本批 {grant.record_count} 次调用；策略剩余可用 {remaining} 次"
                f"（总上限 {policy.max_total_calls} 次）"
            )
    except BudgetError:
        budget_text = "预算策略暂不可用"
    external_approval = None
    if grant.external_approval_id is not None:
        external_approval = session.get(ExternalSendApproval, grant.external_approval_id)
    style = grant.request_options_json.get("style") if grant.request_options_json else None
    return {
        "grant_id": grant.id,
        "record_id": record_id,
        "action": grant.action,
        "action_label": ACTION_LABELS.get(grant.action, grant.action),
        "style": style,
        "style_label": STYLE_LABELS.get(style, style) if style else "",
        "excerpt": excerpt,
        "record_date": str(record.record_date),
        "provider": grant.provider,
        "model": grant.model,
        "record_count": grant.record_count,
        "excluded_strict_count": grant.excluded_strict_count,
        "budget_text": budget_text,
        "external_approval": external_approval,
        "fingerprint": grant.request_fingerprint,
        "confirm_key": "inline-confirm-" + secrets.token_urlsafe(24),
        "job_key": "inline-review-" + secrets.token_urlsafe(24),
        "back": back,
    }


def _inline_job(session: Session, owner_id: str, job_id: str, record_id: str) -> dict | None:
    if not job_id:
        return None
    try:
        job = JobService(session).get_for_owner(owner_id, job_id)
    except JobError:
        return None
    if job.status == "QUEUED":
        status_label, tone = "排队中", "pending"
    elif job.status in {"RUNNING", "CANCEL_REQUESTED"}:
        status_label, tone = "处理中", "running"
    elif job.status in {"SUCCEEDED", "NEEDS_REVIEW", "PARTIAL_SUCCESS"}:
        status_label, tone = "完成", "done"
    else:
        status_label, tone = "失败", "failed"

    from app.people.models import PersonMention
    from app.styles.models import StyleCandidate
    from app.workflows.models import FactCandidate

    style_count = len(list(session.scalars(select(StyleCandidate.id).where(
        StyleCandidate.job_id == job.id,
        StyleCandidate.owner_id == owner_id,
    )).all()))
    fact_count = len(list(session.scalars(select(FactCandidate.id).where(
        FactCandidate.job_id == job.id,
    )).all()))
    person_count = len(list(session.scalars(select(PersonMention.id).where(
        PersonMention.source_record_id == record_id,
        PersonMention.status == "CANDIDATE",
    )).all())) if record_id else 0
    summary_parts = []
    if job.action == "STYLE_REWRITE":
        summary_parts.append(f"已生成 {style_count} 条风格候选")
    elif job.action == "FACT_EXTRACT":
        summary_parts.append(f"事实候选 {fact_count} 个")
        summary_parts.append(f"待确认人物候选 {person_count} 个")
    return {
        "job_id": job.id,
        "action": job.action,
        "action_label": ACTION_LABELS.get(job.action, job.action),
        "status": job.status,
        "status_label": status_label,
        "tone": tone,
        "summary": "；".join(summary_parts),
        "guidance": JOB_STATUS_GUIDANCE.get(job.status, ""),
        "record_id": record_id,
        "provider": job.provider,
        "model": job.model,
        "review_url": f"/reviews/{record_id}" if record_id and job.action == "FACT_EXTRACT" else "",
    }


def _memory_organize_page(
    request: Request, auth, session: Session, memory_category: str,
    record_date: str, page: str, *,
    preview_grant: str = "", preview_record: str = "",
    inline_job_id: str = "", inline_record: str = "",
    action_error: str = "", style_adopted: str = "",
):
    section = "daily" if memory_category == "DAILY_NOTE" else "recall"
    try:
        parsed_page = _parse_page(page)
        parsed_date = _parse_record_date(record_date)
    except ValueError:
        return _bad_filters(request)
    page_data = list_memory_records(
        session, auth.owner_id, memory_category,
        record_date=parsed_date, page=parsed_page,
    )
    from app.display.query import recall_event_label

    record_ids = [record.id for record in page_data.items]
    style_candidates = _style_candidates_by_record(session, auth.owner_id, record_ids)
    inline_preview = _inline_preview(
        session, auth.owner_id, preview_grant, preview_record, section
    )
    inline_job = _inline_job(session, auth.owner_id, inline_job_id, inline_record)
    return _render(request, f"organize/{section}.html", {
        "csrf_token": auth.csrf_token,
        "page_title": ORGANIZE_SECTIONS[section],
        "active": f"organize_{section}",
        "section": section,
        "section_label": ORGANIZE_SECTIONS[section],
        "memory_category": memory_category,
        "page_data": page_data,
        "record_date": record_date,
        "page": parsed_page,
        "styles": STYLE_LABELS,
        "styles_url": f"/organize/{section}/styles",
        "delete_url": f"/deletions?section={section}",
        "event_label": recall_event_label,
        "style_candidates": style_candidates,
        "inline_preview": inline_preview,
        "inline_job": inline_job,
        "action_error_message": INLINE_ERROR_MESSAGES.get(action_error),
        "style_adopted": style_adopted == "1",
        "model_status": _model_status(request),
    })


@router.get("/daily", response_class=HTMLResponse)
def organize_daily(
    request: Request, record_date: str = "", page: str = "1",
    preview_grant: str = "", preview_record: str = "",
    inline_job: str = "", inline_record: str = "",
    action_error: str = "", style_adopted: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _memory_organize_page(
        request, auth, session, "DAILY_NOTE", record_date, page,
        preview_grant=preview_grant, preview_record=preview_record,
        inline_job_id=inline_job, inline_record=inline_record,
        action_error=action_error, style_adopted=style_adopted,
    )


@router.get("/recall", response_class=HTMLResponse)
def organize_recall(
    request: Request, record_date: str = "", page: str = "1",
    preview_grant: str = "", preview_record: str = "",
    inline_job: str = "", inline_record: str = "",
    action_error: str = "", style_adopted: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _memory_organize_page(
        request, auth, session, "RECALL", record_date, page,
        preview_grant=preview_grant, preview_record=preview_record,
        inline_job_id=inline_job, inline_record=inline_record,
        action_error=action_error, style_adopted=style_adopted,
    )


@router.post("/{section}/prepare")
def organize_prepare_inline(
    request: Request, section: str, record_id: str = Form(default=""),
    action: str = Form(default="FACT_EXTRACT"), style: str = Form(default="BAIMIAO"),
    page: str = Form(default="1"), csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")
    memory_category = _memory_category_for_section(section)
    if memory_category is None:
        return _error(request, 404, "整理板块不存在", "请返回对应的整理板块。")
    if action not in ACTION_LABELS:
        return RedirectResponse(
            _page_url(section, {"page": page, "action_error": "GRANT_INVALID_SELECTION"}) + f"#record-{record_id}",
            status_code=303,
        )
    try:
        record = CaptureService(session).get_owned_record(auth.owner_id, record_id)
        if (
            record.privacy_level != "NORMAL"
            or record.record_kind != "MEMORY"
            or record.memory_category != memory_category
        ):
            session.rollback()
            return RedirectResponse(
                _page_url(section, {"page": page, "action_error": "GRANT_INVALID_SELECTION"}) + f"#record-{record_id}",
                status_code=303,
            )
        options = None
        schema_version = "fact-candidate-v1"
        if action == "STYLE_REWRITE":
            options = {"style": style, "source_type": "ORIGINAL"}
            schema_version = "style-candidate-v1"
        provider, model = gateway_identity(request.app.state.settings)
        from app.grants.local_dev import (
            LocalDevApprovalError,
            LocalDevExternalApprovalService,
        )
        from app.grants.service import GrantError, GrantService

        try:
            if provider != "fake":
                LocalDevExternalApprovalService(session).ensure_for_inline_preview(
                    auth.owner_id, record=record, action=action,
                    provider=provider, model=model,
                    settings=request.app.state.settings,
                )
                session.flush()
            grant = GrantService(session).preview(
                auth.owner_id, action, [record_id],
                provider=provider, model=model,
                schema_version=schema_version, options=options,
            )
            session.commit()
        except (GrantError, LocalDevApprovalError) as exc:
            session.rollback()
            return RedirectResponse(
                _page_url(section, {"page": page, "action_error": exc.code}) + f"#record-{record_id}",
                status_code=303,
            )
    except RecordNotFoundError:
        session.rollback()
        return _error(request, 404, "记录不存在", "记录不存在、已删除或不属于当前用户。")
    return RedirectResponse(
        _page_url(section, {
            "page": page, "preview_grant": grant.id, "preview_record": record_id,
        }) + f"#record-{record_id}",
        status_code=303,
    )


@router.post("/{section}/confirm")
def organize_confirm_inline(
    request: Request, section: str, grant_id: str = Form(default=""),
    fingerprint: str = Form(default=""), confirm_key: str = Form(default=""),
    job_key: str = Form(default=""), record_id: str = Form(default=""),
    page: str = Form(default="1"), csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "页面已过期", "请刷新后重试；尚未创建任务。")
    if _memory_category_for_section(section) is None:
        return _error(request, 404, "整理板块不存在", "请返回对应的整理板块。")
    confirm_key = confirm_key or "inline-confirm-" + secrets.token_urlsafe(24)
    job_key = job_key or "inline-review-" + secrets.token_urlsafe(24)
    from app.grants.models import ExternalSendApproval
    from app.grants.service import GrantError, GrantService

    try:
        grant = GrantService(session).get_for_owner(auth.owner_id, grant_id)
        existing_job = session.scalar(select(AnalysisJob).where(
            AnalysisJob.grant_id == grant.id
        ))
        if existing_job is not None:
            return RedirectResponse(
                _page_url(section, {
                    "page": page, "inline_job": existing_job.id,
                    "inline_record": record_id or grant.input_snapshot_json[0]["record_id"],
                }) + f"#record-{record_id}",
                status_code=303,
            )
        if grant.status == "PREVIEW":
            grant = GrantService(session).confirm(
                auth.owner_id, grant_id, fingerprint, idempotency_key=confirm_key
            )
        elif grant.status != "CONFIRMED":
            raise GrantError("GRANT_STATE_INVALID")
        max_attempts = 2
        if grant.external_approval_id is not None:
            approval = session.get(ExternalSendApproval, grant.external_approval_id)
            if approval is None:
                raise GrantError("EXTERNAL_APPROVAL_REQUIRED")
            max_attempts = min(approval.max_attempts, 2)
        job = JobService(session).create(
            auth.owner_id, grant.id, max_attempts=max_attempts, idempotency_key=job_key
        )
        session.commit()
    except (GrantError, JobError) as exc:
        session.rollback()
        code = getattr(exc, "code", "GRANT_STATE_INVALID")
        if code == "JOB_ALREADY_EXISTS":
            existing_job = session.scalar(select(AnalysisJob).where(
                AnalysisJob.grant_id == grant_id
            ))
            if existing_job is not None:
                return RedirectResponse(
                    _page_url(section, {
                        "page": page, "inline_job": existing_job.id,
                        "inline_record": record_id,
                    }) + f"#record-{record_id}",
                    status_code=303,
                )
        return RedirectResponse(
            _page_url(section, {
                "page": page, "action_error": code,
            }) + f"#record-{record_id}",
            status_code=303,
        )
    actual_record_id = record_id or (
        grant.input_snapshot_json[0]["record_id"] if grant.input_snapshot_json else ""
    )
    return RedirectResponse(
        _page_url(section, {
            "page": page, "inline_job": job.id, "inline_record": actual_record_id,
        }) + f"#record-{actual_record_id}",
        status_code=303,
    )


@router.get("/daily/styles", response_class=HTMLResponse)
def organize_daily_styles(
    request: Request, current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render_candidates(
        request, auth, session, memory_category="DAILY_NOTE", back="daily"
    )


@router.get("/recall/styles", response_class=HTMLResponse)
def organize_recall_styles(
    request: Request, current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render_candidates(
        request, auth, session, memory_category="RECALL", back="recall"
    )
