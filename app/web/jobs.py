from __future__ import annotations

import hmac

from sqlalchemy import select
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.identity.dependencies import get_db
from app.jobs.service import JobError, JobService
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code

router = APIRouter(prefix="/analysis/jobs")
ORIGINAL_PREVIEW_LIMIT = 320


def _load_original_previews(session: Session, owner_id: str, job) -> dict[str, dict]:
    """Load current, owned, non-deleted text without pretending it is a snapshot."""
    record_ids = list(dict.fromkeys(item.source_record_id for item in job.items))
    if not record_ids:
        return {}
    records = session.scalars(select(SourceRecord).where(
        SourceRecord.owner_id == owner_id,
        SourceRecord.id.in_(record_ids),
        SourceRecord.deleted_at.is_(None),
    )).all()
    by_id = {record.id: record for record in records}
    previews = {}
    for item in job.items:
        record = by_id.get(item.source_record_id)
        if record is None:
            previews[item.id] = {"available": False, "can_review": False}
            continue
        changed = (
            record.content_version != item.input_content_version
            or record.content_hash != item.input_content_hash
        )
        text = record.current_text
        truncated = len(text) > ORIGINAL_PREVIEW_LIMIT
        previews[item.id] = {
            "available": True,
            "can_review": True,
            "text": text[:ORIGINAL_PREVIEW_LIMIT] + ("…" if truncated else ""),
            "truncated": truncated,
            "changed": changed,
        }
    return previews


def _not_found(request: Request):
    return _render(
        request, "error.html",
        {
            "status_code": 404,
            "title": "未找到任务",
            "message": "任务不存在或不属于当前用户。",
            "request_id": getattr(request.state, "request_id", ""),
        },
        status_code=404,
    )


@router.post("")
def create_job(
    request: Request,
    grant_id: str = Form(default=""),
    max_attempts: int = Form(default=2),
    form_key: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(request, "error.html", {
            "status_code": 403, "title": "表单已失效", "message": "请刷新后重试。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=403)
    try:
        job = JobService(session).create(
            auth.owner_id, grant_id, max_attempts=max_attempts, idempotency_key=form_key
        )
        session.commit()
    except JobError as exc:
        session.rollback()
        if exc.code == "JOB_GRANT_NOT_FOUND":
            return _not_found(request)
        return _render(request, "error.html", {
            "status_code": 409, "title": "任务未创建",
            "message": f"任务创建未通过：{safe_error_code(exc.code)}。请返回授权页重新核对；不会发起模型调用。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=409)
    return RedirectResponse(f"/analysis/jobs/{job.id}", status_code=303)


def _active_from_back(back: str) -> str:
    return {
        "daily": "organize_daily",
        "recall": "organize_recall",
        "knowledge": "organize_knowledge",
        "classify": "organize_classify",
    }.get(back, "record_daily")


@router.get("/{job_id}", response_class=HTMLResponse)
def job_detail(
    request: Request, job_id: str, back: str = "",
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    try:
        job = JobService(session).get_for_owner(auth.owner_id, job_id)
    except JobError:
        return _not_found(request)
    calls = sorted(
        (call for item in job.items for call in getattr(item, "calls", [])),
        key=lambda call: (call.item_id, call.attempt_no),
    )
    budget_summary = None
    from app.grants.models import ModelGrant

    policy_id = session.scalar(
        select(ModelGrant.budget_policy_id).where(ModelGrant.id == job.grant_id)
    )
    if policy_id:
        from app.budget.service import BudgetError, BudgetService

        try:
            budget_summary = BudgetService(session).policy_usage_summary(policy_id)
        except BudgetError:
            budget_summary = None
    style_candidates = []
    if job.action == "STYLE_REWRITE":
        from app.styles.models import StyleCandidate

        style_candidates = list(session.scalars(select(StyleCandidate).where(
            StyleCandidate.job_id == job.id,
            StyleCandidate.owner_id == auth.owner_id,
        )).all())
    original_previews = _load_original_previews(session, auth.owner_id, job)
    reviewable_candidate_items = [
        item for item in job.items
        if item.status == "SUCCEEDED"
        and item.error_code != "UNRESOLVED_ONLY"
        and original_previews[item.id]["can_review"]
    ]
    reviewable_unresolved_items = [
        item for item in job.items
        if item.error_code == "UNRESOLVED_ONLY"
        and original_previews[item.id]["can_review"]
    ]
    model_mismatch_items = [
        item for item in job.items if item.error_code == "GRANT_MODEL_MISMATCH"
    ]
    return _render(request, "jobs/detail.html", {
        "csrf_token": auth.csrf_token, "job": job, "calls": calls, "error": None,
        "budget_summary": budget_summary,
        "style_candidates": style_candidates,
        "original_previews": original_previews,
        "reviewable_candidate_items": reviewable_candidate_items,
        "reviewable_unresolved_items": reviewable_unresolved_items,
        "model_mismatch_items": model_mismatch_items,
        "page_title": "处理任务", "active": _active_from_back(back),
    })


@router.post("/{job_id}/cancel")
def cancel_job(
    request: Request, job_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _render(request, "error.html", {
            "status_code": 403, "title": "表单已失效", "message": "请刷新后重试。",
            "request_id": getattr(request.state, "request_id", ""),
        }, status_code=403)
    try:
        JobService(session).request_cancel(auth.owner_id, job_id)
        session.commit()
    except JobError as exc:
        session.rollback()
        if exc.code == "JOB_NOT_FOUND":
            return _not_found(request)
        raise
    return RedirectResponse(f"/analysis/jobs/{job_id}", status_code=303)
