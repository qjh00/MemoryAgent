from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from app.web.routes import load_current_session, require_page_session

router = APIRouter()


@router.get("/search")
def search_page(request: Request, q: str = "", current=Depends(load_current_session)):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    # R3：全局搜索入口移除；搜索只在展示板块三个页面内各自提供。
    value = (q or "").strip()
    if len(value) > 200:
        value = ""
    location = "/display/daily" + (f"?{urlencode({'q': value})}" if value else "")
    return RedirectResponse(location, status_code=303)
