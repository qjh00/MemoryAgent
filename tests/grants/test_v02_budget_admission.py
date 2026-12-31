from __future__ import annotations

import pytest

from app.budget.models import BudgetPolicy
from app.budget.service import BudgetError, BudgetService
from tests.grants.factories import create_test_policy


def _usage(session, owner_id, *, consumed, reserved, max_output=6000):
    policy = create_test_policy(
        session,
        owner_id,
        max_total_calls=100,
        max_total_output_tokens=max_output,
        output_tokens_per_call=2000,
    )
    policy.usage.consumed_calls = 1
    policy.usage.consumed_output_tokens = consumed
    policy.usage.reserved_calls = 2
    policy.usage.reserved_output_tokens = reserved
    session.commit()
    return policy.id


@pytest.mark.parametrize(
    ("consumed", "reserved", "max_output", "should_pass"),
    [
        # A>E 后 consumed+reserved=6500>6000：即使本笔 E 已预留也禁止转换。
        (2500, 4000, 6000, False),
        # 恰好等于上限允许；转换只把 E 从 reserved 移到 consumed，不能重复相加。
        (2000, 4000, 6000, True),
        (1000, 4000, 6000, True),
    ],
)
def test_atomic_total_output_admission(
    session_factory, owner_id, consumed, reserved, max_output, should_pass
) -> None:
    with session_factory() as session:
        policy_id = _usage(
            session, owner_id,
            consumed=consumed, reserved=reserved, max_output=max_output,
        )
        policy = session.get(BudgetPolicy, policy_id)
        service = BudgetService(session)
        if should_pass:
            service.consume_reserved(
                policy, policy.usage, calls=1, tokens=2000, enforce_total=True
            )
            session.commit()
            assert policy.usage.consumed_output_tokens == consumed + 2000
            assert policy.usage.reserved_output_tokens == reserved - 2000
        else:
            with pytest.raises(BudgetError) as caught:
                service.consume_reserved(
                    policy, policy.usage, calls=1, tokens=2000, enforce_total=True
                )
            assert caught.value.code == "BUDGET_BLOCKED"
            session.rollback()
            fresh = session.get(policy.__class__, policy_id)
            assert fresh.usage.consumed_output_tokens == consumed
            assert fresh.usage.reserved_output_tokens == reserved


def test_atomic_admission_still_requires_own_reservation(session_factory, owner_id) -> None:
    with session_factory() as session:
        from app.budget.models import BudgetPolicy

        policy_id = _usage(session, owner_id, consumed=0, reserved=1000)
        policy = session.get(BudgetPolicy, policy_id)
        with pytest.raises(BudgetError) as caught:
            BudgetService(session).consume_reserved(
                policy, policy.usage, calls=1, tokens=2000, enforce_total=True
            )
        assert caught.value.code == "BUDGET_BLOCKED"
        session.rollback()
