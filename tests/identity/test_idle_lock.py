from __future__ import annotations

import re
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.capture.models import SourceRecord
from app.config import ConfigurationError, Settings
from app.identity.models import AuthSession
from tests.identity.conftest import TEST_PASSWORD, login_authenticated, read_csrf

FORM_KEY_RE = re.compile(r'name="form_key"\s+type="hidden"\s+value="([^"]+)"')
NEXT_RE = re.compile(r'name="next"[^>]*value="([^"]+)"')


def _unlock_form(client: TestClient, next_path: str = "/") -> tuple[str, str]:
    response = client.get("/unlock?" + "next=" + quote(next_path, safe=""))
    assert response.status_code == 200
    csrf = read_csrf(response.text)
    match = NEXT_RE.search(response.text)
    assert match is not None
    return csrf, match.group(1)


def _post_unlock(client: TestClient, *, password: str = TEST_PASSWORD, next_path: str = "/"):
    csrf, rendered_next = _unlock_form(client, next_path)
    return client.post(
        "/unlock",
        data={"csrf_token": csrf, "password": password, "next": rendered_next},
        follow_redirects=False,
    )


def test_idle_default_and_configurable_bounds() -> None:
    assert Settings.from_env({"APP_ENV": "test"}).idle_lock_seconds == 10800
    settings = Settings.from_env(
        {"APP_ENV": "test", "MEMORY_AGENT_IDLE_LOCK_SECONDS": "120"}
    )
    assert settings.idle_lock_seconds == 120
    for value in ["59", "86401", "not-a-number"]:
        with pytest.raises(ConfigurationError) as caught:
            Settings.from_env(
                {"APP_ENV": "test", "MEMORY_AGENT_IDLE_LOCK_SECONDS": value}
            )
        assert "idle_lock_seconds" in str(caught.value)
        assert value not in str(caught.value)


@pytest.mark.parametrize("action", ["confirm", "review"])
def test_grant_write_unlock_returns_to_safe_grant_page(action: str) -> None:
    from app.web.forms import safe_unlock_next_path

    destination = safe_unlock_next_path(
        f"/analysis/grants/grant-synthetic-1/{action}?form_key=SECRET_FORM_KEY",
        method="POST",
    )
    assert destination == "/analysis/grants/grant-synthetic-1"


def test_idle_get_redirects_without_search_query_and_unlock_returns_to_path(
    identity_client: TestClient, initialized_owner: str, clock
) -> None:
    login_authenticated(identity_client)
    clock.advance(10800)
    response = identity_client.get(
        "/search?q=TOP_SECRET_SEARCH_TERM", follow_redirects=False
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/unlock?next=")
    assert "%2Fsearch" in location
    assert "TOP_SECRET_SEARCH_TERM" not in location

    unlocked = _post_unlock(identity_client, next_path="/search")
    assert unlocked.status_code == 303
    assert unlocked.headers["location"] == "/search"
    assert identity_client.get("/search").status_code == 200


def test_locked_post_is_not_executed_and_unlock_uses_safe_get(
    identity_client: TestClient,
    identity_session_factory,
    initialized_owner: str,
    clock,
) -> None:
    from tests.web.test_records import _today_form

    csrf = login_authenticated(identity_client)
    _page_csrf, form_key = _today_form(identity_client)
    clock.advance(10800)
    response = identity_client.post(
        "/records",
        data={
            "csrf_token": csrf,
            "form_key": form_key,
            "text": "LOCKED_POST_SECRET_BODY",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/unlock?next=%2F"
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0

    unlocked = _post_unlock(identity_client, next_path="/")
    assert unlocked.status_code == 303
    assert unlocked.headers["location"] == "/"
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0


def test_wrong_unlock_password_is_generic_and_keeps_session_locked(
    identity_client: TestClient, initialized_owner: str, clock
) -> None:
    login_authenticated(identity_client)
    clock.advance(10800)
    response = _post_unlock(
        identity_client, password="wrong-synthetic-password", next_path="/settings"
    )
    assert response.status_code == 401
    assert "密码不正确" in response.text
    assert initialized_owner not in response.text
    assert "wrong-synthetic-password" not in response.text
    protected = identity_client.get("/settings", follow_redirects=False)
    assert protected.status_code == 303
    assert protected.headers["location"].startswith("/unlock")

    success = _post_unlock(identity_client, next_path="/settings")
    assert success.status_code == 303
    assert success.headers["location"] == "/settings"


@pytest.mark.parametrize(
    "external",
    [
        "https://evil.example/steal?secret=1",
        "//evil.example/steal",
        "/\\evil.example/steal",
        "/ok\r\nLocation: https://evil.example",
    ],
)
def test_unlock_rejects_external_next(
    identity_client: TestClient, initialized_owner: str, clock, external: str
) -> None:
    login_authenticated(identity_client)
    clock.advance(10800)
    unlock_page = identity_client.get("/unlock")
    assert unlock_page.status_code == 200
    token = read_csrf(unlock_page.text)
    response = identity_client.post(
        "/unlock",
        data={
            "csrf_token": token,
            "password": TEST_PASSWORD,
            "next": external,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_unlock_requires_login_csrf(
    identity_client: TestClient, initialized_owner: str, clock
) -> None:
    login_authenticated(identity_client)
    clock.advance(10800)
    response = identity_client.post(
        "/unlock",
        data={"csrf_token": "wrong", "password": TEST_PASSWORD, "next": "/settings"},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert identity_client.get("/settings", follow_redirects=False).status_code == 303


def test_logout_still_works_while_locked(
    identity_client: TestClient,
    identity_session_factory,
    initialized_owner: str,
    clock,
) -> None:
    csrf = login_authenticated(identity_client)
    clock.advance(10800)
    response = identity_client.post(
        "/logout", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    with identity_session_factory() as session:
        assert session.scalar(select(AuthSession)).revoked_at is not None


def test_activity_extends_idle_but_not_absolute_session_expiry(
    identity_client: TestClient,
    identity_session_factory,
    initialized_owner: str,
    clock,
) -> None:
    login_authenticated(identity_client)
    with identity_session_factory() as session:
        original_expiry = session.scalar(select(AuthSession)).expires_at

    clock.advance(10000)
    assert identity_client.get("/manage/security").status_code == 200
    clock.advance(10000)
    assert identity_client.get("/manage/security").status_code == 200
    clock.advance(10801)
    assert identity_client.get("/manage/security", follow_redirects=False).status_code == 303
    with identity_session_factory() as session:
        assert session.scalar(select(AuthSession)).expires_at == original_expiry
