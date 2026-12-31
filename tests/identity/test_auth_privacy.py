from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient

from app.main import create_app
from tests.identity.conftest import TEST_PASSWORD, TEST_SECRET, login, read_csrf


def test_access_logs_exclude_passwords_tokens_cookies_and_next_query(
    identity_settings, identity_session_factory, clock, initialized_owner
) -> None:
    stream = io.StringIO()
    app = create_app(
        identity_settings,
        session_factory=identity_session_factory,
        clock=clock,
        log_stream=stream,
    )
    client = TestClient(app)
    page = client.get("/login?next=/knowledge?sensitive=SENSITIVE_NEXT")
    csrf = read_csrf(page.text)
    response = client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "password": TEST_PASSWORD,
            "next": "/knowledge?token=SENSITIVE_FORM_NEXT",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    session_cookie = client.cookies.get("memory_session")
    csrf_cookie = client.cookies.get("memory_csrf")

    logs = stream.getvalue()
    for secret in [
        TEST_PASSWORD,
        TEST_SECRET,
        csrf,
        session_cookie or "",
        csrf_cookie or "",
        "SENSITIVE_NEXT",
        "SENSITIVE_FORM_NEXT",
        "password",
        "memory_session",
        "memory_csrf",
        "csrf_token",
    ]:
        if secret:
            assert secret not in logs

    records = [json.loads(line) for line in logs.splitlines() if line.strip()]
    assert all("query" not in record for record in records)


def test_auth_audit_contains_no_password_hash_or_tokens(
    identity_client: TestClient,
    initialized_owner: str,
    identity_session_factory,
) -> None:
    from sqlalchemy import select

    from app.audit.models import AuditLog

    response = login(identity_client)
    assert response.status_code == 303
    cookie = identity_client.cookies.get("memory_session")
    csrf_cookie = identity_client.cookies.get("memory_csrf")
    with identity_session_factory() as session:
        rows = session.scalars(select(AuditLog)).all()
        serialized = json.dumps([row.metadata_json for row in rows])
        assert "LOGIN_SUCCEEDED" in {row.action for row in rows}
        assert TEST_PASSWORD not in serialized
        assert cookie not in serialized
        assert csrf_cookie not in serialized
        assert "$argon2" not in serialized


def test_api_unauthenticated_uses_json_401(identity_client: TestClient) -> None:
    response = identity_client.get("/api/auth/check")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert response.headers["X-Request-ID"]


def test_owner_binding_cannot_have_second_row_at_database_level(
    identity_session_factory, initialized_owner
) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.identity.models import OwnerBinding

    with identity_session_factory() as session:
        session.add(OwnerBinding(id=2, owner_id=initialized_owner))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("second owner_binding row must fail")
