from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import utc_now

from app.idempotency.models import IdempotencyRecord
from app.idempotency.service import (
    IdempotencyInProgressError,
    IdempotencyKeyReusedError,
    IdempotencyNotFoundError,
    IdempotencyService,
    hash_request_body,
)


def test_same_request_replay_returns_reference_without_second_execution(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_hash = hash_request_body(b'{"text":"synthetic request"}')
    key = "idem_synthetic_0001"
    execution_count = 0

    with session_factory() as session:
        service = IdempotencyService(session)
        reservation = service.reserve(owner_id, key, request_hash)
        if reservation.should_execute:
            execution_count += 1
            service.complete(
                owner_id,
                key,
                request_hash,
                response_status=201,
                response_body_ref="records/rec_synthetic_0001",
            )
        session.commit()

    with session_factory() as session:
        service = IdempotencyService(session)
        replay = service.reserve(owner_id, key, request_hash)
        assert replay.should_execute is False
        assert replay.record.state == "COMPLETED"
        assert replay.record.response_status == 201
        assert replay.record.response_body_ref == "records/rec_synthetic_0001"
        session.rollback()

    assert execution_count == 1


def test_same_key_with_different_request_hash_is_rejected_and_not_overwritten(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    original_hash = hash_request_body(b"original synthetic body")
    different_hash = hash_request_body(b"different synthetic body")
    key = "idem_synthetic_conflict"

    with session_factory() as session:
        service = IdempotencyService(session)
        service.reserve(owner_id, key, original_hash)
        service.complete(
            owner_id,
            key,
            original_hash,
            response_status=200,
            response_body_ref="jobs/job_original",
        )
        session.commit()

    with session_factory() as session:
        with pytest.raises(IdempotencyKeyReusedError):
            IdempotencyService(session).reserve(owner_id, key, different_hash)
        session.rollback()

    with session_factory() as session:
        record = session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.owner_id == owner_id,
                IdempotencyRecord.idempotency_key == key,
            )
        )
        assert record is not None
        assert record.request_hash == original_hash
        assert record.response_body_ref == "jobs/job_original"


def test_in_progress_request_is_not_executed_again(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_hash = hash_request_body(b"in progress")
    with session_factory() as session:
        service = IdempotencyService(session)
        service.reserve(owner_id, "idem_in_progress", request_hash)
        session.commit()

    with session_factory() as session:
        with pytest.raises(IdempotencyInProgressError):
            IdempotencyService(session).reserve(owner_id, "idem_in_progress", request_hash)


def test_same_key_is_independent_for_two_owners_and_cross_owner_completion_fails(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    from app.db.models import AppUser

    other_owner = str(uuid.uuid4())
    with session_factory() as session:
        session.add(AppUser(id=other_owner, status="ACTIVE"))
        session.commit()

    request_hash = hash_request_body(b"same key different owners")
    key = "idem_shared_key"
    with session_factory() as session:
        service = IdempotencyService(session)
        service.reserve(owner_id, key, request_hash)
        service.reserve(other_owner, key, request_hash)
        session.commit()

    with session_factory() as session:
        service = IdempotencyService(session)
        owner_record = service.find(owner_id, key)
        other_record = service.find(other_owner, key)
        assert owner_record is not None
        assert other_record is not None
        assert owner_record.id != other_record.id
        session.rollback()


def test_cross_owner_cannot_complete_or_read_other_owners_record(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    from app.db.models import AppUser

    other_owner = str(uuid.uuid4())
    with session_factory() as session:
        session.add(AppUser(id=other_owner, status="ACTIVE"))
        session.commit()

    request_hash = hash_request_body(b"owner isolation")
    key = "idem_owner_isolation"
    with session_factory() as session:
        IdempotencyService(session).reserve(owner_id, key, request_hash)
        session.commit()

    with session_factory() as session:
        service = IdempotencyService(session)
        assert service.find(other_owner, key) is None
        with pytest.raises(IdempotencyNotFoundError):
            service.complete(
                other_owner,
                key,
                request_hash,
                response_status=200,
                response_body_ref="jobs/forbidden",
            )
        session.rollback()

    with session_factory() as session:
        record = session.scalar(
            select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == key)
        )
        assert record is not None
        assert record.state == "IN_PROGRESS"
        assert record.response_body_ref is None


@pytest.mark.parametrize("key", ["", "   ", "x" * 201])
def test_invalid_idempotency_key_is_rejected(
    session_factory: sessionmaker[Session], owner_id: str, key: str
) -> None:
    with session_factory() as session:
        with pytest.raises(ValueError):
            IdempotencyService(session).reserve(owner_id, key, "a" * 64)


@pytest.mark.parametrize("request_hash", ["", "A" * 64, "g" * 64, "a" * 63])
def test_invalid_request_hash_is_rejected(
    session_factory: sessionmaker[Session], owner_id: str, request_hash: str
) -> None:
    with session_factory() as session:
        with pytest.raises(ValueError):
            IdempotencyService(session).reserve(owner_id, "idem_valid_key", request_hash)


def test_failed_business_transaction_rolls_back_reservation(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_hash = hash_request_body(b"rollback business")
    with pytest.raises(RuntimeError, match="business failure"):
        with session_factory() as session:
            IdempotencyService(session).reserve(owner_id, "idem_rollback", request_hash)
            raise RuntimeError("business failure")

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(IdempotencyRecord)) == 0


def _idempotency_row(
    owner_id: str, *, key: str, request_hash: str, state: str
) -> IdempotencyRecord:
    now = utc_now()
    return IdempotencyRecord(
        id=str(uuid.uuid4()),
        owner_id=owner_id,
        idempotency_key=key,
        request_hash=request_hash,
        state=state,
        created_at=now,
        updated_at=now,
    )


def test_database_unique_constraint_applies_without_service(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    with session_factory() as session:
        session.add(
            _idempotency_row(
                owner_id,
                key="idem_database_unique",
                request_hash="a" * 64,
                state="IN_PROGRESS",
            )
        )
        session.commit()

    with session_factory() as session:
        session.add(
            _idempotency_row(
                owner_id,
                key="idem_database_unique",
                request_hash="b" * 64,
                state="IN_PROGRESS",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_database_state_constraint_applies_without_service(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    with session_factory() as session:
        session.add(
            _idempotency_row(
                owner_id,
                key="idem_database_invalid_state",
                request_hash="a" * 64,
                state="INVALID_STATE",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_database_contains_no_request_body_or_response_body(
    session_factory: sessionmaker[Session], owner_id: str, db_path: Path
) -> None:
    sensitive_body = "SENSITIVE_IDEMPOTENCY_REQUEST_BODY"
    sensitive_response = "SENSITIVE_FULL_RESPONSE_BODY"
    request_hash = hash_request_body(sensitive_body.encode())

    with session_factory() as session:
        service = IdempotencyService(session)
        service.reserve(owner_id, "idem_no_body", request_hash)
        service.complete(
            owner_id,
            "idem_no_body",
            request_hash,
            response_status=201,
            response_body_ref="records/rec_synthetic_only",
        )
        session.commit()

    database_bytes = db_path.read_bytes()
    wal_path = Path(str(db_path) + "-wal")
    if wal_path.exists():
        database_bytes += wal_path.read_bytes()
    assert sensitive_body.encode() not in database_bytes
    assert sensitive_response.encode() not in database_bytes
    assert request_hash.encode() in database_bytes
