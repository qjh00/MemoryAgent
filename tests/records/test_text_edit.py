from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.audit.models import AuditLog
from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.versioning import VersionConflictError
from tests.identity.conftest import TEST_OWNER_ID


def _create(session, *, clock=None, text: str = "原始合成正文", key: str = "create-1", **kwargs):
    return CaptureService(session, clock=clock).create_text_record(
        owner_id=TEST_OWNER_ID, text=text, form_key=key, **kwargs
    )


def _edit(session, record, **overrides):
    from app.records.update import RecordUpdateService

    values = {
        "owner_id": TEST_OWNER_ID,
        "record_id": record.id,
        "expected_version": record.version,
        "expected_content_version": record.content_version,
        "text": "修改后的合成正文",
        "form_key": "edit-key-1",
    }
    values.update(overrides)
    return RecordUpdateService(session).update_text(**values).record


def test_text_update_changes_only_content_versions_and_hash(
    identity_session_factory, clock
) -> None:
    with identity_session_factory() as session:
        record = _create(session, clock=clock)
        session.commit()
        record_id = record.id
        original_received = record.received_at
        original_date = record.record_date
        original_source = record.source_type

        updated = _edit(session, record, text="  第二行保留\n首尾空格  ")
        session.commit()

        assert updated.current_text == "  第二行保留\n首尾空格  "
        assert updated.content_version == 2
        assert updated.version == 2
        assert updated.content_hash == __import__("hashlib").sha256(
            "  第二行保留\n首尾空格  ".encode("utf-8")
        ).hexdigest()
        assert updated.received_at == original_received
        assert updated.record_date == original_date == "2026-12-13"
        assert updated.source_type == original_source == "WEB"

        audit = session.scalar(
            select(AuditLog).where(AuditLog.action == "RECORD_TEXT_CHANGED")
        )
        assert audit is not None
        assert audit.metadata_json["version"] == 2
        assert audit.metadata_json["content_version"] == 2
        assert audit.metadata_json["previous_content_version"] == 1
        assert "原始合成正文" not in str(audit.metadata_json)
        assert "修改后的合成正文" not in str(audit.metadata_json)


def test_metadata_update_does_not_increment_content_version(identity_session_factory) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        CaptureService(session).update_metadata(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=1,
            record_kind="MEMORY",
            privacy_level="NORMAL",
            event_time_precision="FUZZY",
            event_time_value=None,
            event_time_text="大约小学",
        )
        session.commit()
        updated = session.get(SourceRecord, record.id)
        assert updated.version == 2
        assert updated.content_version == 1
        assert updated.content_hash == record.content_hash


def test_same_text_is_noop_and_does_not_add_audit(identity_session_factory) -> None:
    with identity_session_factory() as session:
        record = _create(session, text="完全相同的正文")
        updated = _edit(session, record, text="完全相同的正文")
        session.commit()
        assert updated.version == 1
        assert updated.content_version == 1
        assert session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "RECORD_TEXT_CHANGED"
            )
        ) == 0


@pytest.mark.parametrize("text", ["", "   \n  ", "x" * 20001])
def test_invalid_text_does_not_change_record(identity_session_factory, text: str) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        session.commit()
        with pytest.raises(ValueError):
            _edit(session, record, text=text)
        session.rollback()
        unchanged = session.get(SourceRecord, record.id)
        assert unchanged.current_text == "原始合成正文"
        assert unchanged.version == 1
        assert unchanged.content_version == 1


def test_stale_metadata_version_or_content_version_conflicts(identity_session_factory) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        CaptureService(session).update_metadata(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=1,
            record_kind="MEMORY",
            privacy_level="NORMAL",
            event_time_precision="UNKNOWN",
            event_time_value=None,
            event_time_text=None,
        )
        session.commit()

        with pytest.raises(VersionConflictError):
            _edit(session, record, expected_version=1, expected_content_version=1)
        session.rollback()
        assert session.get(SourceRecord, record.id).content_version == 1

        with pytest.raises(VersionConflictError):
            _edit(
                session,
                record,
                expected_version=2,
                expected_content_version=0,
                form_key="edit-key-2",
            )
        session.rollback()


def test_two_interleaved_updates_only_first_wins(identity_session_factory) -> None:
    with identity_session_factory() as first:
        record = _create(first)
        first.commit()
        record_id = record.id

    with identity_session_factory() as first, identity_session_factory() as second:
        first_record = first.get(SourceRecord, record_id)
        second_record = second.get(SourceRecord, record_id)
        _edit(first, first_record, text="先保存的正文", form_key="first-edit")
        first.commit()

        with pytest.raises(VersionConflictError):
            _edit(second, second_record, text="后保存的旧版本正文", form_key="second-edit")
        second.rollback()

    with identity_session_factory() as check:
        final = check.get(SourceRecord, record_id)
        assert final.current_text == "先保存的正文"
        assert final.version == 2
        assert final.content_version == 2


def test_same_completed_form_key_replays_without_second_increment(
    identity_session_factory,
) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        _edit(session, record, text="只保存一次", form_key="repeat-edit")
        session.commit()
        record_id = record.id

    with identity_session_factory() as session:
        current = session.get(SourceRecord, record_id)
        replayed = _edit(
            session,
            current,
            expected_version=1,
            expected_content_version=1,
            text="只保存一次",
            form_key="repeat-edit",
        )
        session.commit()
        assert replayed.version == 2
        assert replayed.content_version == 2
        assert session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "RECORD_TEXT_CHANGED"
            )
        ) == 1


def test_replay_after_later_metadata_change_does_not_compare_stale_versions(
    identity_session_factory,
) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        _edit(session, record, text="正文先修改", form_key="replay-later")
        CaptureService(session).update_metadata(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=2,
            record_kind="KNOWLEDGE",
            privacy_level="NORMAL",
            event_time_precision="UNKNOWN",
            event_time_value=None,
            event_time_text=None,
        )
        session.commit()
        record_id = record.id

    with identity_session_factory() as session:
        current = session.get(SourceRecord, record_id)
        replayed = _edit(
            session,
            current,
            expected_version=1,
            expected_content_version=1,
            text="正文先修改",
            form_key="replay-later",
        )
        session.commit()
        assert replayed.version == 3
        assert replayed.content_version == 2
        assert replayed.record_kind == "KNOWLEDGE"


def test_same_form_key_with_different_text_conflicts(identity_session_factory) -> None:
    from app.capture.service import FormKeyReusedError

    with identity_session_factory() as session:
        record = _create(session)
        _edit(session, record, text="第一次请求", form_key="same-edit-key")
        session.commit()
        with pytest.raises(FormKeyReusedError):
            _edit(session, record, text="不同请求", form_key="same-edit-key")
        session.rollback()


def test_conflict_rolls_back_idempotency_reservation_for_retry(
    identity_session_factory,
) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        session.commit()
        with pytest.raises(VersionConflictError):
            _edit(
                session,
                record,
                expected_version=99,
                text="第一次过期提交",
                form_key="retry-after-conflict",
            )
        session.rollback()

        current = session.get(SourceRecord, record.id)
        updated = _edit(
            session,
            current,
            expected_version=1,
            expected_content_version=1,
            text="修正版本后的提交",
            form_key="retry-after-conflict",
        )
        session.commit()
        assert updated.content_version == 2
        assert updated.current_text == "修正版本后的提交"


@pytest.mark.parametrize("bad_version", [True, False, 0, -1, 1.0, "1"])
def test_invalid_expected_content_version_is_rejected(
    identity_session_factory, bad_version
) -> None:
    with identity_session_factory() as session:
        record = _create(session)
        session.commit()
        with pytest.raises((ValueError, VersionConflictError)):
            _edit(
                session,
                record,
                expected_content_version=bad_version,
                form_key=f"bad-content-{bad_version}",
            )
        session.rollback()


def test_other_owner_and_deleted_record_cannot_edit(identity_session_factory) -> None:
    from app.capture.service import RecordNotFoundError
    from app.db.models import AppUser

    with identity_session_factory() as session:
        session.add(AppUser(id="owner_other_t06", status="ACTIVE"))
        record = _create(session)
        session.commit()
        with pytest.raises(RecordNotFoundError):
            _edit(session, record, owner_id="owner_other_t06", form_key="other-owner-edit")
        session.rollback()

        record.deleted_at = datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)
        session.commit()
        with pytest.raises(RecordNotFoundError):
            _edit(session, record, form_key="deleted-edit")
        session.rollback()
