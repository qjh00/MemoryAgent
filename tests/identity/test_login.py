from __future__ import annotations

from urllib.parse import quote

from fastapi.testclient import TestClient

from tests.identity.conftest import TEST_PASSWORD, login, read_csrf


def test_uninitialized_login_explains_cli_and_has_no_registration_form(
    identity_client: TestClient,
) -> None:
    response = identity_client.get("/login")
    assert response.status_code == 200
    assert "尚未初始化" in response.text
    assert "init-owner" in response.text
    assert 'name="password"' not in response.text
    assert 'action="/register"' not in response.text
    assert 'href="/register"' not in response.text


def test_uninitialized_post_does_not_show_form_or_count_failures(
    identity_client: TestClient, identity_session_factory
) -> None:
    from sqlalchemy import func, select

    from app.identity.models import LoginAttemptState

    from app.web.forms import issue_login_csrf
    from tests.identity.conftest import TEST_SECRET

    token, signed_cookie = issue_login_csrf(TEST_SECRET)
    identity_client.cookies.set("memory_login_csrf", signed_cookie, path="/")
    response = identity_client.post(
        "/login",
        data={"csrf_token": token, "password": TEST_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 409
    assert 'name="password"' not in response.text
    with identity_session_factory() as session:
        count = session.scalar(select(func.count()).select_from(LoginAttemptState))
        assert count == 0


def test_initialized_login_page_has_password_and_csrf(
    identity_client: TestClient, initialized_owner: str
) -> None:
    response = identity_client.get("/login")
    assert response.status_code == 200
    assert 'name="password"' in response.text
    assert 'name="csrf_token"' in response.text
    assert "尚未初始化" not in response.text


def test_wrong_password_returns_401_without_creating_session(
    identity_client: TestClient, initialized_owner: str
) -> None:
    response = login(identity_client, "wrong-synthetic-password")
    assert response.status_code == 401
    assert "密码不正确" in response.text
    assert "memory_session" not in response.headers.get("set-cookie", "")
    assert identity_client.get("/settings", follow_redirects=False).status_code == 303


def test_successful_login_sets_secure_cookie_attributes_and_redirects(
    identity_client: TestClient, initialized_owner: str
) -> None:
    response = login(identity_client)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"]
    assert "memory_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie or "SameSite=Lax" in cookie
    assert "Max-Age=604800" in cookie
    assert "Secure" not in cookie

    settings = identity_client.get("/manage/security")
    assert settings.status_code == 200
    assert "账号安全" in settings.text


def test_health_remains_public(identity_client: TestClient) -> None:
    response = identity_client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_protected_page_redirects_to_login_with_next(
    identity_client: TestClient, initialized_owner: str
) -> None:
    response = identity_client.get("/inbox?sensitive_query=1", follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/login?next=")
    assert "%2Finbox" in location


def test_safe_next_returns_after_login(
    identity_client: TestClient, initialized_owner: str
) -> None:
    response = login(identity_client, next_path="/knowledge")
    assert response.status_code == 303
    assert response.headers["location"] == "/knowledge"


def test_external_and_protocol_relative_next_are_rejected(
    identity_client: TestClient, initialized_owner: str
) -> None:
    for next_path in [
        "https://evil.example/steal",
        "//evil.example/steal",
        "/\\evil.example/steal",
        "/ok\r\nLocation: https://evil.example",
    ]:
        identity_client.cookies.clear()
        response = login(identity_client, next_path=next_path)
        assert response.status_code == 303
        assert response.headers["location"] == "/", next_path


def test_login_next_does_not_echo_arbitrary_external_target(
    identity_client: TestClient, initialized_owner: str
) -> None:
    external = "https://evil.example/SENSITIVE"
    page = identity_client.get("/login?next=" + quote(external, safe=""))
    assert page.status_code == 200
    assert "https://evil.example" not in page.text
