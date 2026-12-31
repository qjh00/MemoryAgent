from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.budget.models import BudgetUsage
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall, NotificationOutbox
from app.jobs.service import JobError, JobService
from app.jobs.worker import AttemptResult, SingleWorker
from tests.jobs.factories import make_confirmed_grant


def create_job(session_factory, owner_id: str, *, count=1, attempts=2, key="job-key", records=None):
    with session_factory() as session:
        grant = make_confirmed_grant(
            session, owner_id, record_count=count, records=records,
            max_total_calls=100, max_total_output_tokens=1000,
        )
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=attempts, idempotency_key=key
        )
        session.commit()
        return job.id


def test_grant_model_mismatch_blocks_before_handler_and_external_call(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, count=2)

    class WrongGatewayDispatcher:
        gateway_identity = ("bailian", "qwen3.8-flash")

        def __call__(self, item, attempt, sink):
            pytest.fail("handler must not be called for a fake/fake-model grant")

    worker = SingleWorker(session_factory, WrongGatewayDispatcher())
    assert worker.run_once() == job_id
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SECURITY_BLOCKED"
        assert job.error_code == "SCOPE_OR_SECURITY_BLOCKED"
        assert session.query(ModelCall).count() == 0
        usage = session.query(BudgetUsage).one()
        assert usage.consumed_calls == 0
        assert usage.reserved_calls == 0


def test_create_is_idempotent_and_enforces_one_job_per_grant(session_factory, owner_id):
    with session_factory() as session:
        grant = make_confirmed_grant(session, owner_id)
        service = JobService(session)
        job = service.create(owner_id, grant.id, max_attempts=2, idempotency_key="same-job")
        session.commit()
        replay = service.create(owner_id, grant.id, max_attempts=2, idempotency_key="same-job")
        assert replay.id == job.id
        session.commit()
        with pytest.raises(JobError) as caught:
            service.create(owner_id, grant.id, max_attempts=2, idempotency_key="other-job")
        assert caught.value.code in {"JOB_ALREADY_EXISTS", "JOB_GRANT_NOT_READY"}
        session.rollback()
        assert session.query(AnalysisJob).count() == 1
        assert session.query(AnalysisItem).count() == 1


def test_success_persists_attempt_metadata_and_settles_budget(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, count=2)
    calls = []

    def handler(item, attempt, sink):
        calls.append((item.source_record_id, attempt))
        return AttemptResult(prompt_id="p.fact", prompt_version="v1", prompt_sha256="a" * 64)

    worker = SingleWorker(session_factory, handler)
    assert worker.run_once() == job_id
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SUCCEEDED"
        assert len(calls) == 2
        assert session.query(AnalysisItem).filter_by(status="SUCCEEDED").count() == 2
        model_calls = session.query(ModelCall).all()
        assert len(model_calls) == 2
        assert {(c.prompt_id, c.prompt_version, c.prompt_sha256) for c in model_calls} == {
            ("p.fact", "v1", "a" * 64)
        }
        usage = session.query(BudgetUsage).one()
        assert usage.consumed_calls == 2
        assert usage.reserved_calls == 0
        assert usage.consumed_output_tokens == 20
        assert session.query(NotificationOutbox).count() == 1
        assert "record" not in str(session.query(NotificationOutbox).one().payload_json).lower()


def test_transient_failure_retries_with_new_budget_and_then_succeeds(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, attempts=2)
    outcomes = iter([
        AttemptResult(status="FAILED_RETRYABLE", error_code="TRANSIENT"),
        AttemptResult(status="SUCCEEDED"),
    ])
    worker = SingleWorker(session_factory, lambda item, attempt, sink: next(outcomes))
    worker.run_once()
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "FAILED_RETRYABLE"
    worker.run_once()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SUCCEEDED"
        assert job.attempt_count == 2
        assert session.query(ModelCall).count() == 2
        usage = session.query(BudgetUsage).one()
        assert usage.consumed_calls == 2
        assert usage.reserved_calls == 0


def test_invalid_output_is_not_retried(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, attempts=2)
    calls = []

    def handler(item, attempt, sink):
        calls.append(attempt)
        return AttemptResult(status="FAILED_FINAL", error_code="INVALID_OUTPUT")

    SingleWorker(session_factory, handler).run_once()
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "FAILED_FINAL"
        item = session.query(AnalysisItem).one()
        assert item.attempt_count == 1
        assert item.error_code == "INVALID_OUTPUT"
        assert len(calls) == 1


def test_unknown_outcome_stops_later_items_and_never_retries(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, count=2, attempts=2)
    calls = []

    def handler(item, attempt, sink):
        calls.append((item.position, attempt))
        return AttemptResult(status="UNKNOWN_OUTCOME", error_code="TIMEOUT")

    worker = SingleWorker(session_factory, handler)
    worker.run_once()
    worker.run_once()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.unknown_outcome is True
        assert len(calls) == 1
        assert session.query(AnalysisItem).filter_by(status="CANCELLED").count() == 1
        usage = session.query(BudgetUsage).one()
        assert usage.consumed_calls == 1
        assert usage.reserved_calls == 0


def test_expired_lease_is_unknown_and_does_not_replay_running_attempt(
    session_factory, owner_id, clock
):
    job_id = create_job(session_factory, owner_id)
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "RUNNING"
        job.worker_id = "crashed-worker"
        job.lease_expires_at = clock.now
        item = session.query(AnalysisItem).one()
        item.status = "RUNNING"
        item.attempt_count = 1
        session.add(ModelCall(
            id="c" * 36, job_id=job.id, item_id=item.id, attempt_no=1,
            call_id="d" * 36, trace_id="system", provider="fake", model="fake",
            prompt_id="p", prompt_version="v1", prompt_sha256="a" * 64,
            schema_version="s", status="RUNNING", latency_ms=0,
            started_at=clock.now, finished_at=clock.now,
        ))
        session.commit()
    clock.advance(31)
    worker = SingleWorker(session_factory, lambda item, attempt, sink: pytest.fail("must not call"))
    assert worker.recover_expired() == 1
    assert worker.run_once() is None
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "UNKNOWN_OUTCOME"
        assert session.query(AnalysisItem).one().status == "UNKNOWN_OUTCOME"
        assert session.query(ModelCall).count() == 1


def test_cancel_queued_makes_zero_calls_and_releases_reservation(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, count=2)
    with session_factory() as session:
        JobService(session).request_cancel(owner_id, job_id)
        session.commit()
    worker = SingleWorker(session_factory, lambda item, attempt, sink: pytest.fail("no call"))
    assert worker.run_once() is None
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "CANCELLED"
        usage = session.query(BudgetUsage).one()
        assert usage.reserved_calls == 0
        assert usage.consumed_calls == 0
        assert session.query(AnalysisItem).filter_by(status="CANCELLED").count() == 2


def test_partial_success_preserves_successful_item(session_factory, owner_id):
    job_id = create_job(session_factory, owner_id, count=2)

    def handler(item, attempt, sink):
        if item.position == 0:
            return AttemptResult()
        return AttemptResult(status="FAILED_FINAL", error_code="INVALID_OUTPUT")

    SingleWorker(session_factory, handler).run_once()
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "PARTIAL_SUCCESS"
        assert session.query(AnalysisItem).filter_by(status="SUCCEEDED").count() == 1
        assert session.query(AnalysisItem).filter_by(status="FAILED_FINAL").count() == 1
        assert session.query(ModelCall).count() == 2


def test_running_cancel_stops_later_items_but_keeps_completed_attempt(
    session_factory, owner_id
):
    job_id = create_job(session_factory, owner_id, count=2)

    def handler(item, attempt, sink):
        if item.position == 0:
            with session_factory() as control:
                JobService(control).request_cancel(owner_id, job_id)
                control.commit()
        return AttemptResult()

    SingleWorker(session_factory, handler).run_once()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "CANCELLED"
        assert session.query(AnalysisItem).filter_by(status="SUCCEEDED").count() == 1
        assert session.query(AnalysisItem).filter_by(status="CANCELLED").count() == 1
        assert session.query(ModelCall).count() == 1


def test_scope_change_before_dispatch_blocks_without_model_call(session_factory, owner_id):
    from app.capture.models import SourceRecord

    job_id = create_job(session_factory, owner_id)
    with session_factory() as session:
        record = session.query(SourceRecord).one()
        record.current_text = "预览后修改的合成正文"
        record.content_hash = "b" * 64
        record.content_version += 1
        record.version += 1
        session.commit()
    calls = []
    SingleWorker(session_factory, lambda item, attempt, sink: calls.append(attempt)).run_once()
    assert calls == []
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "SECURITY_BLOCKED"
        assert session.query(ModelCall).count() == 0


def test_two_workers_cannot_claim_same_job_concurrently(session_factory, owner_id):
    from concurrent.futures import ThreadPoolExecutor

    job_id = create_job(session_factory, owner_id)

    def claim(index):
        worker = SingleWorker(session_factory, lambda item, attempt, sink: AttemptResult(),
                              worker_id=f"worker-{index}")
        return worker.claim_one()

    with ThreadPoolExecutor(max_workers=2) as pool:
        claimed = list(pool.map(claim, range(2)))
    assert claimed.count(job_id) == 1, claimed
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "RUNNING"
        assert job.worker_id in {"worker-0", "worker-1"}


def test_gateway_metadata_sink_updates_current_attempt(session_factory, owner_id):
    from decimal import Decimal

    from app.model_gateway.base import CallStatus, ModelCallMetadata

    job_id = create_job(session_factory, owner_id)
    gateway_call_id = "11111111-1111-4111-8111-111111111111"

    def handler(item, attempt, sink):
        now = clock_now()
        sink(ModelCallMetadata(
            call_id=gateway_call_id, trace_id="system", provider="fake", model="fake-model",
            prompt_id="fact.v1", prompt_version="v1", prompt_sha256="b" * 64,
            schema_version="synthetic-output-v1", status=CallStatus.SUCCEEDED,
            error_class=None, input_tokens=12, output_tokens=7,
            estimated_cost=Decimal("0"), currency=None, latency_ms=3,
            started_at=now, finished_at=now,
        ))
        return AttemptResult(metadata_recorded=True)

    SingleWorker(session_factory, handler, rethrow_handler_errors=True).run_once()
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SUCCEEDED", (job.status, job.error_code)
        call = session.query(ModelCall).one()
        assert call.call_id == gateway_call_id
        assert call.prompt_id == "fact.v1"
        assert call.prompt_sha256 == "b" * 64
        assert call.input_tokens == 12 and call.output_tokens == 7
        assert call.status == "SUCCEEDED"


def clock_now():
    return datetime(2026, 12, 14, tzinfo=timezone.utc)


def test_retry_budget_block_prevents_new_call(session_factory, owner_id):
    with session_factory() as session:
        from tests.grants.factories import create_record, create_test_policy

        create_test_policy(
            session, owner_id, max_total_calls=1, max_total_output_tokens=10,
            max_calls_per_batch=1, max_output_tokens_per_batch=10,
        )
        record = create_record(session, owner_id)
        grant = make_confirmed_grant(session, owner_id, records=[record])
        job = JobService(session).create(owner_id, grant.id, max_attempts=2, idempotency_key="b")
        job_id = job.id
        session.commit()
    calls = []

    def handler(item, attempt, sink):
        calls.append(attempt)
        return AttemptResult(status="FAILED_RETRYABLE", error_code="TRANSIENT")

    worker = SingleWorker(session_factory, handler)
    worker.run_once()
    worker.run_once()
    assert len(calls) == 1
    with session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "BUDGET_BLOCKED"
        assert session.query(ModelCall).count() == 1
