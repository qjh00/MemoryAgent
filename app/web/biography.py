"""R2-D: 传记长文 Web 路由。

4 个页面 + 2 个 POST action：
  GET  /biography              — 传记列表（+ 状态过滤）
  GET  /biography/new          — 选档案页面
  POST /biography/generate     — 触发生成（调 Workflow → 落 DRAFT → 跳转 review）
  GET  /biography/{bio_id}/review — 审核页
  POST /biography/{bio_id}/confirm — 确认保存（DRAFT → CONFIRMED）
  POST /biography/{bio_id}/reject  — 驳回（DRAFT → REJECTED）
"""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.biography.models import Biography
from app.biography.service import BiographyError, BiographyService
from app.biography.workflow import BiographyWorkflow
from app.identity.dependencies import get_db
from app.model_gateway.calls import ModelCallService
from app.prompts.registry import PromptRegistry
from app.review.models import CurrentArchive
from app.web.grants import _valid_csrf
from app.web.routes import (
    _render,
    CurrentSession,
    load_current_session,
    require_page_session,
)

router = APIRouter(prefix="/biography")
life_router = APIRouter(prefix="/life")


# ============================================================
# 工具函数
# ============================================================


def _workflow_and_service(request: Request, session: Session) -> BiographyService:
    """从 app.state 取 PromptRegistry + Gateway，构造 Workflow + Service。

    gateway 初始化逻辑与 CLI/main lifespan 保持一致；T24 已修复。
    """
    registry: PromptRegistry = request.app.state.prompt_registry
    gateway = request.app.state.model_gateway
    model_calls = ModelCallService(gateway=gateway)
    wf = BiographyWorkflow(session, registry, model_calls)
    return BiographyService(session, wf)


def _error(request: Request, status: int, title: str, message: str) -> HTMLResponse:
    return _render(
        request,
        "error.html",
        {
            "status_code": status,
            "title": title,
            "message": message,
            "request_id": getattr(request.state, "request_id", ""),
        },
        status_code=status,
    )


def _not_found(request: Request) -> HTMLResponse:
    return _error(
        request,
        404,
        "未找到该传记草稿",
        "传记不存在、不属于当前用户，或已被删除。",
    )


def _fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.strftime("%Y-%m-%d %H:%M")


# ============================================================
# GET  /biography  — 列表
# ============================================================


@router.get("", response_class=HTMLResponse)
def list_biographies_legacy(
    request: Request, status: str | None = None,
    current=Depends(load_current_session),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    suffix = f"?status={status}" if status else ""
    return RedirectResponse(f"/life/biography{suffix}", status_code=303)


@life_router.get("/biography", response_class=HTMLResponse)
def list_biographies(
    request: Request,
    status: str | None = None,
    year: str = "",
    date_from: str = "",
    date_to: str = "",
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    from datetime import date

    from app.biography.timeline import build_year_timeline

    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)

    parsed_year = None
    if year:
        if len(year) != 4 or not year.isdigit():
            return _error(request, 400, "年份格式不正确", "年份必须是 4 位数字，例如 2024。")
        parsed_year = int(year)
    parsed_from = None
    parsed_to = None
    try:
        if date_from:
            parsed_from = date.fromisoformat(date_from)
            if parsed_from.isoformat() != date_from:
                raise ValueError
        if date_to:
            parsed_to = date.fromisoformat(date_to)
            if parsed_to.isoformat() != date_to:
                raise ValueError
    except ValueError:
        return _error(request, 400, "日期格式不正确", "日期格式需为 YYYY-MM-DD，例如 2024-05-01。")
    if parsed_from and parsed_to and parsed_from > parsed_to:
        return _error(request, 400, "日期范围无效", "起始日期不能晚于结束日期。")

    bios = list(
        session.scalars(
            select(Biography).where(Biography.owner_id == auth.owner_id)
        ).all()
    )
    bios.sort(
        key=lambda b: (b.confirmed_at or b.created_at),
        reverse=True,
    )
    if status:
        bios = [b for b in bios if b.status == status]
    timeline = build_year_timeline(
        session, auth.owner_id,
        date_from=parsed_from, date_to=parsed_to, year=parsed_year,
    )
    return _render(
        request,
        "biography/list.html",
        {
            "csrf_token": auth.csrf_token,
            "active": "life_biography",
            "page_title": "人生传记",
            "bios": bios,
            "current_filter": status,
            "fmt_dt": _fmt_dt,
            "timeline": timeline,
            "filter_year": year,
            "filter_date_from": date_from,
            "filter_date_to": date_to,
        },
    )


# ============================================================
# GET  /biography/new  — 选档案
# ============================================================


@router.get("/new", response_class=HTMLResponse)
def new_biography(
    request: Request,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)

    archives = list(
        session.scalars(
            select(CurrentArchive)
            .where(CurrentArchive.owner_id == auth.owner_id)
            .order_by(CurrentArchive.confirmed_at.desc())
        ).all()
    )

    return _render(
        request,
        "biography/new.html",
        {
            "csrf_token": auth.csrf_token,
            "active": "biography",
            "page_title": "新建传记草稿",
            "archives": archives,
        },
    )


# ============================================================
# POST /biography/generate
# ============================================================


@router.post("/generate")
def generate_biography(
    request: Request,
    stage_name: str = Form(...),
    archive_ids: list[str] = Form(default=[]),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试；尚未触发生成。")

    stage_name = stage_name.strip()
    if not stage_name:
        return _error(request, 422, "阶段名称不能为空", '请填写人生阶段名称，如 "大学四年"。')
    if len(stage_name) > 100:
        return _error(request, 422, "阶段名称过长", "阶段名称不超过 100 个字符。")
    if not archive_ids:
        return _error(request, 422, "未选择档案", "至少选择两条已确认档案作为传记素材。")
    if len(archive_ids) < 2:
        return _error(
            request, 422, "档案数量不足", "传记至少需要 2 条档案作为素材。"
        )
    if len(archive_ids) > 50:
        return _error(
            request, 422, "档案数量过多", "传记最多选择 50 条档案。"
        )

    svc = _workflow_and_service(request, session)
    try:
        bio, _result = svc.generate_biography(
            auth.owner_id, archive_ids, stage_name
        )
        session.commit()
    except BiographyError as exc:
        session.rollback()
        if exc.code.startswith("BIOGRAPHY_SECURITY_BLOCKED"):
            return _error(
                request,
                403,
                "无权使用所选档案",
                "所选档案不属于当前用户，或部分档案不存在。",
            )
        if exc.code.startswith("BIOGRAPHY_BUDGET_BLOCKED"):
            return _error(
                request,
                402,
                "额度不足",
                "AI 分析额度不足，先到预算页补充授权后再试。",
            )
        if exc.code.startswith("BIOGRAPHY_GENERATE_FAILED"):
            return _error(
                request,
                502,
                "AI 生成失败",
                f"传记草稿未能生成：{exc.code}。可以稍后重试，或先检查网络和模型授权。",
            )
        if "UNIQUE" in str(exc.code) or "ALREADY_EXISTS" in str(exc.code):
            session.rollback()
            # 重查现有，跳转到 review
            existing = session.scalar(
                select(Biography).where(
                    Biography.owner_id == auth.owner_id,
                    Biography.stage_name == stage_name,
                )
            )
            if existing is not None:
                return RedirectResponse(
                    f"/biography/{existing.id}/review", status_code=303
                )
        raise
    except Exception:
        session.rollback()
        # 最可能是 UNIQUE 冲突（IntegrityError）
        existing = session.scalar(
            select(Biography).where(
                Biography.owner_id == auth.owner_id,
                Biography.stage_name == stage_name,
            )
        )
        if existing is not None:
            return RedirectResponse(
                f"/biography/{existing.id}/review", status_code=303
            )
        raise

    return RedirectResponse(f"/biography/{bio.id}/review", status_code=303)


# ============================================================
# GET  /biography/{bio_id}/review  — 审核页
# ============================================================


@router.get("/{bio_id}/review", response_class=HTMLResponse)
def review_biography(
    bio_id: str,
    request: Request,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)

    svc = _workflow_and_service(request, session)
    try:
        bio = svc.get_biography(auth.owner_id, bio_id)
    except BiographyError:
        session.rollback()
        return _not_found(request)

    # 解析 archive_ids → 查档案详情供展示
    archive_id_list = json.loads(bio.archive_ids)
    archives = list(
        session.scalars(
            select(CurrentArchive).where(CurrentArchive.id.in_(archive_id_list))
        ).all()
    )
    id_order = {aid: i for i, aid in enumerate(archive_id_list)}
    archives.sort(key=lambda a: id_order.get(a.id, 9999))

    return _render(
        request,
        "biography/review.html",
        {
            "csrf_token": auth.csrf_token,
            "active": "biography",
            "page_title": f"审核：{bio.stage_name}",
            "bio": bio,
            "archives": archives,
            "fmt_dt": _fmt_dt,
        },
    )


# ============================================================
# POST /biography/{bio_id}/confirm
# ============================================================


@router.post("/{bio_id}/confirm")
def confirm_biography(
    bio_id: str,
    request: Request,
    review_notes: str | None = Form(default=None),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")

    svc = _workflow_and_service(request, session)
    try:
        svc.confirm_biography(
            auth.owner_id, bio_id, review_notes=review_notes or None
        )
        session.commit()
    except BiographyError as exc:
        session.rollback()
        if exc.code == "BIOGRAPHY_NOT_FOUND":
            return _not_found(request)
        if exc.code.startswith("BIOGRAPHY_INVALID_STATE"):
            return _error(
                request,
                409,
                "状态不允许确认",
                f"当前传记状态无法确认：{exc.code}。可能已被处理。",
            )
        raise

    return RedirectResponse(f"/biography/{bio_id}/review", status_code=303)


# ============================================================
# POST /biography/{bio_id}/reject
# ============================================================


@router.post("/{bio_id}/reject")
def reject_biography(
    bio_id: str,
    request: Request,
    review_notes: str = Form(...),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")

    if not review_notes or not review_notes.strip():
        return _error(request, 422, "驳回必须附理由", "请填写驳回理由，帮助后续改进。")

    svc = _workflow_and_service(request, session)
    try:
        svc.reject_biography(auth.owner_id, bio_id, review_notes.strip())
        session.commit()
    except BiographyError as exc:
        session.rollback()
        if exc.code == "BIOGRAPHY_NOT_FOUND":
            return _not_found(request)
        if exc.code.startswith("BIOGRAPHY_INVALID_STATE"):
            return _error(
                request,
                409,
                "状态不允许驳回",
                f"当前传记状态无法驳回：{exc.code}。可能已被处理。",
            )
        raise

    return RedirectResponse(f"/biography/{bio_id}/review", status_code=303)


# ============================================================
# POST /biography/{bio_id}/save  — DRAFT 编辑保存
# ============================================================


@router.post("/{bio_id}/save")
def save_biography(
    bio_id: str,
    request: Request,
    markdown: str = Form(...),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, 403, "表单已失效", "请刷新后重试。")

    svc = _workflow_and_service(request, session)
    try:
        svc.update_markdown(auth.owner_id, bio_id, markdown)
        session.commit()
    except BiographyError as exc:
        session.rollback()
        if exc.code == "BIOGRAPHY_NOT_FOUND":
            return _not_found(request)
        if exc.code.startswith("BIOGRAPHY_INVALID_STATE"):
            return _error(
                request,
                409,
                "终稿不允许编辑",
                f"已确认或已驳回的传记不能再编辑：{exc.code}。",
            )
        if exc.code == "BIOGRAPHY_EMPTY_MARKDOWN":
            return _error(request, 422, "正文不能为空", "请输入至少一个字符。")
        if exc.code == "BIOGRAPHY_MARKDOWN_TOO_LONG":
            return _error(request, 422, "正文过长", "长文不超过 10 万字符。")
        raise

    return RedirectResponse(f"/biography/{bio_id}/review", status_code=303)


# ============================================================
# GET  /biography/export  — 导出所有已确认传记
# ============================================================


@router.get("/export", response_class=HTMLResponse)
def export_biographies(
    request: Request,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    """轻量导出：把用户全部 CONFIRMED 传记打包成一个 ZIP（JSON + 每份 .md）。"""
    import io
    import zipfile
    from datetime import datetime as dt

    from starlette.responses import StreamingResponse

    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)

    bios = list(
        session.scalars(
            select(Biography).where(
                Biography.owner_id == auth.owner_id,
                Biography.status == "CONFIRMED",
            ).order_by(Biography.confirmed_at.desc())
        ).all()
    )

    if not bios:
        return _error(
            request, 404, "没有可导出的传记",
            "当前没有已确认的传记。先生成并确认一份再试。",
        )

    payload = {
        "exported_at": dt.utcnow().isoformat() + "Z",
        "count": len(bios),
        "biographies": [
            {
                "stage_name": b.stage_name,
                "confirmed_at": b.confirmed_at.isoformat() if b.confirmed_at else None,
                "markdown": b.markdown,
                "archive_ids": json.loads(b.archive_ids),
            }
            for b in bios
        ],
    }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "x", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "biographies.json",
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        for b in bios:
            safe_name = b.stage_name.replace("/", "_") + ".md"
            zf.writestr(safe_name, b.markdown)
    buffer.seek(0)

    filename = f"biography-export-{dt.utcnow().strftime('%Y%m%d')}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
