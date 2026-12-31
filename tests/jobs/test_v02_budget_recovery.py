from __future__ import annotations

from datetime import timedelta

import pytest

from app.budget.models import BudgetPolicy, BudgetUsage
from app.budget.service import BudgetService
from app.db.base import utc_now
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall
from app.jobs.service import JobService
from app.jobs.worker import AttemptResult, SingleWorker
from tests.jobs.factories import make_confirmed_grant
from tests.grants.factories import create_record


def _persist_test_fact_result(session, item, attempt) -> str:
    """Worker finalize callback: create real result rows without a model call."""
    from app.db.base import new_uuid
    from app.workflows.models import FactCandidate, FactExtractionRun

    now = utc_now()
    run = FactExtractionRun(
        id=new_uuid(), job_id=item.job_id, item_id=item.id,
        source_record_id=item.source_record_id, attempt_no=attempt,
        content_hash=item.input_content_hash, status="CANDIDATES_PENDING",
        unresolved_json=[], prompt_id="fact.v1", prompt_version="v1",
        prompt_sha256="a" * 64, created_at=now,
    )
    session.add(run)
    session.flush()
    session.add(FactCandidate(
        id=new_uuid(), run_id=run.id, job_id=item.job_id, item_id=item.id,
        source_record_id=item.source_record_id,
        candidate_key=f"budget-test-{attempt}", status="PENDING_REVIEW",
        evidence_status="LOCATABLE", statement="Budget boundary synthetic candidate",
        event_key="NONE", payload_json={"statement": "Budget boundary synthetic candidate"},
        content_hash=item.input_content_hash, created_at=now,
    ))
    session.flush()
    return run.id


def _job(session_factory, owner_id, *, count=2, total_tokens=4000, total_calls=100, key="v02-budget"):
    with session_factory() as session:
        from tests.grants.factories import create_test_policy

        create_test_policy(
            session, owner_id,
            max_total_calls=100,
            max_total_output_tokens=max(4000, total_tokens),
            max_calls_per_batch=count,
            max_output_tokens_per_batch=2000 * count,
            output_tokens_per_call=2000,
        )
        records = [create_record(session, owner_id) for _ in range(count)]
        grant = make_confirmed_grant(session, owner_id, records=records)
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1, idempotency_key=key
        )
        policy = session.get(BudgetPolicy, grant.budget_policy_id)
        policy.max_total_calls = total_calls
        policy.max_total_output_tokens = max(4000, total_tokens)
        session.commit()
        return job.id, grant.budget_policy_id


def test_actual_overage_stops_next_item_and_keeps_success(session_factory, owner_id) -> None:
    job_id, policy_id = _job(session_factory, owner_id, total_tokens=2500)
    calls = []

    def handler(item, attempt, sink):
        calls.append(item.id)
        return AttemptResult(output_tokens=4420 if len(calls) == 1 else 10)

    worker = SingleWorker(session_factory, handler)
    assert worker.run_once() == job_id

    with session_factory() as session:
        session.expire_all()
        job = session.get(AnalysisJob, job_id)
        assert job.status == "PARTIAL_SUCCESS"
        assert len(calls) == 1
        statuses = [item.status for item in job.items]
        assert "SUCCEEDED" in statuses and "BUDGET_BLOCKED" in statuses
        policy = session.get(BudgetPolicy, policy_id)
        summary = BudgetService(session).policy_usage_summary(policy_id)
        assert summary["consumed_output_tokens"] == 4420
        assert summary["over_limit"] is True
        assert policy.usage.reserved_output_tokens == 0
        assert job.initial_released_calls == 1


@pytest.mark.parametrize(
    ("first_output", "expected_calls", "expected_job_status"),
    [
        # consumed=1000 + reserved=2000 < max=4000：允许第二项。
        (1000, 2, "SUCCEEDED"),
        # 首项结算后 consumed=2000 + reserved=2000 == max=4000：仍允许第二项。
        (2000, 2, "SUCCEEDED"),
        # consumed=4000 + reserved=2000 > max=4000：这是超额停止，不是等值。
        (4000, 1, "PARTIAL_SUCCESS"),
    ],
)
def test_output_cap_boundary_controls_next_item(
    session_factory, owner_id, first_output, expected_calls, expected_job_status
) -> None:
    job_id, policy_id = _job(
        session_factory, owner_id, count=2, total_tokens=4000,
        key=f"v02-cap-{first_output}",
    )
    calls = []

    def handler(item, attempt, sink):
        calls.append(item.id)
        return AttemptResult(
            status="NEEDS_REVIEW", output_tokens=first_output,
            finalize=_persist_test_fact_result,
        )

    SingleWorker(session_factory, handler, rethrow_handler_errors=True).run_once()
    assert len(calls) == expected_calls
    with session_factory() as session:
        from app.workflows.models import FactCandidate, FactExtractionRun

        job = session.get(AnalysisJob, job_id)
        assert job.status == expected_job_status
        first_run_id = job.items[0].result_ref
        assert first_run_id
        assert session.get(FactExtractionRun, first_run_id) is not None
        first_candidate = session.query(FactCandidate).filter_by(run_id=first_run_id).one()
        assert first_candidate.payload_json["statement"] == "Budget boundary synthetic candidate"
        if expected_calls == 1:
            assert job.items[0].status == "SUCCEEDED"
            assert job.items[1].status == "BUDGET_BLOCKED"
            assert job.items[1].result_ref is None
        else:
            assert [item.status for item in job.items] == ["SUCCEEDED", "SUCCEEDED"]
        policy = session.get(BudgetPolicy, policy_id)
        assert policy.usage.reserved_output_tokens == 0


def test_blocking_without_success_marks_whole_job_budget_blocked(
    session_factory, owner_id
) -> None:
    job_id, policy_id = _job(session_factory, owner_id, count=2, key="v02-no-success-block")
    with session_factory() as session:
        policy = session.get(BudgetPolicy, policy_id)
        policy.max_total_output_tokens = 2500
        session.commit()

    calls = []
    SingleWorker(
        session_factory,
        lambda *args: calls.append(args[0].id) or AttemptResult(output_tokens=100),
    ).run_once()
    assert calls == []
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "BUDGET_BLOCKED"
        assert all(item.status == "BUDGET_BLOCKED" for item in job.items)
        assert all(item.result_ref is None for item in job.items)
        policy = session.get(BudgetPolicy, policy_id)
        assert policy.usage.reserved_calls == 0
        assert policy.usage.reserved_output_tokens == 0


def test_current_job_release_preserves_other_grant_reservation(
    session_factory, owner_id
) -> None:
    from app.grants.models import ModelGrant

    job_id, policy_id = _job(session_factory, owner_id, count=2, total_tokens=8000, key="v02-other-grant")
    with session_factory() as session:
        other_record = create_record(session, owner_id, text="other grant synthetic")
        other_grant = make_confirmed_grant(session, owner_id, records=[other_record])
        other_grant_id = other_grant.id
        other_hash = other_record.content_hash
        other_job = JobService(session).create(
            owner_id, other_grant.id, max_attempts=1, idempotency_key="other-grant-job"
        )
        other_job_id = other_job.id
        other_job_before = (
            other_job.status,
            other_job.initial_reserved_calls,
            other_job.initial_released_calls,
            other_job.attempt_count,
        )
        other_grant_before = (
            other_grant.status,
            other_grant.budget_state,
            other_grant.consumed_at,
        )
        other_usage_id = other_grant.budget_usage_id
        session.commit()

    calls = []

    def overage_handler(item, attempt, sink):
        calls.append(item.id)
        return AttemptResult(
            status="NEEDS_REVIEW", output_tokens=4420,
            finalize=_persist_test_fact_result,
        )

    SingleWorker(session_factory, overage_handler, rethrow_handler_errors=True).run_once()
    assert len(calls) == 1
    with session_factory() as session:
        from app.workflows.models import FactCandidate, FactExtractionRun

        job = session.get(AnalysisJob, job_id)
        assert job.status == "PARTIAL_SUCCESS"
        kept_run_id = job.items[0].result_ref
        assert kept_run_id
        assert session.get(FactExtractionRun, kept_run_id) is not None
        assert session.query(FactCandidate).filter_by(run_id=kept_run_id).one() is not None
        other = session.get(ModelGrant, other_grant_id)
        other_job = session.get(AnalysisJob, other_job_id)
        assert (other.status, other.budget_state, other.consumed_at) == other_grant_before
        assert other.budget_usage_id == other_usage_id
        assert other.record_count == 1
        assert other.input_snapshot_json[0]["content_hash"] == other_hash
        assert (
            other_job.status,
            other_job.initial_reserved_calls,
            other_job.initial_released_calls,
            other_job.attempt_count,
        ) == other_job_before
        policy = session.get(BudgetPolicy, policy_id)
        assert policy.usage.reserved_calls == 1
        assert policy.usage.reserved_output_tokens == 2000
        assert policy.usage.consumed_output_tokens == 4420


def test_call_count_exhaustion_blocks_before_next_handler(session_factory, owner_id) -> None:
    job_id, policy_id = _job(session_factory, owner_id, count=2, total_calls=2)
    calls = []

    def handler(item, attempt, sink):
        calls.append(item.id)
        if len(calls) == 1:
            # 模拟另一 grant/进程已消耗最后一次调用；本 job 的既有预留不能绕过总上限。
            from sqlalchemy import update

            from app.budget.models import BudgetUsage

            with session_factory() as other:
                policy = other.get(BudgetPolicy, policy_id)
                other.execute(
                    update(BudgetUsage)
                    .where(BudgetUsage.id == policy.usage.id)
                    .values(consumed_calls=BudgetUsage.consumed_calls + 1)
                )
                other.commit()
        return AttemptResult(output_tokens=100)

    SingleWorker(session_factory, handler).run_once()
    assert len(calls) == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "PARTIAL_SUCCESS"
        assert all(item.status in {"SUCCEEDED", "BUDGET_BLOCKED"} for item in job.items)
        assert session.query(ModelCall).count() == 1


def test_unknown_stops_remaining_items_and_releases_only_unstarted_reservation(
    session_factory, owner_id
) -> None:
    job_id, policy_id = _job(session_factory, owner_id, count=2, key="v02-unknown-release")
    calls = []

    def handler(item, attempt, sink):
        calls.append(item.id)
        return AttemptResult(status="UNKNOWN_OUTCOME", error_code="UPSTREAM_UNKNOWN")

    SingleWorker(session_factory, handler).run_once()
    assert len(calls) == 1
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        policy = session.get(BudgetPolicy, policy_id)
        assert job.status == "UNKNOWN_OUTCOME"
        assert [item.status for item in job.items].count("CANCELLED") == 1
        assert job.initial_released_calls == 1
        assert policy.usage.reserved_calls == 0
        assert policy.usage.reserved_output_tokens == 0
        assert policy.usage.consumed_calls == 1
        assert policy.usage.consumed_output_tokens == 2000


def test_lost_lease_late_actual_usage_settles_once_without_replay(
    session_factory, owner_id
) -> None:
    from decimal import Decimal

    from app.model_gateway.base import CallStatus, ModelCallMetadata

    job_id, policy_id = _job(session_factory, owner_id, count=1, key="v02-late-usage")
    attempts = []

    def recover_then_record_late_usage(item, attempt, sink):
        attempts.append(attempt)
        with session_factory() as session:
            job = session.get(AnalysisJob, job_id)
            job.lease_expires_at = utc_now() - timedelta(seconds=1)
            session.commit()
        assert SingleWorker(
            session_factory, lambda *args: pytest.fail("recovery must not replay")
        ).recover_expired() == 1
        now = utc_now()
        sink(ModelCallMetadata(
            call_id="late-usage-call", trace_id="system", provider="fake",
            model="fake-model", prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="a" * 64, schema_version="fact-candidate-v1",
            status=CallStatus.UNKNOWN, error_class=None, input_tokens=494,
            output_tokens=1686, estimated_cost=Decimal("0"), currency=None,
            latency_ms=1, started_at=now, finished_at=now,
        ))
        return AttemptResult(
            status="UNKNOWN_OUTCOME", error_code="HANDLER_OUTCOME_UNKNOWN",
            metadata_recorded=True,
        )

    worker = SingleWorker(session_factory, recover_then_record_late_usage)
    worker.run_once()
    assert attempts == [1]

    with session_factory() as session:
        call = session.query(ModelCall).one()
        policy = session.get(BudgetPolicy, policy_id)
        job = session.get(AnalysisJob, job_id)
        assert job.status == "UNKNOWN_OUTCOME"
        assert call.settlement_status == "ACTUAL"
        assert policy.usage.consumed_output_tokens == 1686
        assert policy.usage.consumed_calls == 1


def test_recorded_sink_usage_is_not_overwritten_by_empty_exception_result(
    session_factory, owner_id
) -> None:
    from decimal import Decimal

    from app.model_gateway.base import CallStatus, ModelCallMetadata

    job_id, _policy_id = _job(session_factory, owner_id, count=1, key="v02-sink-priority")

    def sink_then_raise(item, attempt, sink):
        now = utc_now()
        sink(ModelCallMetadata(
            call_id="sink-before-exception", trace_id="system", provider="bailian",
            model="qwen-test", prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="b" * 64, schema_version="fact-candidate-v1",
            status=CallStatus.SUCCEEDED, error_class=None, input_tokens=494,
            output_tokens=1686, estimated_cost=Decimal("0"), currency=None,
            latency_ms=7, started_at=now, finished_at=now,
        ))
        raise RuntimeError("simulated exception after metadata commit")

    SingleWorker(session_factory, sink_then_raise).run_once()
    with session_factory() as session:
        call = session.query(ModelCall).one()
        assert call.provider == "bailian"
        assert call.model == "qwen-test"
        assert call.prompt_sha256 == "b" * 64
        assert call.input_tokens == 494
        assert call.output_tokens == 1686
        assert call.settlement_status == "ACTUAL"
        # Sink 表示网关调用成功；后续业务异常只让 Job 变 UNKNOWN，不把调用改失败。
        assert call.status == "SUCCEEDED"
        job = session.get(AnalysisJob, job_id)
        assert job.status == "UNKNOWN_OUTCOME"


def test_lost_lease_result_usage_is_recorded_and_settled_without_business_success(
    session_factory, owner_id
) -> None:
    job_id, policy_id = _job(session_factory, owner_id, count=1, key="v02-late-result-usage")

    def recover_then_return_usage(item, attempt, sink):
        with session_factory() as session:
            job = session.get(AnalysisJob, job_id)
            job.lease_expires_at = utc_now() - timedelta(seconds=1)
            session.commit()
        assert SingleWorker(
            session_factory, lambda *args: pytest.fail("recovery must not replay")
        ).recover_expired() == 1
        return AttemptResult(
            status="UNKNOWN_OUTCOME",
            error_code="HANDLER_OUTCOME_UNKNOWN",
            input_tokens=494,
            output_tokens=1686,
        )

    SingleWorker(session_factory, recover_then_return_usage).run_once()
    with session_factory() as session:
        call = session.query(ModelCall).one()
        policy = session.get(BudgetPolicy, policy_id)
        job = session.get(AnalysisJob, job_id)
        assert call.status == "UNKNOWN"
        assert call.input_tokens == 494
        assert call.output_tokens == 1686
        assert call.settlement_status == "ACTUAL"
        assert call.settlement_version == 2
        assert policy.usage.consumed_output_tokens == 1686
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.items[0].status == "UNKNOWN_OUTCOME"


def test_lost_lease_late_definite_not_sent_corrects_budget_not_business_unknown(
    session_factory, owner_id
) -> None:
    job_id, policy_id = _job(session_factory, owner_id, count=1, key="v02-late-unsent")
    attempts = []

    def recover_then_return_definite_preflight_failure(item, attempt, sink):
        attempts.append(attempt)
        with session_factory() as session:
            job = session.get(AnalysisJob, job_id)
            job.lease_expires_at = utc_now() - timedelta(seconds=1)
            session.commit()
        assert SingleWorker(
            session_factory, lambda *args: pytest.fail("recovery must not replay")
        ).recover_expired() == 1
        return AttemptResult(
            status="SECURITY_BLOCKED",
            error_code="GRANT_SCOPE_CHANGED",
            not_sent=True,
        )

    worker = SingleWorker(
        session_factory, recover_then_return_definite_preflight_failure,
        rethrow_handler_errors=True,
    )
    worker.run_once()
    assert attempts == [1]

    with session_factory() as session:
        call = session.query(ModelCall).one()
        policy = session.get(BudgetPolicy, policy_id)
        job = session.get(AnalysisJob, job_id)
        item = job.items[0]
        assert call.status == "NOT_SENT"
        assert call.error_class == "GRANT_SCOPE_CHANGED"
        assert call.settlement_status == "UNSENT_REFUNDED"
        assert call.settlement_version == 2
        assert policy.usage.consumed_calls == 0
        assert policy.usage.consumed_output_tokens == 0
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.unknown_outcome is True
        assert job.error_code == "LEASE_EXPIRED_OUTCOME_UNKNOWN"
        assert item.status == "UNKNOWN_OUTCOME"

        # 模拟同一晚到收尾被重复执行：不得再次退款或推进结算版本。
        from app.budget.service import BudgetService

        BudgetService(session).settle_model_call(call, not_sent=True)
        session.commit()
        assert call.settlement_version == 2
        session.refresh(policy.usage)
        assert policy.usage.consumed_calls == 0
        assert policy.usage.consumed_output_tokens == 0


def test_stale_release_claim_cannot_refund_same_reservation_twice(
    session_factory, owner_id
) -> None:
    from app.jobs.service import JobError

    job_id, policy_id = _job(session_factory, owner_id, count=2, key="v02-release-cas")
    with session_factory() as session:
        # 同策略另一授权仍持有 2 个调用预留，作为“不得被挪用”的哨兵。
        policy = session.get(BudgetPolicy, policy_id)
        policy.max_calls_per_batch = 4
        policy.max_output_tokens_per_batch = 8000
        policy.max_total_output_tokens = 8000
        other_records = [create_record(session, owner_id) for _ in range(2)]
        make_confirmed_grant(session, owner_id, records=other_records)
        session.commit()

    with session_factory() as stale_session:
        stale_job = stale_session.get(AnalysisJob, job_id)
        assert len(stale_job.items) == 2
        stale_session.expunge(stale_job)

    with session_factory() as other_session:
        other_job = other_session.get(AnalysisJob, job_id)
        JobService(other_session).release_unstarted(owner_id, other_job)
        assert other_job.initial_released_calls == 2
        other_session.commit()

    with session_factory() as session:
        session.add(stale_job)
        with pytest.raises(JobError) as caught:
            JobService(session).release_unstarted(owner_id, stale_job)
        assert caught.value.code == "JOB_RELEASE_CONFLICT"
        session.rollback()
        policy = session.get(BudgetPolicy, policy_id)
        assert policy.usage.reserved_calls == 2
        assert policy.usage.reserved_output_tokens == 4000


def test_expired_unknown_recovery_settles_existing_usage_without_replay(
    session_factory, owner_id
) -> None:
    from decimal import Decimal

    from app.model_gateway.base import CallStatus, ModelCallMetadata

    job_id, policy_id = _job(session_factory, owner_id, count=1, key="v02-recovery")
    calls = []

    def crash_after_sink(item, attempt, sink):
        calls.append(item.id)
        now = utc_now()
        sink(ModelCallMetadata(
            call_id="recovery-gateway-call", trace_id="system", provider="fake",
            model="fake-model", prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="a" * 64, schema_version="fact-candidate-v1",
            status=CallStatus.UNKNOWN, error_class=None, input_tokens=494,
            output_tokens=1686, estimated_cost=Decimal("0"), currency=None,
            latency_ms=1, started_at=now, finished_at=now,
        ))
        raise RuntimeError("simulated process crash before worker finalization")

    worker = SingleWorker(session_factory, crash_after_sink, rethrow_handler_errors=True)
    with pytest.raises(RuntimeError):
        worker.run_once()
    assert len(calls) == 1

    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        job.status = "RUNNING"
        job.lease_expires_at = utc_now() - timedelta(seconds=1)
        session.commit()

    recovered = SingleWorker(session_factory, lambda *args: pytest.fail("must not replay"))
    assert recovered.recover_expired() == 1
    with session_factory() as session:
        call = session.query(ModelCall).one()
        assert call.settlement_status == "ACTUAL"
        assert call.output_tokens == 1686
        assert session.get(BudgetUsage, call and session.get(BudgetPolicy, policy_id).usage.id).consumed_output_tokens == 1686
        job = session.get(AnalysisJob, job_id)
        assert job.status == "UNKNOWN_OUTCOME"
        assert job.items[0].status == "UNKNOWN_OUTCOME"
