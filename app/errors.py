from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


def request_id_for(request: Request) -> str:
    return getattr(request.state, "request_id", "req_unknown")


def error_body(
    *,
    code: str,
    message: str,
    request_id: str,
    retryable: bool,
    field_errors: list[dict[str, str]] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id,
            "retryable": retryable,
            "field_errors": field_errors or [],
            "details": details or {},
        }
    }


def wants_html(request: Request) -> bool:
    if request.url.path == "/api" or request.url.path.startswith("/api/"):
        return False
    accept = request.headers.get("accept", "")
    return "text/html" in accept.lower()


def html_error_response(
    request: Request,
    *,
    status_code: int,
    title: str,
    message: str,
) -> HTMLResponse:
    from app.web.templates import create_templates

    return create_templates().TemplateResponse(
        request=request,
        name="error.html",
        context={
            "request": request,
            "status_code": status_code,
            "title": title,
            "message": message,
            "request_id": request_id_for(request),
        },
        status_code=status_code,
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    messages = {
        401: "请先登录",
        403: "没有权限执行该操作",
        404: "请求的资源不存在",
        405: "不支持该请求方法",
    }
    codes = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND"}
    if wants_html(request):
        titles = {401: "需要登录", 403: "无法执行", 404: "页面不存在"}
        return html_error_response(
            request,
            status_code=exc.status_code,
            title=titles.get(exc.status_code, "请求无法完成"),
            message=messages.get(exc.status_code, "请求无法完成"),
        )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(
            code=codes.get(exc.status_code, "HTTP_ERROR"),
            message=messages.get(exc.status_code, "请求无法完成"),
            request_id=request_id_for(request),
            retryable=exc.status_code >= 500,
        ),
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    fields: list[dict[str, str]] = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ()) if part not in {"body", "query", "path"}]
        fields.append(
            {
                "field": ".".join(location) or "request",
                "code": str(error.get("type", "invalid")),
            }
        )
    return JSONResponse(
        status_code=422,
        content=error_body(
            code="VALIDATION_ERROR",
            message="请求参数校验失败",
            request_id=request_id_for(request),
            retryable=False,
            field_errors=fields,
        ),
    )


async def unhandled_exception_handler(request: Request, exc: Exception):
    # 不使用 exc 的字符串消息，避免把路径、SQL、请求内容或秘密返回给用户。
    if wants_html(request):
        return html_error_response(
            request,
            status_code=500,
            title="服务暂时不可用",
            message="服务暂时无法处理该请求，请稍后重试。",
        )
    return JSONResponse(
        status_code=500,
        content=error_body(
            code="INTERNAL_ERROR",
            message="服务暂时无法处理该请求",
            request_id=request_id_for(request),
            retryable=True,
        ),
    )
