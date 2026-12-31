from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.security.redaction import PayloadSecurityError, assert_safe_metadata_payload
from tests.exports.test_export_service import make_archive
from tests.identity.conftest import login_authenticated


def test_security_headers_and_truthful_privacy_page(identity_client, initialized_owner):
    csrf = login_authenticated(identity_client)
    assert csrf
    response = identity_client.get("/settings/privacy")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "unsafe-inline" not in csp
    assert "数据库、备份和导出 ZIP 未做静态加密" in response.text
    assert "敏感页面空闲超时后锁定当前浏览器会话" in response.text
    assert "当前配置约 180 分钟（3 小时）无页面访问后锁定" in response.text
    assert "锁定期间的写操作不会执行" in response.text
    assert "尚未启用日志文件 90 天自动清理" in response.text
    assert "不是 Windows 账户锁或磁盘加密" in response.text
    assert "不提供隐藏入口、生物识别或独立私密空间" in response.text
    assert "没有完整的异常行为风控、语义注入识别、危机识别" in response.text


def test_notification_payload_allowlist_blocks_text_and_secrets():
    allowed = {"job_id", "status", "counts", "error_code", "unknown_outcome"}
    assert_safe_metadata_payload(
        {"job_id": "j1", "status": "SUCCEEDED", "counts": {"DONE": 1}},
        allowed_top_level=allowed,
    )
    for payload in (
        {"job_id": "j1", "source_text": "私人内容"},
        {"job_id": "j1", "error": "Bearer abcdefghijklmnop"},
        {"job_id": "j1", "extra": {"nested": "x"}},
        {"job_id": "j1", "status": "sk-abcdefghijklmnop"},
    ):
        with pytest.raises(PayloadSecurityError):
            assert_safe_metadata_payload(payload, allowed_top_level=allowed)


def test_outbox_marks_unsafe_payload_failed_without_calling_sink(session_factory, owner_id):
    from app.jobs.models import NotificationOutbox
    from app.jobs.notifications import OutboxDispatcher
    from app.jobs.service import JobService
    from tests.jobs.factories import make_confirmed_grant

    calls = []
    with session_factory() as session:
        grant = make_confirmed_grant(session, owner_id)
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=2, idempotency_key="unsafe-notification"
        )
        event = NotificationOutbox(
            id="n-safe-test", job_id=job.id, event_type="JOB_FINISHED",
            payload_json={"job_id": job.id, "source_text": "不应外发的秘密"},
            status="PENDING", attempt_count=0,
            created_at=datetime.now(timezone.utc),
        )
        session.add(event)
        session.commit()
    dispatcher = OutboxDispatcher(session_factory, lambda payload: calls.append(payload), max_attempts=3)
    assert dispatcher.dispatch_one() == "n-safe-test"
    assert calls == []
    with session_factory() as session:
        event = session.get(NotificationOutbox, "n-safe-test")
        assert event.status == "FAILED"
        assert event.last_error == "PAYLOAD_FIELD_NOT_ALLOWED"


def test_bulk_delete_rate_limit_and_idempotent_replay(session_factory, owner_id, tmp_path):
    from app.deletion.service import DeletionError, DeletionScope, DeletionService
    from tests.grants.factories import create_record

    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    with session_factory() as session:
        records = [create_record(session, owner_id, text=f"频率限制 {i}") for i in range(11)]
        session.commit()
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=tmp_path,
            clock=lambda: now,
        )
        first = None
        for index in range(10):
            scope = DeletionScope("RECORDS", record_ids=(records[index].id,), mode="RECORD")
            operation = service.execute(owner_id, scope, f"rate-{index}")
            if first is None:
                first = (scope, operation)
            session.commit()
        replay = service.execute(owner_id, first[0], "rate-0")
        assert replay.id == first[1].id
        with pytest.raises(DeletionError) as caught:
            service.execute(
                owner_id,
                DeletionScope("RECORDS", record_ids=(records[10].id,), mode="RECORD"),
                "rate-11",
            )
        assert caught.value.code == "BULK_OPERATION_RATE_LIMITED"
        assert records[10].deleted_at is None
        later = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=tmp_path,
            clock=lambda: now + timedelta(seconds=61),
        )
        operation = later.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(records[10].id,), mode="RECORD"),
            "rate-after-window",
        )
        assert operation.record_count == 1


def test_job_detail_has_prompt_metadata_without_prompt_or_response(
    identity_client, identity_session_factory, initialized_owner
):
    from app.db.base import new_uuid, utc_now
    from app.jobs.models import ModelCall
    from app.jobs.service import JobService
    from tests.jobs.factories import make_confirmed_grant

    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=2, idempotency_key="metadata-page"
        )
        item = job.items[0]
        now = utc_now()
        session.add(ModelCall(
            id=new_uuid(), job_id=job.id, item_id=item.id, attempt_no=1, call_id=new_uuid(),
            trace_id="trace-test", provider="fake", model="fake-model",
            prompt_id="memory.fact.extract", prompt_version="v1",
            prompt_sha256="a" * 64, schema_version="fact-candidate-v1",
            status="SUCCEEDED", input_tokens=12, output_tokens=34,
            latency_ms=56, started_at=now, finished_at=now,
        ))
        session.commit()
        job_id = job.id
    csrf = login_authenticated(identity_client)
    assert csrf
    response = identity_client.get(f"/analysis/jobs/{job_id}")
    assert response.status_code == 200
    assert "memory.fact.extract@v1" in response.text
    assert "aaaaaaaaaaaa…" in response.text
    assert "12 / 34" in response.text
    assert "56" in response.text
    from pathlib import Path

    from app.prompts.registry import PromptRegistry

    prompt_root = Path(__file__).resolve().parents[2] / "prompts"
    prompt_text = PromptRegistry(prompt_root).load_version(
        "memory.fact.extract", "v1"
    ).text
    assert prompt_text.strip() not in response.text
