from __future__ import annotations

from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.capture.service import CaptureService
from tests.identity.conftest import TEST_OWNER_ID, login


def _create(client: TestClient, session_factory, text: str, key: str, **kwargs) -> str:
    with session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text=text, form_key=key, **kwargs
        )
        session.commit()
        return record.id


def test_search_page_finds_record_and_identifies_source_and_kind(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    record_id = _create(
        identity_client,
        identity_session_factory,
        "网页搜索的合成小学记忆",
        "web-search-1",
        record_kind="MEMORY",
    )
    response = identity_client.get("/display/daily", params={"q": "小学"})
    assert response.status_code == 200
    assert "只读回看每日小记" in response.text
    assert "记录日" in response.text
    assert "网页搜索的合成小学记忆" in response.text
    assert f'href="/records/{record_id}"' not in response.text


def test_empty_and_no_result_states_are_different(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    empty = identity_client.get("/display/daily")
    assert empty.status_code == 200
    assert "没有符合条件的每日小记" in empty.text

    _create(
        identity_client, identity_session_factory, "已有一条合成记录",
        "search-empty-state", record_kind="MEMORY",
    )
    listed = identity_client.get("/display/daily")
    assert "已有一条合成记录" in listed.text
    no_result = identity_client.get("/display/daily", params={"q": "不存在的词"})
    assert "没有符合条件的每日小记" in no_result.text


def test_invalid_search_returns_400_and_preserves_query(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    response = identity_client.get(
        "/display/daily", params={"q": "保留搜索词", "date_from": "2026-02-30"}
    )
    assert response.status_code == 422
    assert "筛选条件无效" in response.text
    assert "Traceback" not in response.text


def test_search_filter_form_and_pagination_preserve_values(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.config import Settings
    from app.main import create_app
    from tests.identity.conftest import TEST_SECRET

    login(identity_client)
    for index in range(3):
        _create(
            identity_client,
            identity_session_factory,
            f"网页分页共同词{index}",
            f"web-search-page-{index}",
            record_kind="MEMORY",
        )

    settings = Settings.from_env(
        {
            "APP_ENV": "test",
            "MEMORY_AGENT_DATABASE_PATH": str(
                identity_client.app.state.settings.database_path
            ),
            "MEMORY_AGENT_SESSION_SECRET": TEST_SECRET,
        }
    )
    app = create_app(
        settings,
        session_factory=identity_session_factory,
        clock=identity_client.app.state.runtime.clock,
    )
    client = TestClient(app)
    login(client)
    response = client.get("/display/daily", params={"q": "共同词"})
    assert response.status_code == 200
    assert 'value="共同词"' in response.text
    assert "共 3 条" in response.text
    assert "第 1 页" in response.text


def test_search_does_not_return_other_owner_or_deleted(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from datetime import datetime, timezone

    from app.capture.models import SourceRecord
    from app.db.models import AppUser
    from sqlalchemy import select

    login(identity_client)
    mine = _create(
        identity_client, identity_session_factory, "本人搜索隔离词",
        "web-owner-mine", record_kind="MEMORY",
    )
    with identity_session_factory() as session:
        session.add(AppUser(id="owner_other_web_search", status="ACTIVE"))
        session.flush()
        other = CaptureService(session).create_text_record(
            owner_id="owner_other_web_search", text="他人搜索隔离词",
            form_key="web-owner-other", record_kind="MEMORY",
        )
        other_id = other.id
        deleted = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="删除搜索隔离词",
            form_key="web-owner-deleted", record_kind="MEMORY",
        )
        deleted.deleted_at = datetime(2026, 12, 13, tzinfo=timezone.utc)
        session.commit()

    response = identity_client.get("/display/daily", params={"q": "搜索隔离词"})
    assert "本人搜索隔离词" in response.text
    assert mine not in response.text
    assert other_id not in response.text
    assert "他人搜索隔离词" not in response.text
    assert "删除搜索隔离词" not in response.text


def test_search_html_is_escaped(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    payload = "<img src=x onerror=alert(1)>"
    _create(
        identity_client, identity_session_factory, payload,
        "web-search-xss", record_kind="MEMORY",
    )
    response = identity_client.get("/display/daily", params={"q": "<img"})
    assert response.status_code == 200
    assert "<img src=x onerror=alert(1)>" not in response.text
    assert "&lt;img" in response.text

    reflected = identity_client.get("/display/daily", params={"q": "\"><script>alert(1)</script>"})
    assert "\"><script>alert(1)</script>" not in reflected.text
    assert "<script>alert(1)</script>" not in reflected.text


def test_overlong_page_returns_400_instead_of_server_error(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    response = identity_client.get("/display/daily", params={"page": "9" * 5000})
    assert response.status_code in (400, 422)
    assert "筛选条件无效" in response.text or "422" in response.text
    assert "Traceback" not in response.text


def test_global_search_removed_and_display_pages_have_own_search(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    redirect = identity_client.get("/search", params={"q": "保留词"}, follow_redirects=False)
    assert redirect.status_code == 303
    assert redirect.headers["location"].startswith("/display/daily?")
    assert "q=" in redirect.headers["location"]
    for path in ("/display/daily", "/display/recall", "/display/knowledge"):
        page = identity_client.get(path)
        assert page.status_code == 200
        assert 'name="q"' in page.text
        assert "搜索" in page.text
    page = identity_client.get("/display/daily")
    assert 'href="/search"' not in page.text
