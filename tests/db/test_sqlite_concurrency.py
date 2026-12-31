from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.audit.models import AuditLog
from app.audit.service import AuditService
from app.db.versioning import VersionConflictError, update_versioned
from app.idempotency.models import IdempotencyRecord
from app.idempotency.service import (
    IdempotencyInProgressError,
    IdempotencyService,
    hash_request_body,
)
from tests.db.test_versioning import SyntheticVersionedRow


def test_in_progress_key_blocks_duplicate_execution_and_completed_replay(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_hash = hash_request_body(b"concurrent synthetic request")
    key = "idem_concurrent_same_key"

    # 先提交 IN_PROGRESS，确保竞争者面对的是已提交记录，而不是依赖线程调度。
    with session_factory() as session:
        reservation = IdempotencyService(session).reserve(owner_id, key, request_hash)
        assert reservation.should_execute is True
        session.commit()

    worker_count = 6
    barrier = threading.Barrier(worker_count)
    lock = threading.Lock()
    outcomes: list[str] = []
    lock_errors = 0

    def compete(index: int) -> None:
        nonlocal lock_errors
        barrier.wait(timeout=10)
        try:
            with session_factory() as session:
                replay = IdempotencyService(session).reserve(owner_id, key, request_hash)
                assert replay.should_execute is False
                outcome = "replayed"
        except IdempotencyInProgressError:
            outcome = "in_progress"
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            with lock:
                lock_errors += 1
            outcome = "lock_error"
        with lock:
            outcomes.append(f"worker-{index}:{outcome}")

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        list(pool.map(compete, range(worker_count)))
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

    print(
        f"SQLITE_IN_PROGRESS_PROBE workers={worker_count} outcomes={outcomes} "
        f"executions=1 lock_errors={lock_errors} elapsed_ms={elapsed_ms}"
    )
    assert sum(item.endswith(":in_progress") for item in outcomes) == worker_count
    assert lock_errors == 0

    with session_factory() as session:
        IdempotencyService(session).complete(
            owner_id,
            key,
            request_hash,
            response_status=201,
            response_body_ref="jobs/job_single_execution",
        )
        session.commit()

    with session_factory() as session:
        replay = IdempotencyService(session).reserve(owner_id, key, request_hash)
        assert replay.should_execute is False
        assert replay.record.response_body_ref == "jobs/job_single_execution"
        count = session.scalar(select(func.count()).select_from(IdempotencyRecord))
        assert count == 1
        session.rollback()


def test_simultaneous_first_reservation_has_exactly_one_executor(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    request_hash = hash_request_body(b"simultaneous first reservation")
    key = "idem_simultaneous_insert"
    worker_count = 6
    barrier = threading.Barrier(worker_count)
    lock = threading.Lock()
    outcomes: list[str] = []

    def reserve_once(index: int) -> None:
        barrier.wait(timeout=10)
        try:
            with session_factory() as session:
                reservation = IdempotencyService(session).reserve(
                    owner_id, key, request_hash
                )
                if reservation.should_execute:
                    session.commit()
                    outcome = "executed"
                else:
                    session.rollback()
                    outcome = "replayed"
        except IdempotencyInProgressError:
            outcome = "in_progress"
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            outcome = "lock_error"
        with lock:
            outcomes.append(f"worker-{index}:{outcome}")

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        list(pool.map(reserve_once, range(worker_count)))

    print(f"SQLITE_FIRST_INSERT_PROBE outcomes={outcomes}")
    executors = [item for item in outcomes if item.endswith(":executed")]
    assert len(executors) == 1, outcomes
    assert not any(item.endswith(":lock_error") for item in outcomes), outcomes

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(IdempotencyRecord)) == 1


def test_concurrent_audit_transactions_all_commit(
    session_factory: sessionmaker[Session], owner_id: str
) -> None:
    worker_count = 6
    rows_per_worker = 10
    barrier = threading.Barrier(worker_count)
    outcomes: list[str] = []

    def write_audits(index: int) -> str:
        barrier.wait(timeout=10)
        try:
            with session_factory() as session:
                service = AuditService(session)
                for item in range(rows_per_worker):
                    service.record(
                        owner_id=owner_id,
                        actor_type="SYSTEM",
                        action="CONCURRENCY_PROBE",
                        entity_type="SYNTHETIC_PROBE",
                        entity_id=f"probe-{index}-{item}",
                        metadata={"attempt_no": item},
                    )
                session.commit()
            return "committed"
        except OperationalError as exc:
            if "locked" in str(exc).lower():
                return "lock_error"
            raise

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        outcomes = list(pool.map(write_audits, range(worker_count)))
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

    print(
        f"SQLITE_AUDIT_PROBE workers={worker_count} rows_per_worker={rows_per_worker} "
        f"outcomes={outcomes} elapsed_ms={elapsed_ms}"
    )
    assert outcomes == ["committed"] * worker_count

    with session_factory() as session:
        count = session.scalar(select(func.count()).select_from(AuditLog))
        assert count == worker_count * rows_per_worker


def test_concurrent_same_expected_version_has_one_winner(
    db_engine, session_factory: sessionmaker[Session], owner_id: str
) -> None:
    SyntheticVersionedRow.__table__.create(db_engine)
    entity_id = str(uuid.uuid4())
    now = datetime.now().astimezone()
    with session_factory() as session:
        session.add(
            SyntheticVersionedRow(
                id=entity_id,
                owner_id=owner_id,
                title="initial",
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    barrier = threading.Barrier(2)

    def compete_version(index: int) -> str:
        barrier.wait(timeout=10)
        try:
            with session_factory() as session:
                update_versioned(
                    session,
                    SyntheticVersionedRow,
                    owner_id=owner_id,
                    entity_id=entity_id,
                    expected_version=1,
                    values={"title": f"worker-{index}"},
                )
                session.commit()
                return "updated"
        except VersionConflictError:
            session.rollback()
            return "version_conflict"
        except OperationalError as exc:
            session.rollback()
            if "locked" in str(exc).lower():
                return "lock_error"
            raise

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(compete_version, range(2)))
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    print(f"SQLITE_VERSION_PROBE outcomes={outcomes} elapsed_ms={elapsed_ms}")

    assert outcomes.count("updated") == 1, outcomes
    assert outcomes.count("version_conflict") == 1, outcomes
    assert "lock_error" not in outcomes

    with session_factory() as session:
        row = session.scalar(
            select(SyntheticVersionedRow).where(SyntheticVersionedRow.id == entity_id)
        )
        assert row is not None
        assert row.version == 2
