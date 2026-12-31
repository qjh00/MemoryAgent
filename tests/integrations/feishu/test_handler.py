from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.capture.models import SourceRecord
from app.idempotency.models import IdempotencyRecord
from tests.integrations.feishu.conftest import FakeReplyClient
from tests.integrations.feishu.conftest import (
    SYNTHETIC_APP_ID,
    SYNTHETIC_CHAT_ID,
    SYNTHETIC_EVENT_ID,
    SYNTHETIC_MESSAGE_ID,
    SYNTHETIC_OPEN_ID,
)


def make_raw(
    *,
    message_id: str = SYNTHETIC_MESSAGE_ID,
    event_id: str = SYNTHETIC_EVENT_ID,
    text: str = "  飞书合成原文\n第二行  ",
    **changes,
):
    from tests.integrations.feishu.test_adapter import raw_event

    values = {
        "header__event_id": event_id,
        "event__message__message_id": message_id,
        "event__message__content": json.dumps({"text": text}, ensure_ascii=False),
    }
    values.update(changes)
    return raw_event(**values)


def build_handler(session_factory, settings, reply_client, stream, **kwargs):
    from app.integrations.feishu.handler import FeishuEventHandler

    return FeishuEventHandler(
        session_factory=session_factory,
        owner_id="owner_test_local",
        settings=settings,
        reply_client=reply_client,
        clock=lambda: datetime(2026, 12, 13, tzinfo=timezone.utc),
        log_stream=stream,
        **kwargs,
    )


def count_records(session_factory) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(SourceRecord))


def test_authorized_text_saves_exact_fields_and_replies_without_body(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    result = handler.handle_raw(make_raw())

    assert result.status == "SAVED"
    assert result.record_id
    assert count_records(identity_session_factory) == 1
    with identity_session_factory() as session:
        record = session.get(SourceRecord, result.record_id)
        assert record.owner_id == initialized_owner
        assert record.source_type == "FEISHU"
        assert record.source_connection_id == "feishu:default"
        assert record.platform_message_id == SYNTHETIC_MESSAGE_ID
        assert record.platform_event_id == SYNTHETIC_EVENT_ID
        assert record.current_text == "  飞书合成原文\n第二行  "
        assert record.record_kind == "UNCLASSIFIED"
        assert record.privacy_level == "NORMAL"
        assert record.event_time_precision == "UNKNOWN"

    assert len(reply_client.calls) == 1
    reply = reply_client.calls[0]["text"]
    assert "已保存" in reply
    assert result.record_id in reply
    assert "飞书合成原文" not in reply
    logs = feishu_log_stream.getvalue()
    assert "飞书合成原文" not in logs
    assert feishu_settings.feishu_app_secret not in logs
    assert SYNTHETIC_OPEN_ID not in logs
    assert SYNTHETIC_CHAT_ID not in logs
    assert SYNTHETIC_MESSAGE_ID not in logs
    assert SYNTHETIC_EVENT_ID not in logs


def test_same_message_with_new_event_id_is_idempotent(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    first = handler.handle_raw(make_raw(event_id="evt_delivery_one"))
    second = handler.handle_raw(make_raw(event_id="evt_delivery_two"))

    assert first.status == "SAVED"
    assert second.status == "ALREADY_SAVED"
    assert second.record_id == first.record_id
    assert count_records(identity_session_factory) == 1
    with identity_session_factory() as session:
        record = session.get(SourceRecord, first.record_id)
        assert record.platform_event_id == "evt_delivery_one"
        audits = session.scalars(
            select(IdempotencyRecord).where(IdempotencyRecord.response_body_ref == first.record_id)
        ).all()
        assert len(audits) == 1
    assert "未重复" in reply_client.calls[-1]["text"]


def test_two_distinct_message_ids_with_same_text_both_save(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    first = handler.handle_raw(make_raw(message_id="om_synthetic_same_text_a"))
    second = handler.handle_raw(make_raw(message_id="om_synthetic_same_text_b"))

    assert first.record_id != second.record_id
    assert count_records(identity_session_factory) == 2


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"header__app_id": "cli_other"}, "REJECTED"),
        ({"event__sender__sender_id__open_id": "ou_other"}, "REJECTED"),
        ({"event__message__chat_id": "oc_other"}, "REJECTED"),
        ({"event__message__chat_type": "group"}, "REJECTED"),
        ({"event__sender__sender_type": "bot"}, "REJECTED"),
    ],
)
def test_unauthorized_events_never_reach_capture_or_reply(
    identity_session_factory,
    initialized_owner,
    feishu_settings,
    reply_client,
    feishu_log_stream,
    changes,
    expected,
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    result = handler.handle_raw(make_raw(**changes))
    assert result.status == expected
    assert count_records(identity_session_factory) == 0
    assert reply_client.calls == []


def test_unauthorized_event_is_rejected_before_content_json_parsing(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    raw = make_raw(
        header__app_id="cli_other",
        event__message__content="{not-json-and-SENSITIVE_BODY",
    )
    result = handler.handle_raw(raw)
    assert result.status == "REJECTED"
    assert count_records(identity_session_factory) == 0
    assert reply_client.calls == []
    assert "SENSITIVE_BODY" not in feishu_log_stream.getvalue()


@pytest.mark.parametrize(
    ("text", "message_type"),
    [("", "text"), ("   \n\t", "text"), ("x" * 20001, "text"), ("{}", "image")],
)
def test_invalid_or_unsupported_text_does_not_save(
    identity_session_factory,
    initialized_owner,
    feishu_settings,
    reply_client,
    feishu_log_stream,
    text,
    message_type,
) -> None:
    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    result = handler.handle_raw(make_raw(text=text, event__message__message_type=message_type))
    assert result.status in {"INVALID_TEXT", "UNSUPPORTED"}
    assert count_records(identity_session_factory) == 0
    assert len(reply_client.calls) == 1
    if text.strip():
        assert text[:100] not in reply_client.calls[0]["text"]
    expected_not_saved = "也未保存其内容" if result.status == "UNSUPPORTED" else "本次未保存"
    assert expected_not_saved in reply_client.calls[0]["text"]


def test_database_failure_rolls_back_and_allows_same_message_retry(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream, monkeypatch
) -> None:
    from app.capture.service import CaptureService

    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    original = CaptureService.create_text_record
    calls = 0

    def fail_once(self, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("synthetic database failure SECRET_BODY")
        return original(self, **kwargs)

    monkeypatch.setattr(CaptureService, "create_text_record", fail_once)
    failed = handler.handle_raw(make_raw())
    assert failed.status == "FAILED"
    assert "已保存" not in reply_client.calls[-1]["text"]

    succeeded = handler.handle_raw(make_raw())
    assert succeeded.status == "SAVED"
    assert count_records(identity_session_factory) == 1
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(IdempotencyRecord)) == 1


def test_unknown_commit_outcome_returns_unknown_without_retry(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    handler = build_handler(
        identity_session_factory,
        feishu_settings,
        reply_client,
        feishu_log_stream,
        commit_outcome="UNKNOWN",
    )
    result = handler.handle_raw(make_raw())
    assert result.status == "UNKNOWN"
    assert "未确认" in reply_client.calls[0]["text"]
    assert "已保存到" not in reply_client.calls[0]["text"]


def test_commit_exception_is_classified_unknown_not_definite_failure(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream, monkeypatch
) -> None:
    from sqlalchemy.orm import Session

    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)

    def fail_commit(_session):
        raise RuntimeError("synthetic ambiguous commit outcome")

    monkeypatch.setattr(Session, "commit", fail_commit)
    result = handler.handle_raw(make_raw())
    assert result.status == "UNKNOWN"
    assert "未确认" in reply_client.calls[0]["text"]
    assert "synthetic ambiguous commit" not in feishu_log_stream.getvalue()


def test_reply_failure_does_not_roll_back_saved_record(
    identity_session_factory, initialized_owner, feishu_settings, feishu_log_stream
) -> None:
    from tests.integrations.feishu.conftest import FakeReplyClient

    failing_reply = FakeReplyClient(fail=True)
    handler = build_handler(identity_session_factory, feishu_settings, failing_reply, feishu_log_stream)
    result = handler.handle_raw(make_raw())
    assert result.status == "SAVED"
    assert result.reply_status == "FAILED"
    assert count_records(identity_session_factory) == 1
    assert "synthetic reply transport failure" not in feishu_log_stream.getvalue()


def test_concurrent_same_message_creates_at_most_one_record(
    identity_session_factory, initialized_owner, feishu_settings, feishu_log_stream
) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    results = []
    barrier = threading.Barrier(4)

    def process(index: int):
        client = FakeReplyClient()
        handler = build_handler(
            identity_session_factory, feishu_settings, client, feishu_log_stream
        )
        barrier.wait(timeout=10)
        result = handler.handle_raw(make_raw(event_id=f"evt_concurrent_{index}"))
        return result.status, result.record_id, len(client.calls)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(process, range(4)))

    assert count_records(identity_session_factory) == 1
    assert all(status in {"SAVED", "ALREADY_SAVED"} for status, _, _ in results)
    record_ids = {record_id for _, record_id, _ in results if record_id}
    assert len(record_ids) == 1


def test_settings_does_not_expose_feishu_secrets_or_claim_connected(
    identity_client, identity_settings, identity_session_factory, initialized_owner, clock
) -> None:
    from app.main import create_app
    from tests.identity.test_web_shell import login

    settings = identity_settings.model_copy(
        update={
            "feishu_enabled": True,
            "feishu_app_id": "cli_synthetic_secret_app",
            "feishu_app_secret": "synthetic-secret-must-not-render",
            "feishu_allowed_open_id": "ou_synthetic_secret_open_id",
            "feishu_allowed_chat_id": "oc_synthetic_secret_chat_id",
        }
    )
    client = TestClient(create_app(settings, session_factory=identity_session_factory, clock=clock))
    login(client)
    response = client.get("/settings")
    assert response.status_code == 200
    assert "真实长连接与账号权限待 G-B 验证" in response.text
    assert "已连接" not in response.text.replace("当前不显示“已连接”", "")
    assert settings.feishu_app_secret not in response.text
    assert settings.feishu_allowed_open_id not in response.text
    assert settings.feishu_allowed_chat_id not in response.text


def test_same_message_cannot_be_recreated_after_soft_delete(
    identity_session_factory, initialized_owner, feishu_settings, reply_client, feishu_log_stream
) -> None:
    from app.db.base import utc_now

    handler = build_handler(identity_session_factory, feishu_settings, reply_client, feishu_log_stream)
    first = handler.handle_raw(make_raw())
    with identity_session_factory() as session:
        record = session.get(SourceRecord, first.record_id)
        record.deleted_at = utc_now()
        session.commit()

    replay = handler.handle_raw(make_raw(event_id="evt_after_delete"))
    assert replay.status == "ALREADY_PROCESSED_DELETED"
    assert replay.record_id is None
    assert count_records(identity_session_factory) == 1
    assert first.record_id not in reply_client.calls[-1]["text"]
