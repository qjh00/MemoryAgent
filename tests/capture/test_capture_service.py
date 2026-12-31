from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.identity.conftest import TEST_OWNER_ID


def _create(service, text="合成记录：今天想起小学时的一件事。", key="form-key-1", **kwargs):
    return service.create_text_record(
        owner_id=TEST_OWNER_ID,
        text=text,
        form_key=key,
        **kwargs,
    )


def test_create_preserves_text_and_computes_utc8_record_date(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService

    received = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)
    with identity_session_factory() as session:
        service = CaptureService(session, clock=lambda: received)
        record = _create(service, text="  前后空格与\n换行必须保留  ")
        session.commit()
        assert record.current_text == "  前后空格与\n换行必须保留  "
        assert record.record_kind == "UNCLASSIFIED"
        assert record.privacy_level == "NORMAL"
        assert record.content_version == 1
        assert record.version == 1
        assert record.received_at == received
        assert record.record_date == "2026-12-14"
        assert record.record_timezone == "Asia/Shanghai"
        assert record.event_time_precision == "UNKNOWN"
        assert record.event_time_value is None
        assert record.event_time_status == "NONE"
        assert len(record.content_hash) == 64


def test_record_date_boundary_is_utc8_not_local(identity_session_factory, initialized_owner) -> None:
    from app.capture.time import record_date_for

    assert record_date_for(datetime(2026, 12, 13, 15, 59, tzinfo=timezone.utc)) == "2026-12-13"
    assert record_date_for(datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)) == "2026-12-14"
    with pytest.raises(ValueError):
        record_date_for(datetime(2026, 12, 13, 16, 0))


@pytest.mark.parametrize("text", ["", "   \n\t  ", "x" * 20001])
def test_empty_blank_and_overlong_text_rejected_without_record(
    identity_session_factory, initialized_owner, text
) -> None:
    from sqlalchemy import func, select

    from app.capture.models import SourceRecord
    from app.capture.service import CaptureService, TextValidationError

    with identity_session_factory() as session:
        service = CaptureService(session, max_text_chars=20000)
        with pytest.raises(TextValidationError):
            _create(service, text=text)
        session.rollback()
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0


def test_exactly_20000_characters_is_accepted(identity_session_factory, initialized_owner) -> None:
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        record = _create(CaptureService(session), text="记" * 20000)
        session.commit()
        assert len(record.current_text) == 20000


def test_same_text_with_different_form_keys_creates_two_records(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        service = CaptureService(session)
        first = _create(service, key="form-a")
        second = _create(service, key="form-b")
        session.commit()
        assert first.id != second.id


def test_same_form_key_and_payload_replays_same_record(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        service = CaptureService(session)
        first = _create(service, key="same-form")
        session.commit()
        second = _create(service, key="same-form")
        assert second.id == first.id
        assert second.version == 1


def test_same_form_key_with_different_payload_conflicts(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService, FormKeyReusedError

    with identity_session_factory() as session:
        service = CaptureService(session)
        _create(service, text="第一条合成正文", key="same-form")
        session.commit()
        with pytest.raises(FormKeyReusedError):
            _create(service, text="不同的合成正文", key="same-form")


@pytest.mark.parametrize(
    "changes",
    [
        {"record_kind": "KNOWLEDGE"},
        {
            "source_type": "FEISHU",
            "source_connection_id": "feishu:default",
            "platform_message_id": "om_synthetic_dimension",
        },
        {"privacy_level": "STRICT"},
        {"event_time_precision": "YEAR", "event_time_value": "2010"},
    ],
)
def test_same_form_key_rejects_any_different_request_dimension(
    identity_session_factory, initialized_owner, changes
) -> None:
    from app.capture.service import CaptureService, FormKeyReusedError

    with identity_session_factory() as session:
        service = CaptureService(session)
        _create(service, key="dimension-form")
        session.commit()
        with pytest.raises(FormKeyReusedError):
            _create(service, key="dimension-form", **changes)


def test_feishu_source_requires_message_reference_and_web_rejects_it(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService, CaptureValidationError

    with identity_session_factory() as session:
        service = CaptureService(session)
        with pytest.raises(CaptureValidationError):
            _create(service, key="missing-message-ref", source_type="FEISHU")
        with pytest.raises(CaptureValidationError):
            _create(
                service,
                key="web-with-message-ref",
                platform_message_id="om_synthetic_web_forbidden",
            )


def test_metadata_kind_privacy_and_event_time_use_optimistic_version(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        service = CaptureService(session)
        record = _create(service, key="metadata-form")
        session.commit()
        updated = service.update_metadata(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=1,
            record_kind="MEMORY",
            privacy_level="STRICT",
            event_time_precision="DATE",
            event_time_value="2010-05-01",
            event_time_text="那天是周末",
        )
        session.commit()
        assert updated.version == 2
        assert updated.record_kind == "MEMORY"
        assert updated.privacy_level == "STRICT"
        assert updated.event_time_precision == "DATE"
        assert updated.event_time_value == "2010-05-01"
        assert updated.event_time_status == "USER_CONFIRMED"
        assert updated.current_text == record.current_text
        assert updated.content_version == 1

        with pytest.raises(Exception) as exc_info:
            service.update_metadata(
                owner_id=TEST_OWNER_ID,
                record_id=record.id,
                expected_version=1,
                record_kind="KNOWLEDGE",
                privacy_level="NORMAL",
                event_time_precision="UNKNOWN",
                event_time_value=None,
                event_time_text=None,
            )
        assert type(exc_info.value).__name__ == "VersionConflictError"


def test_invalid_event_time_does_not_change_record(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService, EventTimeValidationError

    with identity_session_factory() as session:
        service = CaptureService(session)
        record = _create(service, key="time-form")
        session.commit()
        with pytest.raises(EventTimeValidationError):
            service.update_metadata(
                owner_id=TEST_OWNER_ID,
                record_id=record.id,
                expected_version=1,
                record_kind="UNCLASSIFIED",
                privacy_level="NORMAL",
                event_time_precision="DATE",
                event_time_value="2010-02-30",
                event_time_text=None,
            )
        session.rollback()
        unchanged = service.get_owned_record(TEST_OWNER_ID, record.id)
        assert unchanged.event_time_precision == "UNKNOWN"
        assert unchanged.version == 1


def test_in_progress_idempotency_reservation_is_not_reported_as_success(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService
    from app.idempotency.service import IdempotencyInProgressError, IdempotencyService

    with identity_session_factory() as session:
        service = CaptureService(session)
        request_hash = service._request_hash(
            "处理中正文", "NORMAL", "UNKNOWN", None, None
        )
        IdempotencyService(session).reserve(TEST_OWNER_ID, "in-progress-form", request_hash)
        session.commit()
        with pytest.raises(IdempotencyInProgressError):
            _create(service, text="处理中正文", key="in-progress-form")


def test_failed_create_rolls_back_reservation_and_can_retry_same_key(
    identity_session_factory, initialized_owner, monkeypatch
) -> None:
    from app.capture.service import CaptureService
    from app.idempotency.service import IdempotencyService

    with identity_session_factory() as session:
        service = CaptureService(session)

        def fail_audit(**_kwargs):
            raise RuntimeError("synthetic audit write failure")

        monkeypatch.setattr(service.audit, "record", fail_audit)
        with pytest.raises(RuntimeError):
            _create(service, key="rollback-form")
        session.rollback()
        assert IdempotencyService(session).find(TEST_OWNER_ID, "rollback-form") is None

        monkeypatch.undo()
        record = _create(service, key="rollback-form")
        session.commit()
        assert record.id


def test_database_rejects_partial_or_uppercase_content_hash(
    identity_session_factory, initialized_owner
) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.capture.models import SourceRecord
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        record = _create(CaptureService(session), key="valid-hash-source")
        session.flush()
        for invalid_hash in ("a" * 63 + "Z", "g" * 64, "A" * 64, "a" * 63):
            with pytest.raises(IntegrityError):
                with session.begin_nested():
                    session.add(
                        SourceRecord(
                            owner_id=record.owner_id,
                            source_type="WEB",
                            record_kind="UNCLASSIFIED",
                            privacy_level="NORMAL",
                            current_text="合成哈希约束测试",
                            content_hash=invalid_hash,
                            content_version=1,
                            version=1,
                            received_at=record.received_at,
                            record_date=record.record_date,
                            record_timezone=record.record_timezone,
                            event_time_precision="UNKNOWN",
                            event_time_status="NONE",
                        )
                    )
                    session.flush()


def test_other_owner_cannot_read_or_update(identity_session_factory, initialized_owner) -> None:
    from app.capture.service import CaptureService, RecordNotFoundError
    from app.db.models import AppUser

    with identity_session_factory() as session:
        session.add(AppUser(id="owner_other_t04", status="ACTIVE"))
        session.commit()
        service = CaptureService(session)
        record = _create(service, key="owner-form")
        session.commit()
        with pytest.raises(RecordNotFoundError):
            service.get_owned_record("owner_other_t04", record.id)
        with pytest.raises(RecordNotFoundError):
            service.update_metadata(
                owner_id="owner_other_t04",
                record_id=record.id,
                expected_version=1,
                record_kind="MEMORY",
                privacy_level="NORMAL",
                event_time_precision="UNKNOWN",
                event_time_value=None,
                event_time_text=None,
            )
