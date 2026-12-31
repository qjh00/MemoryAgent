from __future__ import annotations

import pytest

from tests.identity.conftest import TEST_OWNER_ID


@pytest.mark.parametrize(
    ("precision", "value", "text", "expected_value"),
    [
        ("UNKNOWN", None, None, None),
        ("YEAR", "2010", None, "2010"),
        ("MONTH", "2010-05", "那个春天", "2010-05"),
        ("DATE", "2010-05-01", None, "2010-05-01"),
        ("AGE_RANGE", None, "大约小学时", None),
        ("FUZZY", None, "可能是十年前", None),
    ],
)
def test_event_time_precision_contract(
    identity_session_factory, initialized_owner, precision, value, text, expected_value
) -> None:
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        service = CaptureService(session)
        record = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="合成时间记录", form_key=f"time-{precision}",
            event_time_precision=precision, event_time_value=value, event_time_text=text,
        )
        session.commit()
        assert record.event_time_value == expected_value
        assert record.event_time_text == text
        expected_status = "NONE" if precision == "UNKNOWN" else "USER_CONFIRMED"
        assert record.event_time_status == expected_status


@pytest.mark.parametrize(
    ("precision", "value", "text"),
    [
        ("YEAR", "2010-05-01", None),
        ("YEAR", "abcd", None),
        ("MONTH", "2010-13", None),
        ("DATE", "2010-02-30", None),
        ("AGE_RANGE", "2010", "不应有规范值"),
        ("FUZZY", None, "x" * 201),
        ("UNKNOWN", "2010", None),
    ],
)
def test_invalid_event_time_combinations_rejected(
    identity_session_factory, initialized_owner, precision, value, text
) -> None:
    from app.capture.service import CaptureService, EventTimeValidationError

    with identity_session_factory() as session:
        service = CaptureService(session)
        with pytest.raises(EventTimeValidationError):
            service.create_text_record(
                owner_id=TEST_OWNER_ID, text="合成非法时间", form_key=f"bad-{precision}-{value}",
                event_time_precision=precision, event_time_value=value, event_time_text=text,
            )


def test_model_candidate_query_excludes_unclassified_and_strict(
    identity_session_factory, initialized_owner
) -> None:
    from app.capture.service import CaptureService
    from app.inbox.query import list_model_candidate_records

    with identity_session_factory() as session:
        service = CaptureService(session)
        unclassified = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="未分类不能发送", form_key="candidate-unclassified"
        )
        memory = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="普通记忆候选", form_key="candidate-memory",
            record_kind="MEMORY",
        )
        strict_memory = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="严格私密不能发送", form_key="candidate-strict",
            record_kind="MEMORY", privacy_level="STRICT",
        )
        knowledge = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="知识候选", form_key="candidate-knowledge",
            record_kind="KNOWLEDGE",
        )
        session.commit()
        ids = {record.id for record in list_model_candidate_records(session, TEST_OWNER_ID)}
        assert ids == {memory.id, knowledge.id}
        assert unclassified.id not in ids
        assert strict_memory.id not in ids


def test_audit_has_only_enums_and_versions_not_text_or_time_hint(
    identity_session_factory, initialized_owner
) -> None:
    import json

    from sqlalchemy import select

    from app.audit.models import AuditLog
    from app.capture.service import CaptureService

    secret_text = "SENSITIVE_RECORD_BODY_123"
    secret_hint = "SENSITIVE_EVENT_HINT_456"
    with identity_session_factory() as session:
        service = CaptureService(session)
        record = service.create_text_record(
            owner_id=TEST_OWNER_ID, text=secret_text, form_key="audit-form"
        )
        service.update_metadata(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=1,
            record_kind="MEMORY",
            privacy_level="STRICT",
            event_time_precision="FUZZY",
            event_time_value=None,
            event_time_text=secret_hint,
        )
        session.commit()
        audits = session.scalars(select(AuditLog).where(AuditLog.owner_id == TEST_OWNER_ID)).all()
        serialized = json.dumps([item.metadata_json for item in audits], ensure_ascii=False)
        assert secret_text not in serialized
        assert secret_hint not in serialized
        assert "audit-form" not in serialized
        assert any(item.action == "RECORD_KIND_CHANGED" for item in audits)
        assert any(item.action == "RECORD_PRIVACY_CHANGED" for item in audits)
        assert any(item.action == "RECORD_EVENT_TIME_CHANGED" for item in audits)
