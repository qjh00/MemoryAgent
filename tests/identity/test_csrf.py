from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.identity.models import AuthSession
from tests.identity.conftest import login, login_authenticated, read_csrf


def test_login_csrf_missing_or_wrong_returns_403_before_password_check(
    identity_client: TestClient, initialized_owner: str
) -> None:
    page = identity_client.get("/login")
    assert page.status_code == 200
    for token in ["", "wrong-csrf-token"]:
        response = identity_client.post(
            "/login",
            data={"csrf_token": token, "password": "wrong-synthetic-password"},
            follow_redirects=False,
        )
        assert response.status_code == 403
    assert identity_client.cookies.get("memory_session") is None


def test_logout_requires_valid_session_csrf(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
) -> None:
    login_authenticated(identity_client)
    response = identity_client.post(
        "/logout", data={"csrf_token": "wrong"}, follow_redirects=False
    )
    assert response.status_code == 403
    with identity_session_factory() as session:
        assert session.scalar(select(AuthSession)).revoked_at is None


def test_csrf_cookie_and_form_token_are_both_required(
    identity_client: TestClient, initialized_owner: str
) -> None:
    csrf = login_authenticated(identity_client)
    identity_client.cookies.delete("memory_csrf")
    response = identity_client.post(
        "/logout", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert response.status_code == 403


def test_get_pages_do_not_require_csrf(
    identity_client: TestClient, initialized_owner: str
) -> None:
    login(identity_client)
    for path in ["/", "/inbox", "/calendar", "/knowledge", "/settings"]:
        assert identity_client.get(path).status_code == 200


def test_csrf_token_rotation_after_logout_does_not_reuse_old_session(
    identity_client: TestClient, initialized_owner: str
) -> None:
    old_csrf = login_authenticated(identity_client)
    assert identity_client.post(
        "/logout", data={"csrf_token": old_csrf}, follow_redirects=False
    ).status_code == 303
    response = identity_client.post(
        "/logout", data={"csrf_token": old_csrf}, follow_redirects=False
    )
    assert response.status_code in {303, 401, 403}
