from __future__ import annotations

from datetime import timedelta

import pytest

from app.analysis_limits import (
    Q07_GRANT_TTL,
    Q07_MAX_ATTEMPTS,
    Q07_MAX_CALLS_PER_BATCH,
    Q07_MAX_OUTPUT_TOKENS_PER_BATCH,
    Q07_MAX_RECORDS_PER_BATCH,
    Q07_OUTPUT_TOKENS_PER_CALL,
    Q07_WORKER_LEASE_SECONDS,
)
from app.budget.service import BudgetService
from app.db.base import utc_now
from app.grants.service import GRANT_TTL, GrantError, GrantService
from app.jobs.service import JobService
from tests.grants.factories import create_record, create_test_policy


def test_q07_approved_constants_are_consistent():
    assert Q07_MAX_RECORDS_PER_BATCH == 10
    assert Q07_OUTPUT_TOKENS_PER_CALL == 2000
    assert Q07_MAX_ATTEMPTS == 2
    assert Q07_MAX_CALLS_PER_BATCH == 20
    assert Q07_MAX_OUTPUT_TOKENS_PER_BATCH == 40_000
    assert Q07_WORKER_LEASE_SECONDS == 180
    assert GRANT_TTL == timedelta(minutes=15) == Q07_GRANT_TTL


def test_q07_batch_limit_and_token_reservation(session_factory, owner_id):
    with session_factory() as session:
        BudgetService(session).create_q07_policy(
            owner_id,
            max_total_calls=20,
            max_total_output_tokens=40_000,
            expires_at=utc_now() + timedelta(days=1),
        )
        records = [create_record(session, owner_id) for _ in range(11)]
        session.flush()
        with pytest.raises(GrantError) as caught:
            GrantService(session).preview(owner_id, "FACT_EXTRACT", [r.id for r in records])
        assert caught.value.code == "GRANT_INVALID_SELECTION"

        grant = GrantService(session).preview(
            owner_id, "FACT_EXTRACT", [r.id for r in records[:10]]
        )
        assert grant.record_count == 10
        confirmed = GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint, idempotency_key="q07-10"
        )
        assert confirmed.budget_state == "RESERVED"
        from app.budget.models import BudgetPolicy, BudgetUsage

        policy = session.get(BudgetPolicy, confirmed.budget_policy_id)
        usage = session.get(BudgetUsage, confirmed.budget_usage_id)
        assert policy.max_records_per_batch == 10
        assert policy.max_calls_per_batch == 20
        assert policy.max_output_tokens_per_batch == 40_000
        assert policy.output_tokens_per_call == 2000
        assert usage.reserved_calls == 10
        assert usage.reserved_output_tokens == 20_000
        session.rollback()


def test_q07_budget_shortfall_blocks_entire_confirmation(session_factory, owner_id):
    with session_factory() as session:
        policy = BudgetService(session).create_q07_policy(
            owner_id,
            max_total_calls=10,
            max_total_output_tokens=20_000,
            expires_at=utc_now() + timedelta(days=1),
        )
        records = [create_record(session, owner_id) for _ in range(10)]
        session.flush()
        grant = GrantService(session).preview(
            owner_id, "FACT_EXTRACT", [r.id for r in records]
        )
        # I-4 correctly rejects an already-short preview. Tighten only after
        # preview to preserve this test's whole-batch confirm atomicity target.
        policy.max_total_calls = 9
        policy.max_total_output_tokens = 18_000
        session.flush()
        with pytest.raises(GrantError) as caught:
            GrantService(session).confirm(
                owner_id, grant.id, grant.request_fingerprint,
                idempotency_key="q07-shortfall",
            )
        assert caught.value.code == "BUDGET_BLOCKED"
        from app.budget.models import BudgetUsage

        usage = session.query(BudgetUsage).one()
        assert usage.reserved_calls == 0
        assert usage.reserved_output_tokens == 0
        session.rollback()


def test_q07_rejects_more_than_two_attempts(session_factory, owner_id):
    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = GrantService(session).preview(owner_id, "FACT_EXTRACT", [record.id])
        GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint, idempotency_key="q07-attempt"
        )
        with pytest.raises(Exception) as caught:
            JobService(session).create(
                owner_id, grant.id, max_attempts=3, idempotency_key="too-many"
            )
        assert getattr(caught.value, "code", None) == "JOB_INVALID_ATTEMPTS"
        session.rollback()
