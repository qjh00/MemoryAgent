from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.session import create_database_engine
from app.main import create_app
from tests.db.conftest import db_path, run_alembic

TEST_OWNER_ID = "owner_test_local"
TEST_PASSWORD = "test-only-password-123456"
TEST_OTHER_PASSWORD = "other-test-password-123456"
TEST_SECRET = "test-only-csrf-secret-0123456789abcdef"
CSRF_INPUT_RE = re.compile(
    r'name="csrf_token"\s+type="hidden"\s+value="([^"]+)"'
)


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def identity_db_path(db_path: Path) -> Path:
    run_alembic(db_path, revision="head")
    return db_path


@pytest.fixture
def identity_engine(identity_db_path: Path) -> Iterator:
    engine = create_database_engine(identity_db_path)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def identity_session_factory(identity_engine) -> sessionmaker[Session]:
    return sessionmaker(bind=identity_engine, expire_on_commit=False, autoflush=False)


@pytest.fixture
def password_hasher():
    from app.identity.passwords import PasswordHasher

    return PasswordHasher.for_tests()


@pytest.fixture
def initialized_owner(
    identity_session_factory: sessionmaker[Session], password_hasher
) -> str:
    from app.identity.service import IdentityService

    with identity_session_factory() as session:
        IdentityService(session, clock=lambda: datetime(2026, 12, 13, tzinfo=timezone.utc)).initialize_owner(
            owner_id=TEST_OWNER_ID,
            password_hash=password_hasher.hash(TEST_PASSWORD),
        )
        session.commit()
    return TEST_OWNER_ID


@pytest.fixture
def identity_settings(identity_db_path: Path) -> Settings:
    return Settings.from_env(
        {
            "APP_ENV": "test",
            "MEMORY_AGENT_DATABASE_PATH": str(identity_db_path),
            "MEMORY_AGENT_SESSION_SECRET": TEST_SECRET,
        }
    )


@pytest.fixture
def identity_client(
    identity_settings: Settings, identity_session_factory, clock: FakeClock
) -> TestClient:
    app = create_app(
        identity_settings,
        session_factory=identity_session_factory,
        clock=clock,
    )
    return TestClient(app)


def read_csrf(response_text: str) -> str:
    match = CSRF_INPUT_RE.search(response_text)
    assert match is not None, "CSRF hidden input missing"
    return match.group(1)


def login(client: TestClient, password: str = TEST_PASSWORD, next_path: str | None = None):
    url = "/login"
    if next_path is not None:
        from urllib.parse import urlencode

        url += "?" + urlencode({"next": next_path})
    page = client.get(url)
    assert page.status_code == 200
    data = {"csrf_token": read_csrf(page.text), "password": password}
    if next_path is not None:
        data["next"] = next_path
    return client.post("/login", data=data, follow_redirects=False)


def login_authenticated(client: TestClient) -> str:
    response = login(client)
    assert response.status_code == 303, response.text
    page = client.get("/settings")
    assert page.status_code == 200
    return read_csrf(page.text)
