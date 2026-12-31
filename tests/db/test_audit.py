from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.audit.models import AuditLog
from app.audit.service import AuditService, UnsafeAuditMetadataError


def test_audit_write_is_queryable_and_contains_only_metadata(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_id = "req_audit_test_0001"
    with session_factory() as session:
        audit = AuditService(session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="RECORD_UPDATE",
            entity_type="SOURCE_RECORD",
            entity_id="rec_synthetic_0001",
            request_id=request_id,
            metadata={"version": 2, "expected_version": 1, "retryable": False},
        )
        session.commit()
        audit_id = audit.id

    with session_factory() as session:
        loaded = session.get(AuditLog, audit_id)
        assert loaded is not None
        assert loaded.owner_id == owner_id
        assert loaded.request_id == request_id
        assert loaded.metadata_json == {
            "version": 2,
            "expected_version": 1,
            "retryable": False,
        }
        count = session.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.owner_id == owner_id)
        )
        assert count == 1


@pytest.mark.parametrize(
    "metadata",
    [
        {"current_text": "SENSITIVE_RECORD_BODY"},
        {"authorization": "Bearer SENSITIVE_TOKEN"},
        {"cookie": "session=SENSITIVE_COOKIE"},
        {"prompt_body": "SENSITIVE_PROMPT"},
        {"unknown_future_field": "value"},
        {"version": {"nested": 1}},
        {"version": [1, 2]},
        {"error_code": "x" * 500},
    ],
)
def test_unsafe_audit_metadata_is_rejected_before_write(
    session_factory: sessionmaker[Session], owner_id: str, metadata: dict[str, object]
) -> None:
    with session_factory() as session:
        with pytest.raises(UnsafeAuditMetadataError):
            AuditService(session).record(
                owner_id=owner_id,
                actor_type="SYSTEM",
                action="TASK_FAILED",
                entity_type="ANALYSIS_JOB",
                metadata=metadata,
            )
        session.rollback()

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_invalid_actor_action_and_entity_id_are_rejected(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    service = AuditService(session_factory())
    with pytest.raises(ValueError):
        service.record(
            owner_id=owner_id,
            actor_type="MODEL",
            action="TASK_FAILED",
            entity_type="ANALYSIS_JOB",
        )
    with pytest.raises(ValueError):
        service.record(
            owner_id=owner_id,
            actor_type="SYSTEM",
            action="DROP TABLE;--",
            entity_type="ANALYSIS_JOB",
        )
    with pytest.raises(ValueError):
        service.record(
            owner_id=owner_id,
            actor_type="SYSTEM",
            action="TASK_FAILED",
            entity_type="ANALYSIS_JOB",
            entity_id="bad entity id with spaces",
        )


def test_user_audit_requires_owner_but_system_audit_may_be_anonymous(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        with pytest.raises(ValueError, match="require owner_id"):
            AuditService(session).record(
                owner_id=None,
                actor_type="USER",
                action="LOGIN_SUCCEEDED",
                entity_type="SESSION",
            )
        AuditService(session).record(
            owner_id=None,
            actor_type="SYSTEM",
            action="STARTUP_CHECK",
            entity_type="SYSTEM",
        )
        session.commit()

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 1


def test_database_check_constraint_rejects_invalid_actor(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    with session_factory() as session:
        session.add(
            AuditLog(
                id=str(uuid.uuid4()),
                owner_id=owner_id,
                actor_type="MODEL",
                action="TASK_FAILED",
                entity_type="ANALYSIS_JOB",
                metadata_json={},
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
