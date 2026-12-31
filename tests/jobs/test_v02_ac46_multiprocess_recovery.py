from __future__ import annotations

import multiprocessing as mp
import os
import queue
import threading
import traceback
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.budget.models import BudgetPolicy, BudgetUsage
from app.db.base import new_uuid, utc_now
from app.db.session import create_database_engine
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall, NotificationOutbox
from app.jobs.service import JobService
from app.jobs.worker import AttemptResult, SingleWorker
from tests.grants.factories import create_record, create_test_policy
from tests.jobs.factories import make_confirmed_grant


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def _make_job(session_factory, owner_id, *, key=None, count=1, tokens=10):
    with session_factory() as session:
        create_test_policy(session, owner_id)
        records = [create_record(session, owner_id) for _ in range(count)]
        grant = make_confirmed_grant(
            session, owner_id, records=records,
            max_total_calls=100, max_total_output_tokens=100_000,
            max_calls_per_batch=count, max_output_tokens_per_batch=2000 * count,
            output_tokens_per_call=tokens,
        )
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1,
            idempotency_key=key or f"ac46-{new_uuid()}",
        )
        policy_id = grant.budget_policy_id
        job_id = job.id
        session.commit()
        return job_id, policy_id


def _process_worker(db_path: str, worker_id: str, result_queue) -> None:
    engine = None
    try:
        engine = create_database_engine(db_path)
        from sqlalchemy.orm import sessionmaker

        factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        calls = []

        def handler(item, attempt, sink):
            calls.append((item.id, attempt))
            return AttemptResult(status="SUCCEEDED", output_tokens=10)

        worker = SingleWorker(factory, handler, worker_id=worker_id)
        job_id = worker.claim_one()
        claimed = job_id is not None
        if job_id is not None:
            worker.execute(job_id)
        result_queue.put({
            "ok": True, "job_id": job_id, "claimed": claimed, "calls": len(calls),
            "worker_id": worker_id,
        })
    except Exception as exc:  # pragma: no cover - surfaced through parent process
        result_queue.put({
            "ok": False, "error": repr(exc),
            "traceback": traceback.format_exc(), "worker_id": worker_id,
        })
    finally:
        if engine is not None:
            engine.dispose()


def test_real_multiprocess_claim_executes_handler_once(
    migrated_db_path, session_factory, owner_id
):
    job_id, _policy_id = _make_job(session_factory, owner_id)
    ctx = mp.get_context("spawn")
    result_queue = ctx.Queue()
    processes = [
        ctx.Process(
            target=_process_worker,
            args=(str(migrated_db_path), f"ac46-process-{index}", result_queue),
        )
        for index in range(4)
    ]
    for process in processes:
        process.start()
    results = []
    try:
        for _ in processes:
            results.append(result_queue.get(timeout=90))
        for process in processes:
            process.join(timeout=30)
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=10)
        result_queue.close()
        result_queue.join_thread()

    assert all(process.exitcode == 0 for process in processes), results
    assert all(result["ok"] for result in results), results
    winners = [result for result in results if result.get("claimed")]
    assert len(winners) == 1, results
    assert sum(result["calls"] for result in results) == 1, results

    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SUCCEEDED"
        assert job.attempt_count == 1
        assert session.scalar(select(func.count(ModelCall.id))) == 1
        assert session.scalar(select(func.count(AnalysisItem.id))) == 1


def test_claim_cannot_steal_running_lease_after_candidate_scan_race(
    session_factory, owner_id
):
    from concurrent.futures import ThreadPoolExecutor

    job_id, _policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    candidate_selected = threading.Event()
    release_competitor = threading.Event()

    class PausingClaimWorker(SingleWorker):
        def before_claim_reload(self, candidate_id):
            candidate_selected.set()
            assert release_competitor.wait(timeout=15)

    competitor = PausingClaimWorker(
        session_factory, lambda *_: pytest.fail("competitor must not execute"),
        worker_id="competitor-worker", clock=MutableClock(now),
    )
    winner = SingleWorker(
        session_factory, lambda *_: AttemptResult(status="SUCCEEDED", output_tokens=10),
        worker_id="winner-worker", clock=MutableClock(now),
    )
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(competitor.claim_one, job_id)
        try:
            assert candidate_selected.wait(timeout=15)
            assert winner.claim_one(job_id) == job_id
        finally:
            release_competitor.set()
        assert future.result(timeout=30) is None

    winner.execute(job_id)
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SUCCEEDED"
        assert job.lease_version == 1
        assert job.attempt_count == 1


def test_expired_lease_owner_cannot_renew_or_dispatch(
    session_factory, owner_id
):
    job_id, _policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    clock = MutableClock(now)
    handler_calls = []

    def handler(item, attempt, sink):
        handler_calls.append(item.id)
        return AttemptResult(status="SUCCEEDED", output_tokens=10)

    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "RUNNING"
        job.worker_id = "stale-worker"
        job.lease_version = 7
        job.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    worker = SingleWorker(
        session_factory, handler, worker_id="stale-worker", clock=clock,
        rethrow_handler_errors=True,
    )
    worker.execute(job_id)
    assert handler_calls == []
    with session_factory() as session:
        assert session.scalar(select(func.count(ModelCall.id))) == 0
        job = session.get(AnalysisJob, job_id)
        assert job.status == "RUNNING"
        assert job.worker_id == "stale-worker"
        assert job.lease_version == 7


def test_expired_cancel_requested_job_is_recovered_and_unstarted_released(
    session_factory, owner_id
):
    job_id, policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "CANCEL_REQUESTED"
        job.cancel_requested = True
        job.worker_id = "dead-worker"
        job.lease_version = 2
        job.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    worker = SingleWorker(
        session_factory, lambda item, attempt, sink: pytest.fail("must not dispatch"),
        worker_id="recovery-worker", clock=MutableClock(now),
    )
    recovered = worker.recover_expired()
    assert recovered == 1

    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        item = job.items[0]
        usage = session.get(BudgetPolicy, policy_id).usage
        assert job.status == "CANCELLED"
        assert job.unknown_outcome is False
        assert job.worker_id is None
        assert item.status == "CANCELLED"
        assert item.error_code == "CANCEL_REQUESTED_BEFORE_DISPATCH"
        assert job.initial_released_calls == 1
        assert usage.reserved_calls == 0
        assert usage.reserved_output_tokens == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0
        assert session.scalar(select(func.count(NotificationOutbox.id))) == 1


def test_expired_cancel_after_known_success_preserves_success_and_releases_rest(
    session_factory, owner_id
):
    job_id, policy_id = _make_job(session_factory, owner_id, count=2)
    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        first, second = job.items
        first.status = "SUCCEEDED"
        first.attempt_count = 1
        first.finished_at = now
        job.attempt_count = 1
        job.status = "CANCEL_REQUESTED"
        job.cancel_requested = True
        job.worker_id = "dead-worker"
        job.lease_version = 4
        job.lease_expires_at = now - timedelta(seconds=1)
        policy = session.get(BudgetPolicy, policy_id)
        policy.usage.reserved_calls -= 1
        policy.usage.consumed_calls += 1
        policy.usage.reserved_output_tokens -= 10
        policy.usage.consumed_output_tokens += 10
        session.commit()

    assert SingleWorker(
        session_factory, lambda item, attempt, sink: pytest.fail("no replay"),
        worker_id="recovery-worker", clock=MutableClock(now),
    ).recover_expired() == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "CANCELLED"
        assert job.unknown_outcome is False
        assert [item.status for item in job.items] == ["SUCCEEDED", "CANCELLED"]
        assert job.initial_released_calls == 1
        assert session.get(BudgetPolicy, policy_id).usage.reserved_calls == 0


def _process_recover(db_path: str, worker_id: str, result_queue) -> None:
    engine = None
    try:
        engine = create_database_engine(db_path)
        from sqlalchemy.orm import sessionmaker

        factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        count = SingleWorker(factory, lambda item, attempt, sink: None, worker_id=worker_id).recover_expired()
        result_queue.put({"ok": True, "recovered": count, "worker_id": worker_id})
    except Exception as exc:  # pragma: no cover
        result_queue.put({"ok": False, "error": repr(exc), "traceback": traceback.format_exc()})
    finally:
        if engine is not None:
            engine.dispose()


def test_multiprocess_recovery_has_one_winner_and_one_notification(
    migrated_db_path, session_factory, owner_id
):
    job_id, policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "CANCEL_REQUESTED"
        job.cancel_requested = True
        job.worker_id = "dead-worker"
        job.lease_version = 3
        job.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    processes = [
        ctx.Process(target=_process_recover, args=(str(migrated_db_path), f"recover-{i}", queue))
        for i in range(4)
    ]
    for process in processes:
        process.start()
    results = [queue.get(timeout=90) for _ in processes]
    for process in processes:
        process.join(timeout=30)
    assert all(process.exitcode == 0 for process in processes), results
    assert all(result["ok"] for result in results), results
    assert sum(result["recovered"] for result in results) == 1, results

    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "CANCELLED"
        assert job.initial_released_calls == 1
        assert session.scalar(select(func.count(NotificationOutbox.id))) == 1
        assert session.get(BudgetPolicy, policy_id).usage.reserved_calls == 0


def test_concurrent_reservations_stop_at_total_call_limit(session_factory, owner_id):
    from concurrent.futures import ThreadPoolExecutor
    from app.budget.service import BudgetError, BudgetService

    with session_factory() as session:
        policy = create_test_policy(session, owner_id, max_total_calls=5)
        policy.max_total_output_tokens = 100_000
        policy_id = policy.id
        usage_id = policy.usage.id
        session.commit()

    barrier = threading.Barrier(10)

    def reserve():
        with session_factory() as session:
            policy = session.get(BudgetPolicy, policy_id)
            usage = session.get(BudgetUsage, usage_id)
            barrier.wait(timeout=15)
            try:
                BudgetService(session).reserve(policy, calls=1, output_tokens=10)
                session.commit()
                return "reserved"
            except BudgetError as exc:
                session.rollback()
                return exc.code

    with ThreadPoolExecutor(10) as pool:
        outcomes = list(pool.map(lambda _: reserve(), range(10)))
    assert outcomes.count("reserved") == 5, outcomes
    assert outcomes.count("BUDGET_BLOCKED") == 5, outcomes
    with session_factory() as session:
        usage = session.get(BudgetUsage, usage_id)
        assert usage.reserved_calls == 5
        assert usage.reserved_output_tokens == 50
        assert usage.consumed_calls == 0
        assert usage.consumed_output_tokens == 0


def _crash_in_handler(db_path: str) -> None:  # pragma: no cover - child process
    engine = create_database_engine(db_path)
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

    def handler(item, attempt, sink):
        os._exit(23)

    SingleWorker(factory, handler, worker_id="crashing-worker").run_once()


def test_real_process_crash_recovers_unknown_without_replaying_handler(
    migrated_db_path, session_factory, owner_id
):
    job_id, policy_id = _make_job(session_factory, owner_id)
    ctx = mp.get_context("spawn")
    process = ctx.Process(target=_crash_in_handler, args=(str(migrated_db_path),))
    process.start()
    process.join(timeout=60)
    assert process.exitcode == 23

    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "RUNNING"
        assert len(job.items[0].calls) == 1
        call = job.items[0].calls[0]
        assert call.status == "RUNNING"
        assert call.settlement_status == "PENDING"
        job.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    assert SingleWorker(
        session_factory, lambda item, attempt, sink: pytest.fail("must not replay"),
        worker_id="recovery-worker", clock=MutableClock(now),
    ).recover_expired() == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        call = session.scalar(select(ModelCall).where(ModelCall.job_id == job_id))
        usage = session.get(BudgetPolicy, policy_id).usage
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.unknown_outcome is True
        assert job.items[0].status == "UNKNOWN_OUTCOME"
        assert job.items[0].attempt_count == 1
        assert call.status == "UNKNOWN"
        assert call.settlement_status == "ESTIMATED_USAGE_MISSING"
        assert usage.consumed_calls == 1
        assert usage.consumed_output_tokens == 10
        assert usage.reserved_calls == 0


def test_recovery_during_final_dispatch_window_does_not_overwrite_unknown_job(
    session_factory, owner_id
):
    from concurrent.futures import ThreadPoolExecutor

    job_id, _policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    entered_handler_boundary = threading.Event()
    release_old_worker = threading.Event()
    handler_calls = []

    class PausingWorker(SingleWorker):
        def before_handler_dispatch(self, job_id, item_id, attempt_no):
            entered_handler_boundary.set()
            assert release_old_worker.wait(timeout=15)

    def handler(item, attempt, sink):
        handler_calls.append(item.id)
        return AttemptResult(status="SUCCEEDED", output_tokens=10)

    old_worker = PausingWorker(
        session_factory, handler, worker_id="old-worker",
        clock=MutableClock(now), rethrow_handler_errors=True,
    )
    assert old_worker.claim_one(job_id) == job_id
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(old_worker.execute, job_id)
        try:
            reached = entered_handler_boundary.wait(timeout=15)
            if not reached:
                with session_factory() as diagnostic:
                    current = diagnostic.get(AnalysisJob, job_id)
                    raise AssertionError({
                        "job_status": current.status,
                        "job_error": current.error_code,
                        "items": [(i.status, i.error_code, i.attempt_count) for i in current.items],
                        "worker": current.worker_id,
                        "lease": current.lease_expires_at,
                    })
            with session_factory() as session:
                job = session.get(AnalysisJob, job_id)
                job.lease_expires_at = now - timedelta(seconds=1)
                session.commit()
            recovered = SingleWorker(
                session_factory, lambda *_: pytest.fail("recovery must not call handler"),
                worker_id="recovery-worker", clock=MutableClock(now),
            ).recover_expired()
            assert recovered == 1
        finally:
            release_old_worker.set()
        future.result(timeout=30)

    # The old worker had already passed the final lease CAS before it paused.
    # It may finish that one in-flight attempt, but its late success must not
    # overwrite recovery's UNKNOWN business state or create another attempt.
    assert len(handler_calls) == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.worker_id is None
        assert job.items[0].status == "UNKNOWN_OUTCOME"
        assert job.items[0].attempt_count == 1
        assert session.scalar(select(func.count(ModelCall.id))) == 1


def test_repeated_recovery_is_a_noop_and_does_not_duplicate_notification(
    session_factory, owner_id
):
    job_id, policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "CANCEL_REQUESTED"
        job.cancel_requested = True
        job.worker_id = "dead-worker"
        job.lease_version = 3
        job.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    worker = SingleWorker(
        session_factory, lambda *_: pytest.fail("no handler"),
        worker_id="recovery-worker", clock=MutableClock(now),
    )
    assert worker.recover_expired() == 1
    assert worker.recover_expired() == 0
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "CANCELLED"
        assert job.initial_released_calls == 1
        assert session.scalar(select(func.count(NotificationOutbox.id))) == 1
        assert session.get(BudgetPolicy, policy_id).usage.reserved_calls == 0


@pytest.mark.parametrize(
    "call_status,output_tokens,not_sent,expected_settlement,expected_consumed",
    [
        ("RUNNING", None, False, "ESTIMATED_USAGE_MISSING", 10),
        ("SUCCEEDED", 7, False, "ACTUAL", 7),
        ("NOT_SENT", None, True, "UNSENT_REFUNDED", 0),
    ],
)
def test_recovery_preserves_call_evidence_and_never_replays(
    session_factory, owner_id, call_status, output_tokens, not_sent,
    expected_settlement, expected_consumed,
):
    job_id, policy_id = _make_job(session_factory, owner_id)
    now = utc_now()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        item = job.items[0]
        job.status = "RUNNING"
        job.worker_id = "dead-worker"
        job.lease_version = 5
        job.lease_expires_at = now - timedelta(seconds=1)
        job.attempt_count = 1
        item.status = "RUNNING"
        item.attempt_count = 1
        call = ModelCall(
            id=new_uuid(), job_id=job.id, item_id=item.id, attempt_no=1,
            call_id=new_uuid(), trace_id=job.trace_id, provider=job.provider,
            model=job.model, prompt_id="PENDING", prompt_version="PENDING",
            prompt_sha256="0" * 64, schema_version=job.schema_version,
            status=call_status, output_tokens=output_tokens,
            reserved_output_tokens=10, settlement_status="PENDING",
            settlement_version=0, latency_ms=1, started_at=now,
            finished_at=now, created_at=now,
        )
        session.add(call)
        policy = session.get(BudgetPolicy, policy_id)
        policy.usage.reserved_calls -= 1
        policy.usage.consumed_calls += 1
        policy.usage.reserved_output_tokens -= 10
        policy.usage.consumed_output_tokens += 10
        session.commit()

    assert SingleWorker(
        session_factory, lambda *_: pytest.fail("recovery must not replay"),
        worker_id="recovery-worker", clock=MutableClock(now),
    ).recover_expired() == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        call = session.scalar(select(ModelCall).where(ModelCall.job_id == job_id))
        usage = session.get(BudgetPolicy, policy_id).usage
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.items[0].attempt_count == 1
        assert call.settlement_status == expected_settlement
        assert usage.consumed_output_tokens == expected_consumed
        assert usage.consumed_calls == (0 if not_sent else 1)
        assert usage.reserved_calls == 0
        assert usage.reserved_output_tokens == 0


def test_late_actual_usage_retries_after_recovery_advances_settlement(
    session_factory, owner_id, monkeypatch
):
    from app.budget.service import BudgetService
    from tests.grants.test_v02_call_settlement import _call

    with session_factory() as session:
        call, policy = _call(session, owner_id, output=None, input_tokens=None)
        job = session.get(AnalysisJob, call.job_id)
        item = session.get(AnalysisItem, call.item_id)
        job.status = "UNKNOWN_OUTCOME"
        job.unknown_outcome = True
        job.worker_id = None
        job.lease_expires_at = None
        item.status = "UNKNOWN_OUTCOME"
        session.commit()
        item_id, attempt_no = call.item_id, call.attempt_no
        policy_id = policy.id

    original_settle = BudgetService.settle_model_call
    raced = False

    def settle_after_recovery_commits_estimate(self, call, **kwargs):
        nonlocal raced
        if not raced and call.output_tokens == 1686:
            raced = True
            with session_factory() as other_session:
                fresh = other_session.get(ModelCall, call.id)
                assert original_settle(
                    BudgetService(other_session), fresh
                ) == "ESTIMATED_USAGE_MISSING"
                other_session.commit()
        return original_settle(self, call, **kwargs)

    monkeypatch.setattr(BudgetService, "settle_model_call", settle_after_recovery_commits_estimate)
    worker = SingleWorker(
        session_factory, lambda *_: pytest.fail("no replay"),
        worker_id="late-worker",
    )
    result = AttemptResult(
        status="UNKNOWN_OUTCOME", error_code="HANDLER_OUTCOME_UNKNOWN",
        input_tokens=494, output_tokens=1686,
    )
    assert worker._settle_late_result(item_id, attempt_no, result) == "ACTUAL"
    assert raced is True

    with session_factory() as session:
        call = session.scalar(select(ModelCall).where(ModelCall.item_id == item_id))
        usage = session.get(BudgetPolicy, policy_id).usage
        job = session.get(AnalysisJob, call.job_id)
        assert call.settlement_status == "ACTUAL"
        assert call.settlement_version == 2
        assert call.output_tokens == 1686
        assert usage.consumed_output_tokens == 1686
        assert usage.consumed_calls == 1
        assert job.status == "UNKNOWN_OUTCOME"


def test_concurrent_settlement_commits_exactly_one_budget_adjustment(
    session_factory, owner_id
):
    from app.budget.service import BudgetService
    from tests.grants.test_v02_call_settlement import _call
    import threading

    with session_factory() as session:
        call, policy = _call(session, owner_id, output=1686, input_tokens=494)
        call_id = call.id
        policy_id = policy.id
        session.commit()

    barrier = threading.Barrier(2)

    def settle():
        with session_factory() as session:
            current = session.get(ModelCall, call_id)
            barrier.wait(timeout=15)
            try:
                status = BudgetService(session).settle_model_call(current)
                session.commit()
                return ("committed", status)
            except Exception as exc:
                session.rollback()
                return ("rolled_back", type(exc).__name__, getattr(exc, "code", None))

    with __import__("concurrent.futures", fromlist=["ThreadPoolExecutor"]).ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda _: settle(), range(2)))

    with session_factory() as session:
        call = session.get(ModelCall, call_id)
        policy = session.get(BudgetPolicy, policy_id)
        session.refresh(policy.usage)
        assert call.settlement_status == "ACTUAL"
        assert call.settlement_version == 1
        assert policy.usage.consumed_calls == 1
        assert policy.usage.consumed_output_tokens == 1686
        assert policy.usage.reserved_calls == 0
        assert policy.usage.reserved_output_tokens == 0
    assert sum(outcome[0] == "committed" for outcome in outcomes) == 1, outcomes
