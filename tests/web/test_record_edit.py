from __future__ import annotations

import io
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.capture.service import CaptureService
from tests.identity.conftest import TEST_OWNER_ID, login, read_csrf


def _record(identity_session_factory, *, text: str = "网页编辑前正文", key: str = "web-edit-create"):
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text=text, form_key=key
        )
        session.commit()
        return record.id


def _edit_form(client: TestClient, record_id: str) -> tuple[str, str]:
    page = client.get(f"/records/{record_id}/edit")
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    match = re.search(r'name="form_key"\s+type="hidden"\s+value="([^"]+)"', page.text)
    assert match is not None
    return csrf, match.group(1)


def _edit_data(csrf: str, form_key: str, record, **overrides) -> dict[str, str]:
    data = {
        "csrf_token": csrf,
        "form_key": form_key,
        "expected_version": str(record.version),
        "expected_content_version": str(record.content_version),
        "text": "网页编辑后的正文",
    }
    data.update(overrides)
    return data


def test_preview_does_not_write_and_confirmation_updates(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)

    csrf, form_key = _edit_form(identity_client, record_id)
    preview = identity_client.post(
        f"/records/{record_id}/edit/preview",
        data=_edit_data(csrf, form_key, record, text="  确认后的正文\n第二行  "),
    )
    assert preview.status_code == 200
    assert "不保留旧正文完整版本" in preview.text
    assert "重新核对" in preview.text
    assert "当前正式档案不会被自动改写" in preview.text
    with identity_session_factory() as session:
        unchanged = session.get(SourceRecord, record_id)
        assert unchanged.current_text == "网页编辑前正文"
        assert unchanged.version == 1

    confirm = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(
            csrf,
            form_key,
            record,
            text="  确认后的正文\n第二行  ",
            confirmed="1",
        ),
        follow_redirects=False,
    )
    assert confirm.status_code == 303
    assert confirm.headers["location"] == f"/records/{record_id}?text_saved=1"
    with identity_session_factory() as session:
        updated = session.get(SourceRecord, record_id)
        assert updated.current_text == "  确认后的正文\n第二行  "
        assert updated.content_version == 2
        assert updated.version == 2

    detail = identity_client.get(confirm.headers["location"])
    assert "正文已保存" in detail.text
    assert "网页编辑前正文" not in detail.text


def test_cancel_and_missing_confirmation_do_not_write(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)

    missing = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record),
    )
    assert missing.status_code == 422
    assert "明确确认" in missing.text
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).version == 1

    cancelled = identity_client.post(
        f"/records/{record_id}/edit/cancel",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert cancelled.status_code == 303
    assert cancelled.headers["location"] == f"/records/{record_id}"
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).version == 1


def test_invalid_preview_keeps_input_and_does_not_consume_form(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)

    rejected = identity_client.post(
        f"/records/{record_id}/edit/preview",
        data=_edit_data(csrf, form_key, record, text="   "),
    )
    assert rejected.status_code == 422
    assert "不能为空" in rejected.text
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).current_text == "网页编辑前正文"

    retried = identity_client.post(
        f"/records/{record_id}/edit/preview",
        data=_edit_data(csrf, form_key, record, text="修正后的正文"),
    )
    assert retried.status_code == 200
    assert "修正后的正文" in retried.text


def test_stale_version_returns_409_and_does_not_overwrite(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)

    first = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record, text="第一次保存", confirmed="1"),
        follow_redirects=False,
    )
    assert first.status_code == 303

    second = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record, text="旧页面第二次保存", confirmed="1"),
        follow_redirects=False,
    )
    # 相同 form_key + 不同正文属于请求复用冲突；同键同正文才是成功重放。
    assert second.status_code == 409
    with identity_session_factory() as session:
        current = session.get(SourceRecord, record_id)
        assert current.current_text == "第一次保存"
        assert current.content_version == 2


def test_same_confirmation_replay_redirects_without_increment(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)
    data = _edit_data(csrf, form_key, record, text="重复响应安全", confirmed="1")

    first = identity_client.post(
        f"/records/{record_id}/edit/confirm", data=data, follow_redirects=False
    )
    second = identity_client.post(
        f"/records/{record_id}/edit/confirm", data=data, follow_redirects=False
    )
    assert first.status_code == second.status_code == 303
    assert first.headers["location"].endswith("text_saved=1")
    assert second.headers["location"].endswith("text_replayed=1")
    replay_detail = identity_client.get(second.headers["location"])
    assert "已经处理过，本次没有重复修改" in replay_detail.text
    assert "正文版本已更新" not in replay_detail.text
    with identity_session_factory() as session:
        current = session.get(SourceRecord, record_id)
        assert current.content_version == 2
        assert current.version == 2


def test_unchanged_text_does_not_show_version_update(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord

    login(identity_client)
    original = "没有变化的合成正文"
    record_id = _record(identity_session_factory, text=original)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)
    response = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record, text=original, confirmed="1"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("text_unchanged=1")
    detail = identity_client.get(response.headers["location"])
    assert "没有增加版本" in detail.text
    assert "正文已保存。正文版本已更新" not in detail.text


def test_commit_database_error_says_result_must_be_checked(
    identity_client: TestClient, identity_session_factory, initialized_owner, monkeypatch
) -> None:
    from sqlalchemy.exc import OperationalError

    from app.capture.models import SourceRecord

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)

    def fail_commit():
        raise OperationalError("UPDATE secret_sql", {}, RuntimeError("injected"))

    monkeypatch.setattr(
        identity_client.app.state.runtime,
        "session_factory",
        lambda: _FailingCommitSession(identity_session_factory, fail_commit),
    )
    response = identity_client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record, confirmed="1"),
    )
    assert response.status_code == 503
    assert "保存结果需要核对" in response.text
    assert f"/records/{record_id}" in response.text
    assert "secret_sql" not in response.text


class _FailingCommitSession:
    def __init__(self, factory, fail_commit) -> None:
        self._session = factory()
        self._fail_commit = fail_commit

    def __enter__(self):
        self._session.__enter__()
        return self

    def __exit__(self, *args):
        return self._session.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self._session, name)

    def commit(self):
        self._fail_commit()


def test_edit_post_requires_csrf_and_other_owner_returns_404(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.capture.models import SourceRecord
    from app.db.models import AppUser

    login(identity_client)
    record_id = _record(identity_session_factory)
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(identity_client, record_id)
    no_csrf = _edit_data(csrf, form_key, record, confirmed="1")
    no_csrf.pop("csrf_token")
    forbidden = identity_client.post(f"/records/{record_id}/edit/confirm", data=no_csrf)
    assert forbidden.status_code == 403

    with identity_session_factory() as session:
        session.add(AppUser(id="owner_other_web_edit", status="ACTIVE"))
        session.flush()
        other = CaptureService(session).create_text_record(
            owner_id="owner_other_web_edit", text="他人不可编辑", form_key="other-web-edit"
        )
        session.commit()
        other_id = other.id

    assert identity_client.get(f"/records/{other_id}/edit").status_code == 404
    assert identity_client.post(
        f"/records/{other_id}/edit/preview",
        data=_edit_data(csrf, form_key, record),
    ).status_code == 404


def test_edit_and_search_access_logs_exclude_text_query_and_tokens(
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
    secret_text = "SENSITIVE_EDIT_BODY_合成内容"
    record_id = _record(identity_session_factory, text=secret_text)
    with identity_session_factory() as session:
        from app.capture.models import SourceRecord

        record = session.get(SourceRecord, record_id)
    csrf, form_key = _edit_form(client, record_id)
    response = client.post(
        f"/records/{record_id}/edit/confirm",
        data=_edit_data(csrf, form_key, record, text="ANOTHER_SECRET_EDIT_BODY", confirmed="1"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    query = "SENSITIVE_SEARCH_QUERY"
    assert client.get("/search", params={"q": query}).status_code == 200

    logs = stream.getvalue()
    assert secret_text not in logs
    assert "ANOTHER_SECRET_EDIT_BODY" not in logs
    assert query not in logs
    assert form_key not in logs
    assert csrf not in logs
    assert "SENSITIVE_SEARCH_QUERY" not in logs
    assert '"query"' not in logs


def test_edit_page_escapes_html_and_detail_links_to_editor(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    payload = "<script>window.__edit_xss__=1</script>"
    record_id = _record(identity_session_factory, text=payload)
    detail = identity_client.get(f"/records/{record_id}")
    assert f'href="/records/{record_id}/edit"' in detail.text
    editor = identity_client.get(f"/records/{record_id}/edit")
    assert "<script>window.__edit_xss__=1</script>" not in editor.text
    assert "&lt;script&gt;" in editor.text
