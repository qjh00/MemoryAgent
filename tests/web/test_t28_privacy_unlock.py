from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone

from app.audit.models import AuditLog
from app.capture.models import SourceRecord
from app.exports.service import ExportScope, ExportService
from app.identity.models import AuthSession
from tests.identity.conftest import (
    TEST_OWNER_ID,
    TEST_PASSWORD,
    login_authenticated,
    read_csrf,
)

CSRF_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')


def _strict_record(
    session_factory,
    *,
    record_id: str,
    text: str,
    record_kind: str = "MEMORY",
    memory_category: str = "DAILY_NOTE",
) -> str:
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    with session_factory() as session:
        session.add(SourceRecord(
            id=record_id,
            owner_id=TEST_OWNER_ID,
            source_type="WEB",
            record_kind=record_kind,
            memory_category=memory_category,
            privacy_level="STRICT",
            current_text=text,
            content_hash=hashlib.sha256(record_id.encode("utf-8")).hexdigest(),
            content_version=1,
            version=1,
            received_at=now,
            record_date="2026-12-30",
            record_timezone="Asia/Shanghai",
            created_at=now,
            updated_at=now,
        ))
        session.commit()
    return record_id


def _unlock(identity_client, csrf: str, password: str = TEST_PASSWORD):
    return identity_client.post(
        "/manage/privacy/unlock",
        data={"csrf_token": csrf, "password": password},
        follow_redirects=False,
    )


def test_privacy_page_locks_all_content_and_sets_no_store(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    _strict_record(
        identity_session_factory,
        record_id="strict-daily-lock",
        text="严格私密日记：LOCK-DAILY-SECRET",
        memory_category="DAILY_NOTE",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-recall-lock",
        text="严格私密回忆：LOCK-RECALL-SECRET",
        memory_category="RECALL",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-knowledge-lock",
        text="严格私密知识：LOCK-KNOWLEDGE-SECRET",
        record_kind="KNOWLEDGE",
        memory_category=None,
    )

    response = identity_client.get("/manage/privacy")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    assert 'action="/manage/privacy/unlock"' in response.text
    assert 'name="password"' in response.text
    assert 'name="confirm_unstrict"' not in response.text
    assert 'name="kind"' not in response.text
    assert "LOCK-DAILY-SECRET" not in response.text
    assert "LOCK-RECALL-SECRET" not in response.text
    assert "LOCK-KNOWLEDGE-SECRET" not in response.text
    with identity_session_factory() as session:
        session_row = session.query(AuthSession).one()
        assert session_row.privacy_unlocked_at is None


def test_privacy_unlock_password_gate_filters_and_categories(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    _strict_record(
        identity_session_factory,
        record_id="strict-daily",
        text="严格私密日记：DAILY-SECRET",
        memory_category="DAILY_NOTE",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-recall",
        text="严格私密回忆：RECALL-SECRET",
        memory_category="RECALL",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-knowledge",
        text="严格私密知识：KNOWLEDGE-SECRET",
        record_kind="KNOWLEDGE",
        memory_category=None,
    )

    locked_page = identity_client.get("/manage/privacy")
    csrf = read_csrf(locked_page.text)
    wrong = _unlock(identity_client, csrf, "wrong-password")
    assert wrong.status_code == 401
    assert wrong.headers["cache-control"] == "no-store"
    assert wrong.headers["pragma"] == "no-cache"
    assert "密码不正确" in wrong.text
    assert "DAILY-SECRET" not in wrong.text
    with identity_session_factory() as session:
        assert session.query(AuthSession).one().privacy_unlocked_at is None
        assert session.query(AuditLog).filter_by(action="PRIVACY_UNLOCKED").count() == 0

    unlocked = _unlock(identity_client, csrf)
    assert unlocked.status_code == 303
    assert unlocked.headers["location"] == "/manage/privacy"
    assert unlocked.headers["cache-control"] == "no-store"
    assert unlocked.headers["pragma"] == "no-cache"
    with identity_session_factory() as session:
        unlocked_at = session.query(AuthSession).one().privacy_unlocked_at
        assert unlocked_at is not None
        audit = session.query(AuditLog).filter_by(action="PRIVACY_UNLOCKED").one()
        assert audit.owner_id == TEST_OWNER_ID
        assert "password" not in str(audit.metadata_json)

    all_page = identity_client.get("/manage/privacy")
    assert all_page.status_code == 200
    assert all_page.headers["cache-control"] == "no-store"
    assert "DAILY-SECRET" in all_page.text
    assert "RECALL-SECRET" in all_page.text
    assert "KNOWLEDGE-SECRET" in all_page.text
    assert 'name="kind"' in all_page.text
    assert 'name="confirm_unstrict"' in all_page.text
    assert 'action="/manage/privacy/lock"' in all_page.text

    daily = identity_client.get("/manage/privacy", params={"kind": "daily"})
    assert "DAILY-SECRET" in daily.text
    assert "RECALL-SECRET" not in daily.text
    assert "KNOWLEDGE-SECRET" not in daily.text

    recall = identity_client.get("/manage/privacy", params={"kind": "recall"})
    assert "RECALL-SECRET" in recall.text
    assert "DAILY-SECRET" not in recall.text
    assert "KNOWLEDGE-SECRET" not in recall.text

    knowledge = identity_client.get("/manage/privacy", params={"kind": "knowledge"})
    assert "KNOWLEDGE-SECRET" in knowledge.text
    assert "DAILY-SECRET" not in knowledge.text
    assert "RECALL-SECRET" not in knowledge.text

    invalid = identity_client.get("/manage/privacy", params={"kind": "secret"})
    assert invalid.status_code == 422


def test_privacy_lock_clears_unlock_timestamp(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    _strict_record(
        identity_session_factory,
        record_id="strict-lock-action",
        text="LOCK-ACTION-SECRET",
    )
    page = identity_client.get("/manage/privacy")
    csrf = read_csrf(page.text)
    assert _unlock(identity_client, csrf).status_code == 303

    unlocked_page = identity_client.get("/manage/privacy")
    assert "LOCK-ACTION-SECRET" in unlocked_page.text
    lock_csrf = read_csrf(unlocked_page.text)
    locked = identity_client.post(
        "/manage/privacy/lock",
        data={"csrf_token": lock_csrf},
        follow_redirects=False,
    )
    assert locked.status_code == 303
    assert locked.headers["location"] == "/manage/privacy"
    assert locked.headers["cache-control"] == "no-store"
    assert locked.headers["pragma"] == "no-cache"

    after_lock = identity_client.get("/manage/privacy")
    assert after_lock.status_code == 200
    assert "LOCK-ACTION-SECRET" not in after_lock.text
    assert 'action="/manage/privacy/unlock"' in after_lock.text
    with identity_session_factory() as session:
        assert session.query(AuthSession).one().privacy_unlocked_at is None
        assert session.query(AuditLog).filter_by(action="PRIVACY_LOCKED").count() == 1


def test_unstrict_requires_unlock_and_explicit_confirmation(
    identity_client, identity_session_factory, initialized_owner
):
    record_id = _strict_record(
        identity_session_factory,
        record_id="strict-unstrict",
        text="UNSTRICT-SECRET",
    )
    login_authenticated(identity_client)
    page = identity_client.get("/manage/privacy")
    csrf = read_csrf(page.text)

    locked_attempt = identity_client.post(
        f"/manage/privacy/{record_id}/unstrict",
        data={
            "csrf_token": csrf,
            "confirm_unstrict": "on",
            "expected_version": "1",
        },
        follow_redirects=False,
    )
    assert locked_attempt.status_code == 403
    assert locked_attempt.headers["cache-control"] == "no-store"
    assert locked_attempt.headers["pragma"] == "no-cache"
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).privacy_level == "STRICT"

    assert _unlock(identity_client, csrf).status_code == 303
    unlocked_page = identity_client.get("/manage/privacy")
    unlocked_csrf = read_csrf(unlocked_page.text)

    missing_confirm = identity_client.post(
        f"/manage/privacy/{record_id}/unstrict",
        data={"csrf_token": unlocked_csrf, "expected_version": "1"},
        follow_redirects=False,
    )
    assert missing_confirm.status_code == 400
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).privacy_level == "STRICT"

    confirmed = identity_client.post(
        f"/manage/privacy/{record_id}/unstrict",
        data={
            "csrf_token": unlocked_csrf,
            "confirm_unstrict": "on",
            "expected_version": "1",
        },
        follow_redirects=False,
    )
    assert confirmed.status_code == 303
    assert confirmed.headers["location"] == "/manage/privacy"
    assert confirmed.headers["cache-control"] == "no-store"
    assert confirmed.headers["pragma"] == "no-cache"
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
        assert record.privacy_level == "NORMAL"
        audit = session.query(AuditLog).filter_by(
            action="RECORD_PRIVACY_CHANGED", entity_id=record_id
        ).one()
        assert audit.metadata_json["privacy_level"] == "NORMAL"
        assert audit.metadata_json["previous_privacy"] == "STRICT"

    after = identity_client.get("/manage/privacy")
    assert "UNSTRICT-SECRET" not in after.text


def test_old_per_record_reveal_route_is_removed(
    identity_client, identity_session_factory, initialized_owner
):
    record_id = _strict_record(
        identity_session_factory,
        record_id="strict-reveal-removed",
        text="REVEAL-ROUTE-SECRET",
    )
    login_authenticated(identity_client)
    page = identity_client.get("/manage/privacy")
    csrf = read_csrf(page.text)

    response = identity_client.post(
        f"/manage/privacy/{record_id}/reveal",
        data={"csrf_token": csrf, "password": TEST_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 404
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).privacy_level == "STRICT"


def test_logout_clears_privacy_unlock_and_revokes_session(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    page = identity_client.get("/manage/privacy")
    csrf = read_csrf(page.text)
    assert _unlock(identity_client, csrf).status_code == 303

    logout_page = identity_client.get("/settings")
    logout_csrf = read_csrf(logout_page.text)
    logout = identity_client.post(
        "/logout", data={"csrf_token": logout_csrf}, follow_redirects=False
    )
    assert logout.status_code == 303
    privacy = identity_client.get("/manage/privacy", follow_redirects=False)
    assert privacy.status_code == 303
    assert privacy.headers["location"].startswith("/login")
    with identity_session_factory() as session:
        row = session.query(AuthSession).one()
        assert row.privacy_unlocked_at is None
        assert row.revoked_at is not None


def test_idle_lock_clears_privacy_unlock(
    identity_client, identity_session_factory, initialized_owner, clock
):
    login_authenticated(identity_client)
    page = identity_client.get("/manage/privacy")
    csrf = read_csrf(page.text)
    assert _unlock(identity_client, csrf).status_code == 303

    with identity_session_factory() as session:
        row = session.query(AuthSession).one()
        row.last_seen_at = clock.now - timedelta(hours=4)
        session.commit()

    response = identity_client.get("/manage/privacy", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/unlock")
    assert "next=%2Fmanage%2Fprivacy" in response.headers["location"]
    with identity_session_factory() as session:
        assert session.query(AuthSession).one().privacy_unlocked_at is None


def test_strict_records_remain_excluded_from_other_read_pages(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    secrets = {
        "daily": "EXCLUSION-DAILY-SECRET",
        "recall": "EXCLUSION-RECALL-SECRET",
        "knowledge": "EXCLUSION-KNOWLEDGE-SECRET",
    }
    _strict_record(
        identity_session_factory,
        record_id="strict-exclusion-daily",
        text=secrets["daily"],
        memory_category="DAILY_NOTE",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-exclusion-recall",
        text=secrets["recall"],
        memory_category="RECALL",
    )
    _strict_record(
        identity_session_factory,
        record_id="strict-exclusion-knowledge",
        text=secrets["knowledge"],
        record_kind="KNOWLEDGE",
        memory_category=None,
    )

    paths = (
        "/organize/classify",
        "/organize/daily",
        "/organize/recall",
        "/organize/knowledge",
        "/display/daily",
        "/display/recall",
        "/display/knowledge",
        "/life/people",
        "/life/biography",
    )
    for path in paths:
        response = identity_client.get(path)
        assert response.status_code == 200, path
        for secret in secrets.values():
            assert secret not in response.text, path


def test_strict_records_are_excluded_from_day_export_scope(
    identity_session_factory, initialized_owner, tmp_path
):
    strict_id = _strict_record(
        identity_session_factory,
        record_id="strict-export-day",
        text="EXPORT-STRICT-SECRET",
    )
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    with identity_session_factory() as session:
        session.add(SourceRecord(
            id="normal-export-day",
            owner_id=TEST_OWNER_ID,
            source_type="WEB",
            record_kind="MEMORY",
            memory_category="DAILY_NOTE",
            privacy_level="NORMAL",
            current_text="EXPORT-NORMAL-VISIBLE",
            content_hash=hashlib.sha256(b"normal-export-day").hexdigest(),
            content_version=1,
            version=1,
            received_at=now,
            record_date="2026-12-30",
            record_timezone="Asia/Shanghai",
            created_at=now,
            updated_at=now,
        ))
        session.commit()

    with identity_session_factory() as session:
        records = ExportService(session, export_root=tmp_path).resolve_records(
            TEST_OWNER_ID,
            ExportScope(scope_type="DAY", record_day=date(2026, 12, 30)),
        )

    ids = {record.id for record in records}
    assert "normal-export-day" in ids
    assert strict_id not in ids
