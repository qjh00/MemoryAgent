from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.session import create_database_engine, create_session_factory
from app.identity.passwords import PasswordHasher
from app.identity.service import AuthContext, IdentityService


@dataclass
class RuntimeResources:
    session_factory: sessionmaker[Session]
    clock: Callable[[], datetime]
    password_hasher: PasswordHasher


def get_runtime(request: Request) -> RuntimeResources:
    return request.app.state.runtime


def get_db(request: Request):
    factory = get_runtime(request).session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()


def get_identity_service(request: Request, session: Session) -> IdentityService:
    runtime = get_runtime(request)
    settings: Settings = request.app.state.settings
    return IdentityService(
        session,
        clock=runtime.clock,
        password_hasher=runtime.password_hasher,
        session_ttl_seconds=settings.session_ttl_seconds,
        login_max_failures=settings.login_max_failures,
        login_lock_seconds=settings.login_lock_seconds,
        idle_lock_seconds=settings.idle_lock_seconds,
    )


def session_token_from_cookie(request: Request) -> str:
    return request.cookies.get("memory_session", "")


def csrf_token_from_request(request: Request, form_token: str | None) -> str:
    # 表单是跨站请求必须携带的秘密；Cookie 值用于双提交绑定。
    return form_token or ""


def initialize_runtime(
    settings: Settings,
    *,
    session_factory: sessionmaker[Session] | None = None,
    clock: Callable[[], datetime] | None = None,
    password_hasher: PasswordHasher | None = None,
) -> tuple[RuntimeResources, object | None]:
    engine = None
    if session_factory is None:
        engine = create_database_engine(settings.database_path)
        session_factory = create_session_factory(engine)
    from app.db.base import utc_now

    runtime = RuntimeResources(
        session_factory=session_factory,
        clock=clock or utc_now,
        password_hasher=password_hasher or PasswordHasher(),
    )
    return runtime, engine
