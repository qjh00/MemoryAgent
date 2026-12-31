from __future__ import annotations

import io
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.identity.conftest import (
    TEST_OWNER_ID,
    login,
    login_authenticated,
    read_csrf,
)

FORM_KEY_RE = re.compile(r'name="form_key"\s+type="hidden"\s+value="([^"]+)"')


def _today_form(client: TestClient) -> tuple[str, str]:
    page = client.get("/")
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    match = FORM_KEY_RE.search(page.text)
    assert match is not None
    return csrf, match.group(1)


def create_record_web(
    client: TestClient,
    text: str = "Web 合成原始记录",
    *,
    form_key: str | None = None,
    csrf: str | None = None,
    strict: bool = False,
    follow_redirects: bool = False,
):
    page_csrf, page_key = _today_form(client)
    data = {
        "csrf_token": csrf or page_csrf,
        "form_key": form_key or page_key,
        "text": text,
    }
    if strict:
        data["strict"] = "1"
    return client.post("/records", data=data, follow_redirects=follow_redirects)


def _metadata_data(csrf: str, version: int = 1, **overrides) -> dict:
    data = {
        "csrf_token": csrf,
        "expected_version": str(version),
        "record_kind": "UNCLASSIFIED",
        "privacy_level": "NORMAL",
        "event_time_precision": "UNKNOWN",
        "event_time_value": "",
        "event_time_text": "",
    }
    data.update(overrides)
    return data


def test_web_create_redirects_to_inbox_and_detail_preserves_text(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    response = create_record_web(identity_client, text="  原话第一行\n第二行  ")
    assert response.status_code == 303
    assert response.headers["location"] == "/?created=1"

    daily = identity_client.get("/organize/daily")
    assert daily.status_code == 200
    assert "原话第一行" in daily.text
    detail_link = re.search(r'href="/records/([0-9a-f-]{36})"', daily.text)
    assert detail_link is not None
    detail = identity_client.get(f"/records/{detail_link.group(1)}")
    assert detail.status_code == 200
    assert "原话第一行\n第二行" in detail.text
    assert "记录日" in detail.text
    assert "事件时间未知" in detail.text


def test_blank_text_returns_400_and_does_not_create(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    response = create_record_web(identity_client, text="   \n  ")
    assert response.status_code == 400
    assert "不能为空" in response.text
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0


def test_configured_text_limit_is_enforced_and_rendered(
    identity_settings, identity_session_factory, initialized_owner, clock
) -> None:
    from app.capture.models import SourceRecord
    from app.main import create_app

    settings = identity_settings.model_copy(update={"record_max_chars": 5})
    client = TestClient(create_app(settings, session_factory=identity_session_factory, clock=clock))
    login(client)
    csrf, key = _today_form(client)
    response = client.post(
        "/records",
        data={"csrf_token": csrf, "form_key": key, "text": "123456"},
    )
    assert response.status_code == 400
    assert "最多 5 个字符" in response.text
    assert 'maxlength="5"' in response.text
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0


def test_capture_access_logs_exclude_body_and_form_key(
    identity_settings, identity_session_factory, initialized_owner, clock
) -> None:
    from app.main import create_app

    stream = io.StringIO()
    client = TestClient(
        create_app(
            identity_settings,
            session_factory=identity_session_factory,
            clock=clock,
            log_stream=stream,
        )
    )
    login(client)
    csrf, key = _today_form(client)
    body = "SENSITIVE_CAPTURE_BODY"
    response = client.post(
        "/records",
        data={"csrf_token": csrf, "form_key": key, "text": body},
        follow_redirects=False,
    )
    assert response.status_code == 303
    logs = stream.getvalue()
    assert body not in logs
    assert key not in logs
    assert csrf not in logs
    assert '"query"' not in logs


def test_same_form_key_replay_does_not_duplicate(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    csrf, key = _today_form(identity_client)
    first = create_record_web(identity_client, "重复点击正文", form_key=key, csrf=csrf)
    second = create_record_web(identity_client, "重复点击正文", form_key=key, csrf=csrf)
    assert first.status_code == 303
    assert second.status_code == 303
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 1


def test_same_form_key_different_text_conflicts(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    csrf, key = _today_form(identity_client)
    assert create_record_web(identity_client, "第一次正文", form_key=key, csrf=csrf).status_code == 303
    response = create_record_web(identity_client, "替换正文", form_key=key, csrf=csrf)
    assert response.status_code == 409


def test_same_text_different_form_keys_are_two_records(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    assert create_record_web(identity_client, "完全相同的主动文字").status_code == 303
    assert create_record_web(identity_client, "完全相同的主动文字").status_code == 303
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 2


def test_create_without_csrf_is_rejected(identity_client: TestClient, initialized_owner) -> None:
    login(identity_client)
    _csrf, key = _today_form(identity_client)
    response = identity_client.post(
        "/records", data={"form_key": key, "text": "no csrf"}, follow_redirects=False
    )
    assert response.status_code == 403


def test_strict_record_is_blocked_and_normal_metadata_update_works(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    csrf = login_authenticated(identity_client)
    created = create_record_web(identity_client, "待修改记录", strict=True)
    assert created.status_code == 303
    with identity_session_factory() as session:
        record = session.scalar(select(SourceRecord))
        record_id = record.id

    page = identity_client.get(f"/records/{record_id}", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/manage/privacy?strict_blocked=1"
    privacy = identity_client.get("/manage/privacy?strict_blocked=1")
    csrf = read_csrf(privacy.text)
    blocked = identity_client.post(
        f"/records/{record_id}/metadata",
        data=_metadata_data(
            csrf,
            record_kind="MEMORY",
            privacy_level="STRICT",
            event_time_precision="FUZZY",
            event_time_text="大约小学时",
        ),
        follow_redirects=False,
    )
    assert blocked.status_code == 303
    assert blocked.headers["location"] == "/manage/privacy?strict_blocked=1"
    with identity_session_factory() as session:
        updated = session.get(SourceRecord, record_id)
        assert updated.record_kind == "MEMORY"
        assert updated.memory_category == "DAILY_NOTE"
        assert updated.privacy_level == "STRICT"
        assert updated.event_time_precision == "UNKNOWN"
        assert updated.version == 1

    normal = create_record_web(identity_client, "普通可修改记录")
    assert normal.status_code == 303
    with identity_session_factory() as session:
        normal_record = session.scalars(select(SourceRecord).where(
            SourceRecord.current_text == "普通可修改记录"
        )).one()
        normal_id = normal_record.id
    normal_page = identity_client.get(f"/records/{normal_id}")
    assert normal_page.status_code == 200
    assert "更新元数据" in normal_page.text
    normal_csrf = read_csrf(normal_page.text)
    response = identity_client.post(
        f"/records/{normal_id}/metadata",
        data=_metadata_data(
            normal_csrf,
            record_kind="MEMORY",
            privacy_level="NORMAL",
            event_time_precision="FUZZY",
            event_time_text="大约小学时",
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303
    with identity_session_factory() as session:
        updated = session.get(SourceRecord, normal_id)
        assert updated.record_kind == "MEMORY"
        assert updated.privacy_level == "NORMAL"
        assert updated.event_time_precision == "FUZZY"
        assert updated.event_time_text == "大约小学时"
        assert updated.version == 2


def test_stale_metadata_version_conflicts(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    create_record_web(identity_client, "版本冲突记录")
    with identity_session_factory() as session:
        record = session.scalar(select(SourceRecord))
        record_id = record.id
    page = identity_client.get(f"/records/{record_id}")
    csrf = read_csrf(page.text)
    first = identity_client.post(
        f"/records/{record_id}/metadata",
        data=_metadata_data(
            csrf, record_kind="MEMORY", privacy_level="NORMAL",
            event_time_precision="FUZZY", event_time_text="大约小学时",
        ),
        follow_redirects=False,
    )
    assert first.status_code == 303
    second = identity_client.post(
        f"/records/{record_id}/metadata",
        data=_metadata_data(csrf, expected_version=1, record_kind="KNOWLEDGE"),
        follow_redirects=False,
    )
    assert second.status_code == 409


def test_invalid_date_returns_422_and_keeps_metadata(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    create_record_web(identity_client, "非法日期记录")
    with identity_session_factory() as session:
        record_id = session.scalar(select(SourceRecord)).id
    csrf = read_csrf(identity_client.get(f"/records/{record_id}").text)
    response = identity_client.post(
        f"/records/{record_id}/metadata",
        data=_metadata_data(
            csrf,
            event_time_precision="DATE",
            event_time_value="2026-02-30",
        ),
    )
    assert response.status_code == 422
    assert "事件时间" in response.text
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
        assert record.event_time_precision == "UNKNOWN"
        assert record.version == 1


def test_unexpected_create_failure_is_safe_and_does_not_report_success(
    identity_client: TestClient, initialized_owner, monkeypatch
) -> None:
    from app.web import records as records_web

    login(identity_client)

    def fail_create(**_kwargs):
        raise RuntimeError("SENSITIVE_INTERNAL_SQL_AND_BODY")

    monkeypatch.setattr(records_web.CaptureService, "create_text_record", fail_create)
    response = create_record_web(identity_client, "SENSITIVE_FORM_BODY")
    assert response.status_code == 500
    assert "保存到收件箱" not in response.text
    assert "SENSITIVE_INTERNAL_SQL_AND_BODY" not in response.text
    assert "Traceback" not in response.text


def test_invalid_and_extremely_large_page_numbers_are_safe(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    for page in ("0", "-1", "abc", "9" * 5000):
        response = identity_client.get("/organize/classify", params={"page": page})
        assert response.status_code in (400, 422)
        assert "筛选条件无效" in response.text or "422" in response.text
        assert "Traceback" not in response.text

    huge_valid_page = identity_client.get("/organize/classify", params={"page": str(2**63)})
    assert huge_valid_page.status_code == 200
    assert "第 9223372036854775808 页" in huge_valid_page.text
    assert "当前没有待分类记录" in huge_valid_page.text


def test_expired_form_redraws_with_new_usable_form_key(
    identity_client: TestClient, identity_session_factory, initialized_owner, clock
) -> None:
    login(identity_client)
    csrf, expired_key = _today_form(identity_client)
    clock.advance(800)
    assert identity_client.get("/settings").status_code == 200
    clock.advance(800)
    assert identity_client.get("/settings").status_code == 200
    clock.advance(201)
    rejected = identity_client.post(
        "/records",
        data={"csrf_token": csrf, "form_key": expired_key, "text": "过期后重试"},
    )
    assert rejected.status_code == 422
    assert "表单已过期" in rejected.text
    assert "过期后重试" in rejected.text
    new_csrf, new_key = _today_form(identity_client)
    retry = identity_client.post(
        "/records",
        data={"csrf_token": new_csrf, "form_key": new_key, "text": "过期后重试"},
        follow_redirects=False,
    )
    assert retry.status_code == 303


def test_record_text_and_time_hint_are_html_escaped(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    payload = "<script>window.__record_xss__=1</script>"
    assert create_record_web(identity_client, payload).status_code == 303
    daily = identity_client.get("/organize/daily")
    assert "<script>window.__record_xss__=1</script>" not in daily.text
    assert "&lt;script&gt;" in daily.text

    record_id = re.search(r'href="/records/([0-9a-f-]{36})"', daily.text).group(1)
    csrf = read_csrf(identity_client.get(f"/records/{record_id}").text)
    response = identity_client.post(
        f"/records/{record_id}/metadata",
        data=_metadata_data(
            csrf,
            event_time_precision="FUZZY",
            event_time_text="<img src=x onerror=alert(1)>",
        ),
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "<img src=x onerror=alert(1)>" not in response.text
    assert "&lt;img src=x onerror=alert(1)&gt;" in response.text
    assert "&lt;script&gt;window.__record_xss__=1&lt;/script&gt;" in response.text
    assert "<script>window.__record_xss__=1</script>" not in response.text


def test_other_owner_record_returns_404(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService
    from app.db.models import AppUser

    login(identity_client)
    with identity_session_factory() as session:
        session.add(AppUser(id="owner_other_web", status="ACTIVE"))
        session.commit()
        service = CaptureService(session)
        other = service.create_text_record(
            owner_id="owner_other_web", text="他人记录", form_key="other-owner-form"
        )
        session.commit()
        record_id = other.id
    assert identity_client.get(f"/records/{record_id}").status_code == 404
    csrf = read_csrf(identity_client.get("/settings").text)
    response = identity_client.post(
        f"/records/{record_id}/metadata", data=_metadata_data(csrf)
    )
    assert response.status_code == 404


def test_classify_ignores_legacy_filters_and_only_lists_unclassified_normal(
    identity_client: TestClient, identity_session_factory, initialized_owner, clock
) -> None:
    from app.capture.service import CaptureService

    login(identity_client)
    with identity_session_factory() as session:
        service = CaptureService(session, clock=clock)
        unclassified = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="只有未分类", form_key="filter-u"
        )
        memory = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="普通记忆", form_key="filter-m", record_kind="MEMORY"
        )
        strict = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="严格私密知识", form_key="filter-s",
            record_kind="KNOWLEDGE", privacy_level="STRICT",
        )
        session.commit()

    default_page = identity_client.get("/organize/classify")
    assert unclassified.id in default_page.text
    assert memory.id not in default_page.text
    assert strict.id not in default_page.text
    assert 'name="kind"' not in default_page.text
    assert 'name="privacy"' not in default_page.text
    assert 'name="record_date"' not in default_page.text

    for params in (
        {"kind": "DAILY_NOTE"},
        {"kind": "ALL", "privacy": "ONLY_STRICT"},
        {"kind": "ALL", "record_date": "2026-12-14"},
    ):
        page = identity_client.get("/organize/classify", params=params)
        assert page.status_code == 200
        assert "只有未分类" in page.text
        assert "普通记忆" not in page.text
        assert "严格私密知识" not in page.text
