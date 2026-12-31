from __future__ import annotations

import mimetypes
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, TextIO

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.health import router as health_router
from app.config import Settings
from app.errors import (
    error_body,
    http_exception_handler,
    request_id_for,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.identity.dependencies import initialize_runtime
from app.identity.passwords import PasswordHasher
from app.web.access_logging import install_path_only_uvicorn_access_logging
from app.web.grants import router as grants_router
from app.web.jobs import router as jobs_router
from app.web.archives import router as archives_router
from app.web.days import router as days_router
from app.web.day_review import router as day_review_router
from app.web.deletions import router as deletions_router
from app.web.exports import router as exports_router
from app.web.library import router as library_router
from app.web.people import life_router as life_people_router
from app.web.people import router as people_router
from app.web.knowledge import organize_router as organize_knowledge_router
from app.web.knowledge import router as knowledge_router
from app.web.organize import router as organize_router
from app.web.display import router as display_router
from app.web.manage import router as manage_router
from app.web.biography import life_router as life_biography_router
from app.web.records import router as records_router
from app.web.reviews import router as reviews_router
from app.web.routes import (
    WebAuthenticationRequired,
    WebSessionLocked,
    router as web_router,
)
from app.web.search import router as search_router
from app.web.styles import router as styles_router
from app.web.biography import router as biography_router
from app.logging import (
    JsonAccessLogger,
    is_valid_request_id,
    new_request_id,
    route_path_for_logging,
)


mimetypes.add_type("text/javascript", ".js")
install_path_only_uvicorn_access_logging()


def create_app(
    settings: Settings | None = None,
    *,
    log_stream: TextIO | None = None,
    session_factory: sessionmaker[Session] | None = None,
    clock: Callable[[], datetime] | None = None,
    password_hasher: PasswordHasher | None = None,
) -> FastAPI:
    config = settings or Settings.from_env()
    if config.session_secret is None:
        if config.app_env in {"staging", "prod"}:
            raise RuntimeError("session secret is required for staging/prod")
        config = config.model_copy(
            update={"session_secret": secrets.token_urlsafe(48)}
        )
    runtime, engine = initialize_runtime(
        config,
        session_factory=session_factory,
        clock=clock,
        password_hasher=password_hasher,
    )
    access_logger = JsonAccessLogger(log_stream)
    docs_url = "/docs" if config.docs_enabled else None
    openapi_url = "/openapi.json" if config.docs_enabled else None

    poller_task = None
    cleanup_task = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal poller_task, cleanup_task
        import asyncio as _asyncio

        # v0.3: 轻量 Worker 轮询器。只在显式开启时启动。
        if config.worker_autostart and engine is not None:
            from app.jobs.dispatcher import ActionDispatcher
            from app.jobs.poller import WorkerPoller
            # gateway 选择与 CLI run-worker 对齐：默认 fake，显式开启 real 模式才调 Bailian。
            gateway = None
            if config.model_runtime_mode != "real":
                from app.model_gateway.demo import DemoFactGateway
                gateway = DemoFactGateway()
            else:
                from app.model_gateway.bailian import BailianGateway
                gateway = BailianGateway(config)
            session_factory_local = runtime.session_factory

            def _make_worker(_sf):
                from app.analysis_limits import Q07_WORKER_LEASE_SECONDS
                from app.jobs.worker import SingleWorker

                return SingleWorker(
                    _sf,
                    ActionDispatcher(_sf, gateway=gateway),
                    worker_id="web-poller-worker",
                    lease_seconds=Q07_WORKER_LEASE_SECONDS,
                )

            poller = WorkerPoller(
                session_factory_local,
                _make_worker,
                poll_interval=config.worker_poll_interval_seconds,
            )
            poller_task = _asyncio.create_task(poller.run())

        # T24: 日志文件定期清理。非 test 环境启动，先等 1 小时再首次扫描。
        if config.app_env != "test":
            from app.logging import retrieve_old_log_files

            async def _periodic_log_cleanup() -> None:
                await _asyncio.sleep(3600)  # 首次延迟 1h，避免启动时立即删
                while True:
                    try:
                        old = retrieve_old_log_files("logs", config.log_file_retention_days)
                        for path in old:
                            try:
                                path.unlink()
                                logger.info("LOG_CLEANUP_DELETED path=%s", path)
                            except PermissionError:
                                logger.warning("LOG_CLEANUP_FILE_IN_USE path=%s", path)
                            except OSError as exc:
                                logger.warning("LOG_CLEANUP_FAILED path=%s err=%s", path, exc)
                    except Exception as exc:
                        logger.warning("LOG_CLEANUP_SCAN_FAILED err=%s", exc)
                    await _asyncio.sleep(86400)  # 每 24h 一次

            cleanup_task = _asyncio.create_task(_periodic_log_cleanup())

        try:
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                try:
                    await _asyncio.wait_for(cleanup_task, timeout=10)
                except Exception:
                    pass
                cleanup_task = None
            if poller_task is not None:
                poller_task.cancel()
                try:
                    await _asyncio.wait_for(poller_task, timeout=30)
                except Exception:
                    pass
                poller_task = None
            if engine is not None:
                engine.dispose()

    app = FastAPI(
        title="拾忆 Memory Agent",
        version="0.1.0",
        docs_url=docs_url,
        redoc_url=None,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming_id = request.headers.get("X-Request-ID")
        request_id = incoming_id if is_valid_request_id(incoming_id) else new_request_id()
        request.state.request_id = request_id
        started = time.perf_counter()
        error_type: str | None = None

        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - 边界处统一转换为安全响应
            error_type = type(exc).__name__
            response = await unhandled_exception_handler(request, exc)

        duration_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'"
        )
        access_logger.log_request(
            request_id=request_id,
            method=request.method,
            route_path=route_path_for_logging(request),
            status_code=response.status_code,
            duration_ms=duration_ms,
            error_type=error_type,
        )
        return response

    app.state.settings = config
    app.state.runtime = runtime

    @app.exception_handler(WebAuthenticationRequired)
    async def web_authentication_required(request: Request, exc: WebAuthenticationRequired):
        if request.url.path == "/api" or request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content=error_body(
                    code="UNAUTHORIZED",
                    message="请先登录",
                    request_id=request_id_for(request),
                    retryable=False,
                ),
            )
        location = "/login"
        if exc.path and exc.path != "/":
            from urllib.parse import quote

            location += "?next=" + quote(exc.path, safe="")
        return RedirectResponse(location, status_code=303)

    @app.exception_handler(WebSessionLocked)
    async def web_session_locked(request: Request, exc: WebSessionLocked):
        if request.url.path == "/api" or request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content=error_body(
                    code="SESSION_LOCKED",
                    message="会话已锁定，请重新验证密码",
                    request_id=request_id_for(request),
                    retryable=False,
                ),
            )
        from urllib.parse import quote

        location = "/unlock?next=" + quote(exc.path or "/", safe="")
        return RedirectResponse(location, status_code=303)

    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.mount(
        "/static",
        StaticFiles(directory=str(Path(__file__).resolve().parents[1] / "app" / "static")),
        name="static",
    )
    app.include_router(health_router)
    app.include_router(web_router)
    app.include_router(records_router)
    app.include_router(search_router)
    app.include_router(grants_router)
    app.include_router(jobs_router)
    app.include_router(reviews_router)
    app.include_router(styles_router)
    app.include_router(biography_router)
    app.include_router(archives_router)
    app.include_router(days_router)
    app.include_router(day_review_router)
    app.include_router(library_router)
    app.include_router(people_router)
    app.include_router(knowledge_router)
    app.include_router(organize_router)
    app.include_router(organize_knowledge_router)
    app.include_router(display_router)
    app.include_router(manage_router)
    app.include_router(life_people_router)
    app.include_router(life_biography_router)
    app.include_router(exports_router)
    app.include_router(deletions_router)

    return app
