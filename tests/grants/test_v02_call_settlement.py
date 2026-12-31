from __future__ import annotations

import pytest

from app.budget.models import BudgetPolicy
from app.db.base import new_uuid, utc_now
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall
from tests.jobs.factories import make_confirmed_grant


@pytest.fixture
def session(session_factory):
    with session_factory() as value:
        yield value


def _call(session, owner_id, *, output=1686, input_tokens=494):
    grant = make_confirmed_grant(
        session,
        owner_id,
        max_total_calls=3,
        max_total_output_tokens=6000,
        max_output_tokens_per_batch=2000,
        output_tokens_per_call=2000,
    )
    from app.jobs.service import JobService

    now = utc_now()
    suffix = new_uuid()
    job = JobService(session).create(
        owner_id, grant.id, max_attempts=1, idempotency_key=f"job-{suffix}"
    )
    item = job.items[0]
    job.status = "RUNNING"
    job.attempt_count = 1
    item.status = "RUNNING"
    item.attempt_count = 1
    call = ModelCall(
        id=f"call-{suffix}", job_id=job.id, item_id=item.id, attempt_no=1,
        call_id=f"gateway-{suffix}", trace_id="settle-test", provider="fake",
        model="fake-model", prompt_id="fact.v1", prompt_version="v1",
        prompt_sha256="a" * 64, schema_version="fact-candidate-v1", status="SUCCEEDED",
        input_tokens=input_tokens, output_tokens=output,
        reserved_output_tokens=2000, settlement_status="PENDING", settlement_version=0,
        latency_ms=1,
        started_at=now, finished_at=now, created_at=now,
    )
    session.add_all([job, item, call])
    session.flush()
    from app.budget.service import BudgetService

    budget = BudgetService(session)
    policy = session.get(BudgetPolicy, grant.budget_policy_id)
    budget.consume_reserved(policy, policy.usage, calls=1, tokens=2000)
    return call, policy


@pytest.mark.parametrize(("actual", "expected"), [(1686, 1686), (4420, 4420), (2000, 2000)])
def test_actual_output_adjusts_reservation_once(session, owner_id, actual, expected) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=actual)
    service = BudgetService(session)
    service.settle_model_call(call)
    service.settle_model_call(call)
    session.refresh(policy.usage)

    assert policy.usage.consumed_calls == 1
    assert policy.usage.consumed_output_tokens == expected
    assert policy.usage.reserved_calls == 0
    assert policy.usage.reserved_output_tokens == 0
    assert call.settlement_status == "ACTUAL"
    assert call.reserved_output_tokens == 2000
    assert call.settled_at is not None
    assert call.settlement_version == 1


def test_missing_usage_keeps_estimate_and_input_is_not_zero(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=None, input_tokens=None)
    BudgetService(session).settle_model_call(call)
    session.refresh(policy.usage)
    summary = BudgetService(session).policy_usage_summary(policy.id)

    assert policy.usage.consumed_output_tokens == 2000
    assert call.settlement_status == "ESTIMATED_USAGE_MISSING"
    assert call.input_tokens is None and call.output_tokens is None
    assert summary["known_input_tokens"] == 0
    assert summary["input_missing_calls"] == 1
    assert summary["consumed_output_tokens"] == 2000


def test_known_input_is_summed_without_changing_output_budget(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, input_tokens=494)
    service = BudgetService(session)
    service.settle_model_call(call)
    summary = service.policy_usage_summary(policy.id)

    assert summary["known_input_tokens"] == 494
    assert summary["input_missing_calls"] == 0
    assert summary["estimated_or_unknown_output_calls"] == 0


def test_consume_reserved_total_guard_rejects_stale_overspend(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=100, input_tokens=10)
    usage = policy.usage
    # 模拟另一执行流在本事务读取后把 consumed_calls 推到上限边缘。
    policy.max_total_calls = 1
    usage.consumed_calls = 1
    usage.reserved_calls = 1
    session.flush()
    from app.budget.service import BudgetError

    with pytest.raises(BudgetError) as caught:
        BudgetService(session).consume_reserved(
            policy, usage, calls=1, tokens=0, enforce_total=True
        )
    assert caught.value.code == "BUDGET_BLOCKED"


def test_late_actual_usage_updates_estimate_only_once(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=None, input_tokens=None)
    service = BudgetService(session)
    service.settle_model_call(call)
    assert call.settlement_status == "ESTIMATED_USAGE_MISSING"

    call.output_tokens = 1686
    session.flush()
    service.settle_model_call(call)
    service.settle_model_call(call)
    session.refresh(policy.usage)
    assert policy.usage.consumed_output_tokens == 1686
    assert call.settlement_status == "ACTUAL"
    assert call.settlement_version == 2


def test_unsent_refund_is_idempotent_and_unknown_is_not_refunded(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=None, input_tokens=None)
    service = BudgetService(session)
    service.settle_model_call(call, not_sent=True)
    service.settle_model_call(call, not_sent=True)
    session.refresh(policy.usage)
    assert policy.usage.consumed_calls == 0
    assert policy.usage.consumed_output_tokens == 0
    assert call.settlement_status == "UNSENT_REFUNDED"

    estimated_call, estimated_policy = _call(
        session, owner_id, output=None, input_tokens=None
    )
    service.settle_model_call(estimated_call)
    assert estimated_call.settlement_status == "ESTIMATED_USAGE_MISSING"
    service.settle_model_call(estimated_call, not_sent=True)
    service.settle_model_call(estimated_call, not_sent=True)
    session.refresh(estimated_policy.usage)
    assert estimated_policy.usage.consumed_calls == 0
    assert estimated_policy.usage.consumed_output_tokens == 0
    assert estimated_call.settlement_status == "UNSENT_REFUNDED"

    unknown_call, unknown_policy = _call(session, owner_id, output=None, input_tokens=None)
    unknown_call.status = "UNKNOWN"
    session.flush()
    service.settle_model_call(unknown_call)
    service.settle_model_call(unknown_call)
    session.refresh(unknown_policy.usage)
    assert unknown_policy.usage.consumed_calls == 1
    assert unknown_policy.usage.consumed_output_tokens == 2000
    assert unknown_call.settlement_status == "ESTIMATED_USAGE_MISSING"


def test_estimated_status_with_output_rejects_contradictory_not_sent(session, owner_id) -> None:
    from app.budget.service import BudgetError, BudgetService

    call, policy = _call(session, owner_id, output=None, input_tokens=None)
    service = BudgetService(session)
    service.settle_model_call(call)
    session.commit()
    assert call.settlement_status == "ESTIMATED_USAGE_MISSING"
    call.output_tokens = 1686
    session.commit()
    call_id, policy_id = call.id, policy.id
    with pytest.raises(BudgetError) as caught:
        service.settle_model_call(call, not_sent=True)
    assert caught.value.code == "SETTLEMENT_STATE_INVALID"
    session.rollback()
    persisted_call = session.get(ModelCall, call_id)
    persisted_policy = session.get(BudgetPolicy, policy_id)
    assert persisted_call.output_tokens == 1686
    assert persisted_call.settlement_status == "ESTIMATED_USAGE_MISSING"
    assert persisted_call.settlement_version == 1
    assert persisted_policy.usage.consumed_calls == 1
    assert persisted_policy.usage.consumed_output_tokens == 2000


def test_actual_usage_cannot_be_overridden_by_late_not_sent(session, owner_id) -> None:
    from app.budget.service import BudgetService

    call, policy = _call(session, owner_id, output=1686, input_tokens=494)
    service = BudgetService(session)
    service.settle_model_call(call)
    assert call.settlement_status == "ACTUAL"
    assert service.settle_model_call(call, not_sent=True) == "ACTUAL"
    session.refresh(call)
    session.refresh(policy.usage)
    assert call.settlement_status == "ACTUAL"
    assert call.settlement_version == 1
    assert policy.usage.consumed_calls == 1
    assert policy.usage.consumed_output_tokens == 1686
