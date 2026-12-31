from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.orm import sessionmaker

from app.grants.service import GrantError, GrantService

from .factories import create_record, create_test_policy


def test_total_call_budget_blocks_confirmation_before_state_change(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        policy = create_test_policy(session, owner_id, max_total_calls=1)
        record = create_record(session, owner_id)
        grant = GrantService(session).preview(owner_id, "FACT_EXTRACT", [record.id])
        # I-4 intentionally rejects this at preview if already exhausted.
        # Tighten after preview to preserve this test's confirm-stage target.
        policy.max_total_calls = 0
        session.flush()
        with pytest.raises(GrantError) as caught:
            GrantService(session).confirm(
                owner_id, grant.id, grant.request_fingerprint, idempotency_key="budget-blocked-key"
            )
        assert caught.value.code == "BUDGET_BLOCKED"
        assert grant.status == "PREVIEW"
        assert policy.usage.reserved_calls == 0
        session.rollback()


def test_multi_record_grant_reserves_one_initial_call_per_record(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        policy = create_test_policy(
            session,
            owner_id,
            max_records_per_batch=3,
            max_calls_per_batch=3,
            max_total_calls=3,
            max_output_tokens_per_batch=30,
            max_total_output_tokens=30,
        )
        records = [create_record(session, owner_id) for _ in range(3)]
        grant = GrantService(session).preview(
            owner_id, "FACT_EXTRACT", [record.id for record in records]
        )
        GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint, idempotency_key="three-record-key"
        )
        assert grant.record_count == 3
        assert policy.usage.reserved_calls == 3
        assert policy.usage.reserved_output_tokens == 30
        session.rollback()


def test_output_token_budget_is_not_money_and_usage_is_nonnegative(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        policy = create_test_policy(
            session,
            owner_id,
            max_total_calls=5,
            max_total_output_tokens=10,
        )
        record = create_record(session, owner_id)
        grant = GrantService(session).preview(owner_id, "FACT_EXTRACT", [record.id])
        # Preserve the confirm-stage atomicity target after I-4 preview admission.
        policy.max_total_output_tokens = 9
        session.flush()
        with pytest.raises(GrantError) as caught:
            GrantService(session).confirm(
                owner_id, grant.id, grant.request_fingerprint, idempotency_key="token-blocked-key"
            )
        assert caught.value.code == "BUDGET_BLOCKED"
        assert policy.usage.reserved_output_tokens == 0
        assert policy.currency is None
        session.rollback()


def test_same_grant_concurrent_confirm_with_different_form_keys_reserves_once(
    session_factory: sessionmaker, owner_id: str
) -> None:
    grant_id = ""
    fingerprint = ""
    with session_factory() as session:
        create_test_policy(session, owner_id, max_total_calls=5)
        record = create_record(session, owner_id)
        grant = GrantService(session).preview(owner_id, "FACT_EXTRACT", [record.id])
        grant_id = grant.id
        fingerprint = grant.request_fingerprint
        session.commit()

    def confirm(index: int) -> str:
        with session_factory() as session:
            try:
                GrantService(session).confirm(
                    owner_id,
                    grant_id,
                    fingerprint,
                    idempotency_key=f"same-grant-different-key-{index}",
                )
                session.commit()
                return "CONFIRMED"
            except GrantError as exc:
                session.rollback()
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(confirm, range(2)))

    assert results.count("CONFIRMED") == 1, results
    assert results.count("GRANT_STATE_INVALID") == 1, results
    with session_factory() as session:
        from app.budget.models import BudgetUsage

        assert session.query(BudgetUsage).one().reserved_calls == 1


def test_concurrent_grants_cannot_exceed_total_call_budget(
    db_engine, session_factory: sessionmaker, owner_id: str
) -> None:
    grant_ids: list[str] = []
    fingerprints: list[str] = []
    with session_factory() as session:
        create_test_policy(session, owner_id, max_total_calls=2, max_calls_per_batch=2)
        for index in range(6):
            record = create_record(session, owner_id, text=f"合成并发记录 {index}")
            grant = GrantService(session).preview(
                owner_id, "FACT_EXTRACT", [record.id]
            )
            grant_ids.append(grant.id)
            fingerprints.append(grant.request_fingerprint)
        session.commit()

    def confirm(index: int) -> str:
        with session_factory() as session:
            try:
                GrantService(session).confirm(
                    owner_id,
                    grant_ids[index],
                    fingerprints[index],
                    idempotency_key=f"concurrent-form-{index}",
                )
                session.commit()
                return "CONFIRMED"
            except GrantError as exc:
                session.rollback()
                return exc.code

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(confirm, range(6)))

    assert results.count("CONFIRMED") == 2, results
    assert results.count("BUDGET_BLOCKED") == 4, results
    with session_factory() as session:
        from app.budget.models import BudgetUsage

        usage = session.query(BudgetUsage).one()
        assert usage.reserved_calls == 2
        assert usage.reserved_output_tokens == 20
