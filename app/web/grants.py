from __future__ import annotations

import hmac
import secrets

from sqlalchemy import select
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.identity.dependencies import get_db
from app.model_gateway.runtime import gateway_identity
from app.jobs.models import AnalysisJob
from app.jobs.service import JobError, JobService
from app.web.routes import (
    CSRF_COOKIE,
    CurrentSession,
    _render,
    load_current_session,
    require_page_session,
)
from app.grants.service import GrantError, GrantService

router = APIRouter(prefix="/analysis/grants")


def _valid_csrf(request: Request, auth: CurrentSession, token: str) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    return bool(token and cookie) and hmac.compare_digest(cookie, token) and hmac.compare_digest(
        auth.csrf_token, token
    )


def _active_from_back(back: str) -> str:
    return {
        "daily": "organize_daily",
        "recall": "organize_recall",
        "knowledge": "organize_knowledge",
        "classify": "organize_classify",
    }.get(back, "record_daily")


def _back_url(back: str) -> str:
    if back in {"daily", "recall", "knowledge", "classify"}:
        return f"/organize/{back}"
    return "/organize/daily"


def _error(request: Request, status: int, message: str, grant=None, items=None, back: str = "") -> HTMLResponse:
    return _render(
        request,
        "grants/preview.html",
        {
            "csrf_token": request.cookies.get(CSRF_COOKIE, ""),
            "grant": grant,
            "items": items or [],
            "confirm_key": "web-confirm-" + secrets.token_urlsafe(24),
            "job_key": "web-review-" + secrets.token_urlsafe(24),
            "error": message,
            "actions": _actions(),
            "page_title": "核对整理范围",
            "active": _active_from_back(back),
            "back": back,
            "back_url": _back_url(back),
        },
        status_code=status,
    )


def _actions() -> list[tuple[str, str]]:
    return [
        ("FACT_EXTRACT", "整理事实候选"),
        ("STYLE_REWRITE", "生成风格候选"),
        ("KNOWLEDGE_ORGANIZE", "整理知识建议"),
    ]


def _preview_items(session: Session, owner_id: str, grant) -> list[dict]:
    """Add local-only excerpts for recognition; never persisted in the grant."""
    snapshots = list(grant.input_snapshot_json)
    ids = [item["record_id"] for item in snapshots]
    if not ids:
        return []
    records = session.scalars(
        select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.id.in_(ids),
            SourceRecord.deleted_at.is_(None),
        )
    ).all()
    by_id = {record.id: record for record in records}
    items = []
    for snapshot in snapshots:
        record = by_id.get(snapshot["record_id"])
        excerpt = " ".join(record.current_text.split())[:24] if record else "记录当前不可读取"
        items.append({**snapshot, "excerpt": excerpt, "record_date": record.record_date if record else None})
    return items


def _grant_error_message(code: str) -> str:
    messages = {
        "GRANT_SCOPE_CHANGED": "预览后内容、分类、隐私或版本已变化，请返回重新选择。",
        "GRANT_FINGERPRINT_MISMATCH": "授权信息不匹配，请重新预览。",
        "GRANT_EXPIRED": "授权已过期，请重新预览。",
        "GRANT_STATE_INVALID": "这个授权已处理或正在处理中，请查看任务状态。",
        "GRANT_IDEMPOTENCY_REUSED": "本次操作已用于其他授权，请重新预览。",
        "BUDGET_BLOCKED": "测试预算不足或已到期，未创建任务，也未调用模型。",
        "GRANT_NOT_FOUND": "授权不存在或不属于当前用户。",
        "JOB_ALREADY_EXISTS": "这个授权已经创建过任务，正在为你返回原任务。",
    }
    return messages.get(code, "操作未通过，请重新预览；尚未发起模型调用。")


@router.get("/new", response_class=HTMLResponse)
def new_grant(
    request: Request,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _session = current
    if auth is None:
        raise require_page_session(request, current)
    return _render(
        request,
        "grants/new.html",
        {
            "csrf_token": auth.csrf_token,
            "actions": _actions(),
            "error": None,
            "page_title": "新建整理",
            "active": "record_daily",
        },
    )


@router.post("/preview", response_class=HTMLResponse)
def preview_grant(
    request: Request,
    action: str = Form(default=""),
    record_ids: list[str] | None = Form(default=None),
    style: str = Form(default="BAIMIAO"),
    source_type: str = Form(default="ORIGINAL"),
    back: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效，请刷新后重试。", back=back)

    raw_values = record_ids or []
    ids = [
        value.strip()
        for raw in raw_values
        for value in raw.replace("\r", "\n").replace(",", "\n").split("\n")
        if value.strip()
    ]
    options = None
    schema_version = "synthetic-output-v1"
    if action == "STYLE_REWRITE":
        options = {"style": style, "source_type": source_type}
        schema_version = "style-candidate-v1"
    elif action == "FACT_EXTRACT":
        schema_version = "fact-candidate-v1"
    elif action == "KNOWLEDGE_ORGANIZE":
        from app.schemas.knowledge_suggestion_v2 import KNOWLEDGE_SUGGESTION_SCHEMA_VERSION

        schema_version = KNOWLEDGE_SUGGESTION_SCHEMA_VERSION
    try:
        provider, model = gateway_identity(request.app.state.settings)
        grant = GrantService(session).preview(
            auth.owner_id, action, ids,
            provider=provider, model=model,
            schema_version=schema_version, options=options,
        )
        session.commit()
    except GrantError as exc:
        session.rollback()
        messages = {
            "GRANT_INVALID_SELECTION": "没有可授权的记录，或选择包含无效内容。请明确选择符合动作类型的普通隐私记录。",
            "BUDGET_POLICY_REQUIRED": "尚未配置仅用于合成测试的预算策略，不能创建正式授权。",
        }
        return _error(request, 422, messages.get(exc.code, "预检未通过，请重新选择。"), back=back)
    external_approval = None
    external_policy = None
    if grant.external_approval_id is not None:
        from app.grants.models import ExternalSendApproval

        external_approval = session.get(ExternalSendApproval, grant.external_approval_id)
        if external_approval is None:
            raise GrantError("EXTERNAL_APPROVAL_REQUIRED")
        from app.budget.models import BudgetPolicy

        external_policy = session.get(BudgetPolicy, external_approval.policy_id)
        if external_policy is None:
            raise GrantError("EXTERNAL_APPROVAL_REQUIRED")
    style_pending_count = 0
    if grant.action == "STYLE_REWRITE":
        from app.styles.models import StyleCandidate

        record_ids = [item["record_id"] for item in grant.input_snapshot_json]
        style_pending_count = len(list(session.scalars(select(StyleCandidate.id).where(
            StyleCandidate.owner_id == auth.owner_id,
            StyleCandidate.source_record_id.in_(record_ids),
            StyleCandidate.style == grant.request_options_json.get("style"),
            StyleCandidate.status.in_(["PENDING", "EDITED"]),
        )).all()))
    return _render(
        request,
        "grants/preview.html",
        {
            "csrf_token": auth.csrf_token,
            "grant": grant,
            "external_approval": external_approval,
            "external_policy": external_policy,
            "items": _preview_items(session, auth.owner_id, grant),
            "style_pending_count": style_pending_count,
            "confirm_key": "web-confirm-" + secrets.token_urlsafe(24),
            "job_key": "web-review-" + secrets.token_urlsafe(24),
            "error": None,
            "actions": _actions(),
            "page_title": "核对整理范围",
            "active": _active_from_back(back),
            "back": back,
            "back_url": _back_url(back),
        },
    )


@router.post("/{grant_id}/confirm")
def confirm_grant(
    request: Request,
    grant_id: str,
    fingerprint: str = Form(default=""),
    form_key: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效，请刷新后重试。")
    if not (1 <= len(form_key) <= 200):
        return _error(request, 422, "请填写本次确认的表单键（测试环境用于防重放）。")
    try:
        grant = GrantService(session).confirm(
            auth.owner_id,
            grant_id,
            fingerprint,
            idempotency_key=form_key,
        )
        session.commit()
    except GrantError as exc:
        session.rollback()
        messages = {
            "GRANT_SCOPE_CHANGED": "预览后记录原文、分类、隐私、删除状态或版本已变化，请重新预览。",
            "GRANT_FINGERPRINT_MISMATCH": "授权指纹不匹配，请重新预览。",
            "GRANT_EXPIRED": "授权已过期，请重新预览。",
            "GRANT_STATE_INVALID": "授权状态不允许本次操作，或确认正在处理中。",
            "GRANT_IDEMPOTENCY_REUSED": "该表单键已用于另一次确认，请使用新的表单键。",
            "BUDGET_BLOCKED": "测试预算不足或已到期，未确认授权、未调用模型。",
            "GRANT_NOT_FOUND": "授权不存在或不属于当前用户。",
        }
        return _error(request, 409, messages.get(exc.code, "确认未通过，请重新预览。"))
    return RedirectResponse(f"/analysis/grants/{grant.id}", status_code=303)


@router.post("/{grant_id}/review")
def review_grant_and_create_job(
    request: Request,
    grant_id: str,
    fingerprint: str = Form(default=""),
    confirm_key: str = Form(default=""),
    job_key: str = Form(default=""),
    back: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    """Confirm budget and queue one job atomically; keys are generated by Web."""
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "页面已过期，请刷新后重试；尚未创建任务。")
    if len(confirm_key) > 200 or len(job_key) > 200:
        return _error(request, 422, "页面表单无效，请返回重新预览；尚未创建任务。")
    confirm_key = confirm_key or "web-confirm-" + secrets.token_urlsafe(24)
    job_key = job_key or "web-review-" + secrets.token_urlsafe(24)
    try:
        grant = GrantService(session).get_for_owner(auth.owner_id, grant_id)
        existing_job = session.scalar(select(AnalysisJob).where(AnalysisJob.grant_id == grant.id))
        if existing_job is not None:
            suffix = f"?back={back}" if back in {"daily", "recall", "knowledge", "classify"} else ""
            return RedirectResponse(f"/analysis/jobs/{existing_job.id}{suffix}", status_code=303)
        if grant.status == "PREVIEW":
            grant = GrantService(session).confirm(
                auth.owner_id, grant_id, fingerprint, idempotency_key=confirm_key
            )
        elif grant.status != "CONFIRMED":
            raise GrantError("GRANT_STATE_INVALID")
        max_attempts = 2
        if grant.external_approval_id is not None:
            from app.grants.models import ExternalSendApproval

            approval = session.get(ExternalSendApproval, grant.external_approval_id)
            if approval is None:
                raise GrantError("EXTERNAL_APPROVAL_REQUIRED")
            max_attempts = approval.max_attempts
        job = JobService(session).create(
            auth.owner_id, grant.id, max_attempts=max_attempts, idempotency_key=job_key
        )
        session.commit()
    except (GrantError, JobError) as exc:
        session.rollback()
        code = getattr(exc, "code", "GRANT_STATE_INVALID")
        if code == "JOB_ALREADY_EXISTS":
            existing_job = session.scalar(select(AnalysisJob).where(AnalysisJob.grant_id == grant_id))
            if existing_job is not None:
                suffix = f"?back={back}" if back in {"daily", "recall", "knowledge", "classify"} else ""
                return RedirectResponse(f"/analysis/jobs/{existing_job.id}{suffix}", status_code=303)
        try:
            grant = GrantService(session).get_for_owner(auth.owner_id, grant_id)
        except GrantError:
            grant = None
        # 失败后不读取当前正文：它可能已变化、转为 STRICT 或被删除。
        # 技术详情仍使用原授权快照，不展示变化后的摘要或日期。
        return _error(request, 409, _grant_error_message(code), grant=grant, items=[], back=back)
    suffix = f"?back={back}" if back in {"daily", "recall", "knowledge", "classify"} else ""
    return RedirectResponse(f"/analysis/jobs/{job.id}{suffix}", status_code=303)


@router.get("/{grant_id}", response_class=HTMLResponse)
def grant_detail(
    request: Request,
    grant_id: str,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, session = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        grant = GrantService(session).get_for_owner(auth.owner_id, grant_id)
    except GrantError:
        return _render(
            request,
            "error.html",
            {
                "status_code": 404,
                "title": "未找到授权",
                "message": "授权不存在或不属于当前用户。",
                "request_id": getattr(request.state, "request_id", ""),
            },
            status_code=404,
        )
    from app.jobs.models import AnalysisJob

    existing_job = session.scalar(
        select(AnalysisJob).where(AnalysisJob.grant_id == grant.id)
    )
    return _render(
        request,
        "grants/detail.html",
        {
            "csrf_token": auth.csrf_token,
            "grant": grant,
            "error": None,
            "existing_job": existing_job,
            "confirm_key": "web-confirm-" + secrets.token_urlsafe(24),
            "job_key": "web-review-" + secrets.token_urlsafe(24),
            "page_title": "授权与任务",
            "active": "record_daily",
        },
    )
