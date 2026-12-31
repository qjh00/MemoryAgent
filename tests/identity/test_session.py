from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.identity.models import AuthSession
from tests.identity.conftest import (
    TEST_OWNER_ID,
    FakeClock,
    login,
    login_authenticated,
)


def test_database_stores_only_token_hashes(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
) -> None:
    response = login(identity_client)
    raw_cookie = identity_client.cookies.get("memory_session")
    csrf_cookie = identity_client.cookies.get("memory_csrf")
    assert raw_cookie and csrf_cookie

    with identity_session_factory() as session:
        record = session.scalar(select(AuthSession))
        assert record is not None
        assert raw_cookie not in record.token_hash
        assert csrf_cookie not in record.csrf_token_hash
        assert len(record.token_hash) == 64
        assert len(record.csrf_token_hash) == 64
        assert record.expires_at > record.created_at


def test_absolute_seven_day_expiry_is_not_extended_by_requests(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
    clock: FakeClock,
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        original = session.scalar(select(AuthSession))
        original_expiry = original.expires_at

    clock.advance(6 * 24 * 3600)
    assert identity_client.get("/settings").status_code == 200
    with identity_session_factory() as session:
        record = session.scalar(select(AuthSession))
        assert record.expires_at == original_expiry

    clock.advance(2 * 24 * 3600)
    response = identity_client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_logout_revokes_session_and_clears_cookie(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
) -> None:
    csrf = login_authenticated(identity_client)
    response = identity_client.post(
        "/logout", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert "memory_session=" in response.headers["set-cookie"]
    assert identity_client.get("/settings", follow_redirects=False).status_code == 303
    with identity_session_factory() as session:
        record = session.scalar(select(AuthSession))
        assert record.revoked_at is not None


def test_forged_session_cookie_is_rejected(
    identity_client: TestClient, initialized_owner: str
) -> None:
    identity_client.cookies.set("memory_session", "forged-session-token")
    response = identity_client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_login_issues_new_session_and_does_not_accept_preset_cookie(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
) -> None:
    preset = str(uuid.uuid4())
    identity_client.cookies.set(
        "memory_session", preset, domain="testserver.local", path="/"
    )
    response = login(identity_client)
    assert response.status_code == 303
    assert "memory_session=" in response.headers["set-cookie"]
    assert f"memory_session={preset};" not in response.headers["set-cookie"]
    assert identity_client.cookies.get("memory_session") != preset
    with identity_session_factory() as session:
        assert len(session.scalars(select(AuthSession)).all()) == 1


def test_disabled_owner_is_rejected_and_session_revoked(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory: sessionmaker[Session],
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        from app.db.models import AppUser

        owner = session.get(AppUser, TEST_OWNER_ID)
        owner.status = "DISABLED"
        session.commit()

    response = identity_client.get("/", follow_redirects=False)
    assert response.status_code in {303, 403}
    if response.status_code == 303:
        assert response.headers["location"].startswith("/login")
    with identity_session_factory() as session:
        record = session.scalar(select(AuthSession))
        assert record.revoked_at is not None
