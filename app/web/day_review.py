from __future__ import annotations

from urllib.parse import urlencode, quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.day.selection import DaySelectionError, DaySelectionService, SelectionChoice
from app.identity.dependencies import get_db
from app.review.service import ReviewError
from app.web.grants import _valid_csrf
from app.web.routes import _render, load_current_session, require_page_session
from app.web.safe_display import safe_error_code

router = APIRouter(prefix="/days")

# 仅做浏览器离开提醒；不自动保存、不代替服务端版本校验。
DAY_REVIEW_SCRIPT = """
(() => {
  let dirty = false;
  document.querySelectorAll('.day-choice-form textarea').forEach((field) => {
    field.addEventListener('input', () => { dirty = true; });
  });
  document.querySelectorAll('form').forEach((form) => {
    form.addEventListener('submit', () => { dirty = false; });
  });
  window.addEventListener('beforeunload', (event) => {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = '';
  });
})();
"""


def _denied(
    request: Request, status: int, title: str, message: str,
    detail_url: str | None = None,
):
    return _render(request, "error.html", {
        "status_code": status, "title": title, "message": message,
        "detail_url": detail_url,
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _compare_url(record_day: str, **params) -> str:
    values = {key: value for key, value in params.items() if value is not None}
    base = f"/days/{quote(record_day, safe='')}/compare"
    return f"{base}?{urlencode(values)}" if values else base


def _notice_text(
    notice: str | None, progress: dict, *, advanced: bool = False
) -> str | None:
    if notice == "done":
        return (
            "本轮已没有下一条待处理记录。当前进度："
            f"已确认 {progress['confirmed']} 条、稍后 {progress['later']} 条、"
            f"已拒绝 {progress['rejected']} 条。可返回首条或当天概览继续查看。"
        )
    if notice == "no-pending":
        return (
            "已无待处理记录；“稍后”只表示你主动暂缓，并没有被自动确认或拒绝。"
            f"当前已确认 {progress['confirmed']} 条、稍后 {progress['later']} 条、"
            f"已拒绝 {progress['rejected']} 条。可返回首条或当天概览。"
        )
    if notice == "confirm":
        return "当前记录已确认保留。" + ("已前往下一条；" if advanced else "") + "其他记录没有被批量确认。"
    if notice == "later":
        return "当前记录已标记为稍后。" + ("已前往下一条；" if advanced else "") + "其他记录的状态没有改变。"
    if notice == "reject":
        return "当前 AI 草稿已丢弃。" + ("已前往下一条；" if advanced else "") + "原话和其他记录保持不变。"
    return None


@router.get("/{record_day}/compare", response_class=HTMLResponse)
def compare_day(
    request: Request, record_day: str,
    record: str | None = None, help: str | None = None, calm: str | None = None,
    notice: str | None = None, processed: str | None = None, advanced: str | None = None,
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if len(record_day) != 10:
        return _denied(request, 400, "日期格式不正确", "请使用 YYYY-MM-DD（年-月-日）。")
    service = DaySelectionService(session)
    all_ids = service.record_ids_for_day(auth.owner_id, record_day)
    if record is not None and record not in all_ids:
        return _denied(
            request, 404, "未找到这条记录",
            "记录不存在、已删除、不属于当前用户，或不属于这一天。请返回当天比较页重新选择。",
            _compare_url(record_day),
        )

    rows = service.workspace_rows(auth.owner_id, record_day)
    # 打开比较页只初始化“待审核草稿”，不确认、不写 CurrentArchive。
    for row in rows:
        if row["draft"] is None:
            try:
                service._review_with_draft(auth.owner_id, row["record"].id)
            except ReviewError as exc:
                if exc.code != "REVIEW_NO_CANDIDATES":
                    raise
    session.commit()
    rows = service.workspace_rows(auth.owner_id, record_day)
    progress = service.review_progress(rows)
    pending_ids = [row["record"].id for row in rows if service.is_pending(row)]

    if record is not None:
        focus_id = record
    elif pending_ids:
        focus_id = pending_ids[0]
    elif all_ids:
        # 没有待处理项时优先回到第一条可查看记录；无候选记录仍可通过上一条/下一条访问。
        focus_id = all_ids[0]
    else:
        focus_id = None

    focus_index = all_ids.index(focus_id) if focus_id in all_ids else -1
    previous_id = all_ids[focus_index - 1] if focus_index > 0 else None
    next_id = all_ids[focus_index + 1] if 0 <= focus_index < len(all_ids) - 1 else None
    calm_selected = calm == "1"
    help_open = help == "1"
    focus_params = {"record": focus_id, "calm": "1" if calm_selected else None}
    return_url = _compare_url(record_day, **focus_params)
    help_url = _compare_url(
        record_day, **focus_params, help="1",
    )
    calm_url = _compare_url(
        record_day, record=focus_id, calm="1", help="1" if help_open else None
    )
    restore_styles_url = _compare_url(
        record_day, record=focus_id, help="1" if help_open else None
    )
    previous_url = _compare_url(
        record_day, record=previous_id, calm="1" if calm_selected else None,
    ) if previous_id else None
    next_url = _compare_url(
        record_day, record=next_id, calm="1" if calm_selected else None,
    ) if next_id else None

    visible_rows = [row for row in rows if row["record"].id == focus_id]
    if calm_selected:
        for row in visible_rows:
            row["candidates"] = [
                candidate for candidate in row["candidates"]
                if candidate.style not in {"YOUMO", "SHIYI", "SHENCHEN"}
            ]

    return _render(request, "days/compare.html", {
        "page_title": "逐日整理",
        "csrf_token": auth.csrf_token,
        "day": record_day,
        "rows": visible_rows,
        "progress": progress,
        "pending_count": len(pending_ids),
        "focus_id": focus_id,
        "focus_position": focus_index + 1 if focus_index >= 0 else 0,
        "previous_url": previous_url,
        "next_url": next_url,
        "return_url": return_url,
        "help_url": help_url,
        "calm_url": calm_url,
        "restore_styles_url": restore_styles_url,
        "help_open": help_open,
        "calm_selected": calm_selected,
        "notice_text": _notice_text(notice, progress),
        "processed_notice": (
            _notice_text(processed, progress, advanced=advanced == "1")
            if notice is None else None
        ),
        "completion": notice in {"done", "no-pending"} or not pending_ids,
        "script_url": f"/days/{quote(record_day, safe='')}/review.js",
    })


@router.get("/{record_day}/review.js")
def day_review_script_for_day(record_day: str):
    # 与日期无关；保留同日 URL 形态，避免与 /days/{day} 详情路由冲突。
    return Response(DAY_REVIEW_SCRIPT, media_type="text/javascript; charset=utf-8")


@router.post("/{record_day}/select")
def select_day_version(
    request: Request, record_day: str, action: str = Form(...),
    record_id: str = Form(...), text: str = Form(default=""),
    version: int = Form(...), confirm_key: str = Form(...),
    candidate_id: str | None = Form(default=None),
    acknowledge_overwrite: str | None = Form(default=None),
    acknowledge_replace: str | None = Form(default=None),
    preserve_unknown: str | None = Form(default=None),
    navigate: str | None = Form(default=None),
    calm: str | None = Form(default=None),
    csrf_token: str = Form(default=""), current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    calm_selected = calm == "1"
    detail_url = _compare_url(
        record_day, record=record_id, calm="1" if calm_selected else None,
    )
    if not _valid_csrf(request, auth, csrf_token):
        return _denied(
            request, 403, "表单已失效",
            "请刷新当前记录页面后重试。本次没有保存，也不会跳到下一条；其他记录未被处理。",
            detail_url,
        )
    service = DaySelectionService(session)
    if record_id not in service.record_ids_for_day(auth.owner_id, record_day):
        return _denied(
            request, 404, "未找到这一天的记录",
            "record_id 不存在、已删除、不属于当前用户，或不属于 URL 中的记录日。本次没有保存或跳到下一条。",
            _compare_url(record_day),
        )
    try:
        if action == "confirm":
            service.confirm_choice(auth.owner_id, SelectionChoice(
                record_id=record_id, text=text, draft_version=version,
                confirm_key=confirm_key, candidate_id=candidate_id or None,
                acknowledge_overwrite=acknowledge_overwrite == "yes",
                acknowledge_replace=acknowledge_replace == "yes",
                preserve_unknown=preserve_unknown == "yes",
                pause_expressive=calm_selected,
            ))
        elif action == "later":
            service.later(auth.owner_id, record_id, text, version)
        elif action == "reject":
            service.reject(auth.owner_id, record_id, text, version)
        elif action == "discard-style" and candidate_id:
            service.discard_style(auth.owner_id, candidate_id, record_id)
        else:
            raise DaySelectionError("DAY_ACTION_INVALID")
        session.commit()
    except (DaySelectionError, ReviewError) as exc:
        session.rollback()
        raw_code = getattr(exc, "code", "")
        code = safe_error_code(raw_code)
        status = 404 if isinstance(raw_code, str) and "NOT_FOUND" in raw_code else 409
        if raw_code == "STYLE_REPLACE_ACK_REQUIRED" and candidate_id and action == "confirm":
            return _render(request, "days/select_error.html", {
                "csrf_token": auth.csrf_token,
                "day": record_day,
                "record_id": record_id,
                "version": version,
                "confirm_key": confirm_key,
                "candidate_id": candidate_id,
                "text": text,
                "calm": "1" if calm_selected else None,
                "navigate": navigate,
                "acknowledge_overwrite": acknowledge_overwrite,
                "preserve_unknown": preserve_unknown,
                "error_code": code,
                "detail_url": detail_url,
            }, status_code=status)
        return _denied(
            request, status, "本次选择未保存",
            f"原因代码：{code}。请返回当前记录，核对版本、未知项和覆盖提示后重试；"
            "本次没有跳到下一条，其他日期与其他记录未被批量处理。",
            detail_url,
        )

    navigate = navigate or request.query_params.get("navigate")
    if navigate != "next":
        return RedirectResponse(_compare_url(
            record_day, record=record_id, processed=action,
            calm="1" if calm_selected else None,
        ), status_code=303)

    rows = service.workspace_rows(auth.owner_id, record_day)
    ordered_ids = [row["record"].id for row in rows]
    pending_ids = [row["record"].id for row in rows if service.is_pending(row)]
    next_id = None
    if record_id in ordered_ids:
        current_index = ordered_ids.index(record_id)
        after = [item for item in ordered_ids[current_index + 1:] if item in pending_ids]
        before = [item for item in ordered_ids[:current_index] if item in pending_ids]
        if after:
            next_id = after[0]
        elif before:
            next_id = before[0]

    if next_id is not None:
        location = _compare_url(
            record_day, record=next_id, processed=action, advanced="1",
            calm="1" if calm_selected else None,
        )
    else:
        progress = service.review_progress(rows)
        notice = "no-pending" if action == "later" else "done"
        location = _compare_url(
            record_day, notice=notice, calm="1" if calm_selected else None,
        )
    return RedirectResponse(location, status_code=303)
