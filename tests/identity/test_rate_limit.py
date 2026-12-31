from __future__ import annotations

from fastapi.testclient import TestClient

from tests.identity.conftest import TEST_PASSWORD, FakeClock, login


def test_fifth_failure_locks_and_sixth_correct_password_gets_429(
    identity_client: TestClient, initialized_owner: str
) -> None:
    for attempt in range(1, 5):
        response = login(identity_client, f"wrong-password-{attempt}")
        assert response.status_code == 401

    fifth = login(identity_client, "wrong-password-5")
    assert fifth.status_code == 401
    assert "15 分钟" in fifth.text or "暂时锁定" in fifth.text

    sixth = login(identity_client, TEST_PASSWORD)
    assert sixth.status_code == 429
    assert "稍后" in sixth.text


def test_lock_expires_and_allows_new_attempts(
    identity_client: TestClient, initialized_owner: str, clock: FakeClock
) -> None:
    for _ in range(5):
        assert login(identity_client, "wrong-password").status_code == 401
    assert login(identity_client, TEST_PASSWORD).status_code == 429

    clock.advance(901)
    response = login(identity_client, TEST_PASSWORD)
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_successful_login_clears_previous_failures(
    identity_client: TestClient, initialized_owner: str
) -> None:
    for _ in range(4):
        assert login(identity_client, "wrong-password").status_code == 401
    assert login(identity_client, TEST_PASSWORD).status_code == 303

    # 成功后退出，再连续错 4 次不应提前锁定；第 5 次才锁定。
    settings = identity_client.get("/settings")
    from tests.identity.conftest import read_csrf

    csrf = read_csrf(settings.text)
    identity_client.post("/logout", data={"csrf_token": csrf})
    for _ in range(4):
        assert login(identity_client, "another-wrong-password").status_code == 401
    assert login(identity_client, "fifth-wrong-password").status_code == 401
    assert login(identity_client, TEST_PASSWORD).status_code == 429


def test_lock_persists_across_app_instances(
    identity_settings,
    identity_session_factory,
    initialized_owner: str,
    clock: FakeClock,
) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    first = TestClient(
        create_app(identity_settings, session_factory=identity_session_factory, clock=clock)
    )
    for _ in range(5):
        login(first, "wrong-password")

    second = TestClient(
        create_app(identity_settings, session_factory=identity_session_factory, clock=clock)
    )
    assert login(second, TEST_PASSWORD).status_code == 429
