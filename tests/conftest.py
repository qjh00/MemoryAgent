from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

TEST_SECRET = "test-only-session-secret-0123456789abcdef"


@pytest.fixture
def settings() -> Settings:
    return Settings.from_env({"APP_ENV": "test"})


@pytest.fixture
def log_stream() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def client(log_stream: io.StringIO) -> TestClient:
    app = create_app(
        Settings.from_env({"APP_ENV": "test", "MEMORY_AGENT_SESSION_SECRET": TEST_SECRET}),
        log_stream=log_stream,
    )
    return TestClient(app, raise_server_exceptions=False)
