from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.base import utc_now
from app.grants.service import GrantError, GrantService

from tests.jobs.factories import make_confirmed_grant

from .factories import create_record


def _formal_policy(session, owner_id: str, *, calls: int = 3):
    from app.budget.service import BudgetService

    return BudgetService(session).create_external_synthetic_policy(
        owner_id,
        max_total_calls=calls,
        max_total_output_tokens=2000 * calls,
        expires_at=utc_now() + timedelta(hours=1),
    )


def _approve(session, owner_id, policy, records, **overrides):
    from app.grants.external_policy import ExternalApprovalService

    return ExternalApprovalService(session).create(
        owner_id,
        policy=policy,
        provider="bailian",
        model="qwen3.8-flash",
        action="FACT_EXTRACT",
        records=records,
        max_calls=1,
        max_attempts=1,
        expires_at=utc_now() + timedelta(minutes=15),
        **overrides,
    )


@pytest.fixture
def session(session_factory):
    with session_factory() as value:
        yield value


def test_fake_policy_selection_ignores_newer_formal_external_policy(
    session, owner_id
) -> None:
    from app.budget.service import BudgetService
    from tests.grants.factories import create_test_policy

    fake = create_test_policy(session, owner_id)
    _formal_policy(session, owner_id)
    selected = BudgetService(session).active_policy_for_identity(
        owner_id, provider="fake", model="fake-model"
    )
    assert selected.id == fake.id
    assert selected.is_test_only is True


def test_real_preview_requires_unique_exact_approval(session_factory, owner_id) -> None:
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 approved synthetic")
        session.commit()
        service = GrantService(session)
        with pytest.raises(GrantError) as caught:
            service.preview(
                owner_id, "FACT_EXTRACT", [record.id],
                provider="bailian", model="qwen3.8-flash",
                schema_version="fact-candidate-v1",
            )
        assert caught.value.code == "EXTERNAL_APPROVAL_REQUIRED"
        session.rollback()

        approval = _approve(session, owner_id, policy, [record])
        grant = service.preview(
            owner_id, "FACT_EXTRACT", [record.id],
            provider="bailian", model="qwen3.8-flash",
            schema_version="fact-candidate-v1",
        )
        assert grant.external_approval_id == approval.id
        assert grant.budget_policy_id is None  # bound atomically at confirmation


def test_cross_owner_approval_and_duplicate_ids_do_not_expand_scope(
    session_factory, owner_id
) -> None:
    from app.grants.external_policy import ExternalApprovalError
    from tests.grants.factories import ensure_owner

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 owner record")
        ensure_owner(session, "other-owner")
        other = create_record(session, "other-owner", text="V02 other owner")
        session.commit()
        with pytest.raises(ExternalApprovalError) as caught:
            _approve(session, owner_id, policy, [other])
        assert caught.value.code == "EXTERNAL_APPROVAL_SCOPE_INVALID"
        session.rollback()

        approval = _approve(session, owner_id, policy, [record])
        grant = GrantService(session).preview(
            owner_id, "FACT_EXTRACT", [record.id, record.id],
            provider="bailian", model="qwen3.8-flash",
            schema_version="fact-candidate-v1",
        )
        assert grant.record_count == 1
        assert grant.external_approval_id == approval.id


def test_approval_rejects_changed_hash_wrong_action_model_and_multiple_matches(
    session_factory, owner_id
) -> None:
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        first = create_record(session, owner_id, text="V02 first")
        second = create_record(session, owner_id, text="V02 second")
        _approve(session, owner_id, policy, [first])
        service = GrantService(session)

        with pytest.raises(GrantError) as caught:
            service.preview(
                owner_id, "FACT_EXTRACT", [second.id],
                provider="bailian", model="qwen3.8-flash",
                schema_version="fact-candidate-v1",
            )
        assert caught.value.code == "EXTERNAL_APPROVAL_MISMATCH"

        with pytest.raises(GrantError):
            service.preview(
                owner_id, "FACT_EXTRACT", [first.id],
                provider="bailian", model="other-model",
                schema_version="fact-candidate-v1",
            )

        _approve(session, owner_id, policy, [first])
        with pytest.raises(GrantError) as caught:
            service.preview(
                owner_id, "FACT_EXTRACT", [first.id],
                provider="bailian", model="qwen3.8-flash",
                schema_version="fact-candidate-v1",
            )
        assert caught.value.code == "EXTERNAL_APPROVAL_AMBIGUOUS"


def test_confirmation_rechecks_current_hash_and_scope(session_factory, owner_id) -> None:
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 before edit")
        _approve(session, owner_id, policy, [record])
        service = GrantService(session)
        grant = service.preview(
            owner_id, "FACT_EXTRACT", [record.id],
            provider="bailian", model="qwen3.8-flash",
            schema_version="fact-candidate-v1",
        )
        fingerprint = grant.request_fingerprint
        record.content_hash = "b" * 64
        session.flush()
        with pytest.raises(GrantError) as caught:
            service.confirm(owner_id, grant.id, fingerprint, idempotency_key="v02-confirm-changed")
        assert caught.value.code == "GRANT_SCOPE_CHANGED"


def test_legacy_real_model_grant_does_not_gain_external_permission(
    session_factory, owner_id
) -> None:
    with session_factory() as session:
        from tests.grants.factories import create_test_policy

        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = make_confirmed_grant(session, owner_id, records=[record])
        grant.provider = "bailian"
        grant.model = "qwen3.8-flash"
        grant.external_approval_id = None
        session.flush()
        with pytest.raises(GrantError) as caught:
            GrantService(session).assert_dispatchable(grant, [record])
        assert caught.value.code == "EXTERNAL_APPROVAL_REQUIRED"


def test_worker_dispatch_rechecks_approval_item_hash_independently(
    session_factory, owner_id
) -> None:
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 worker approval item")
        approval = _approve(session, owner_id, policy, [record])
        service = GrantService(session)
        grant = service.preview(
            owner_id, "FACT_EXTRACT", [record.id],
            provider="bailian", model="qwen3.8-flash",
            schema_version="fact-candidate-v1",
        )
        grant = service.confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key="v02-confirm-approval-item",
        )
        from app.grants.models import ExternalSendApprovalItem

        item = session.scalar(
            select(ExternalSendApprovalItem).where(
                ExternalSendApprovalItem.approval_id == approval.id
            )
        )
        item.content_hash = "d" * 64
        session.flush()
        with pytest.raises(GrantError) as caught:
            service.assert_dispatchable(grant, [record])
        assert caught.value.code == "EXTERNAL_APPROVAL_MISMATCH"


def test_worker_dispatch_rechecks_approval_after_confirmation(
    session_factory, owner_id
) -> None:
    from app.jobs.service import JobService

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 worker approval")
        approval = _approve(session, owner_id, policy, [record])
        service = GrantService(session)
        grant = service.preview(
            owner_id, "FACT_EXTRACT", [record.id],
            provider="bailian", model="qwen3.8-flash",
            schema_version="fact-candidate-v1",
        )
        grant = service.confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key="v02-confirm-worker",
        )
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1, idempotency_key="v02-approval-job"
        )
        record.content_hash = "c" * 64
        session.flush()
        with pytest.raises(GrantError) as caught:
            service.assert_dispatchable(grant, [record])
        assert caught.value.code == "EXTERNAL_APPROVAL_MISMATCH"
        assert approval.id == grant.external_approval_id
        assert job.id
