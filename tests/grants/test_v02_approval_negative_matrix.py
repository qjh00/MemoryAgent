from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.budget.models import BudgetUsage
from app.capture.models import SourceRecord
from app.db.base import utc_now
from app.grants.models import (
    ExternalSendApproval,
    ExternalSendApprovalItem,
    ModelGrant,
)
from app.grants.service import GrantError, GrantService
from app.jobs.dispatcher import ActionDispatcher
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall
from app.jobs.service import JobError, JobService
from app.jobs.worker import SingleWorker
from app.model_gateway.bailian import BailianGateway
from app.model_gateway.fake import FakeModelGateway
from app.model_gateway.calls import ModelCallService
from app.prompts.registry import PromptRegistry

from tests.knowledge.test_knowledge import make_knowledge

from .factories import create_record, ensure_owner
from .test_v02_external_approval import _approve, _formal_policy

PROVIDER = "bailian"
MODEL = "qwen3.8-flash"
SCHEMA = "fact-candidate-v1"


@pytest.fixture
def real_gateway_calls(monkeypatch):
    """Fail the test if any path tries the real SDK gateway."""
    calls = []

    def forbidden(self, request):
        calls.append(request)
        raise AssertionError("negative approval path must not call the real gateway")

    monkeypatch.setattr(BailianGateway, "generate", forbidden)
    return calls


class RecordingGateway(FakeModelGateway):
    provider = PROVIDER
    model = MODEL


def _preview(session, owner_id, record_ids, *, action="FACT_EXTRACT", model=MODEL, provider=PROVIDER):
    return GrantService(session).preview(
        owner_id, action, record_ids,
        provider=provider, model=model, schema_version=SCHEMA,
    )


def _approval_hash(session, approval):
    return session.scalar(
        select(ExternalSendApprovalItem.content_hash).where(
            ExternalSendApprovalItem.approval_id == approval.id
        )
    )


def _assert_preview_blocked(session, owner_id, records, code, **kwargs):
    before = session.scalar(select(func.count(ModelGrant.id))) or 0
    with pytest.raises(GrantError) as caught:
        _preview(session, owner_id, [record.id for record in records], **kwargs)
    assert caught.value.code == code
    session.rollback()
    after = session.scalar(select(func.count(ModelGrant.id))) or 0
    assert after == before
    assert session.scalar(select(func.count(AnalysisJob.id))) == 0
    assert session.scalar(select(func.count(ModelCall.id))) == 0


def _assert_confirm_blocked(session, grant, code, key):
    before_calls = session.scalar(select(func.count(ModelCall.id))) or 0
    with pytest.raises(GrantError) as caught:
        GrantService(session).confirm(
            grant.owner_id, grant.id, grant.request_fingerprint, idempotency_key=key
        )
    assert caught.value.code == code
    session.rollback()
    current = session.get(ModelGrant, grant.id)
    assert current.status == "PREVIEW"
    assert current.budget_state == "NONE"
    assert session.scalar(select(func.count(AnalysisJob.id))) == 0
    assert session.scalar(select(func.count(ModelCall.id))) == before_calls


def _confirmed_real_job(session, owner_id, record, policy, *, key):
    approval = _approve(session, owner_id, policy, [record])
    grant = _preview(session, owner_id, [record.id])
    grant = GrantService(session).confirm(
        owner_id, grant.id, grant.request_fingerprint, idempotency_key=f"confirm-{key}"
    )
    job = JobService(session).create(
        owner_id, grant.id, max_attempts=1, idempotency_key=f"job-{key}"
    )
    return approval, grant, job


def _assert_worker_blocked(
    session_factory, job_id, handler_calls, code, *, expected_reserved_calls=0,
    expected_item_codes=None,
):
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SECURITY_BLOCKED"
        assert all(item.status == "SECURITY_BLOCKED" for item in job.items)
        assert [item.error_code for item in job.items] == (
            expected_item_codes
            if expected_item_codes is not None
            else [code] + ["STOPPED_AFTER_" + code for _ in job.items[1:]]
        )
        assert all(item.attempt_count == 0 for item in job.items)
        assert session.scalar(select(func.count(ModelCall.id))) == 0
        grant = session.get(ModelGrant, job.grant_id)
        usage = session.get(BudgetUsage, grant.budget_usage_id)
        assert usage.consumed_calls == 0
        assert usage.reserved_calls == expected_reserved_calls
        assert usage.consumed_output_tokens == 0
        assert usage.reserved_output_tokens == 2000 * expected_reserved_calls
    assert handler_calls == []


def test_preview_negative_scope_and_identity_matrix_has_no_external_call(
    session_factory, owner_id, real_gateway_calls
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        approved = create_record(session, owner_id, text="approved synthetic")
        _approve(session, owner_id, policy, [approved])
        unapproved = create_record(session, owner_id, text="not approved synthetic")
        strict = create_record(session, owner_id, privacy="STRICT")
        deleted = create_record(session, owner_id, deleted=True)
        knowledge = create_record(session, owner_id, kind="KNOWLEDGE")
        ensure_owner(session, "other-owner")
        other = create_record(session, "other-owner")
        session.commit()

        _assert_preview_blocked(
            session, owner_id, [unapproved], "EXTERNAL_APPROVAL_MISMATCH"
        )
        _assert_preview_blocked(session, owner_id, [strict], "GRANT_INVALID_SELECTION")
        _assert_preview_blocked(session, owner_id, [deleted], "GRANT_INVALID_SELECTION")
        _assert_preview_blocked(session, owner_id, [knowledge], "GRANT_INVALID_SELECTION")
        _assert_preview_blocked(session, owner_id, [other], "GRANT_INVALID_SELECTION")
        _assert_preview_blocked(
            session, owner_id, [approved], "EXTERNAL_APPROVAL_REQUIRED",
            action="STYLE_REWRITE",
        )
        _assert_preview_blocked(
            session, owner_id, [approved], "EXTERNAL_APPROVAL_REQUIRED",
            model="other-model",
        )
        _assert_preview_blocked(
            session, owner_id, [approved], "BUDGET_POLICY_REQUIRED",
            provider="other-provider",
        )
    assert real_gateway_calls == []


def test_preview_edited_hash_expiry_quota_and_ambiguity_fail_closed(
    session_factory, owner_id, real_gateway_calls
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=5)
        record = create_record(session, owner_id)
        approval = _approve(session, owner_id, policy, [record])
        original_hash = record.content_hash
        original_expiry = approval.expires_at
        session.commit()

        record.content_hash = "e" * 64
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [record], "EXTERNAL_APPROVAL_MISMATCH"
        )
        record.content_hash = original_hash
        session.commit()

        approval.expires_at = utc_now() - timedelta(seconds=1)
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [record], "EXTERNAL_APPROVAL_REQUIRED"
        )
        approval.expires_at = original_expiry
        session.commit()

        second = _approve(session, owner_id, policy, [record])
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [record], "EXTERNAL_APPROVAL_AMBIGUOUS"
        )
        session.delete(second)
        session.commit()

        grant = _preview(session, owner_id, [record.id])
        GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key="c4-consume-approval",
        )
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [record], "EXTERNAL_APPROVAL_BUDGET_BLOCKED"
        )
    assert real_gateway_calls == []


def test_multiple_real_policies_block_before_confirmation(
    session_factory, owner_id, real_gateway_calls
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        _approve(session, owner_id, policy, [record])
        grant = _preview(session, owner_id, [record.id])
        session.commit()

        _formal_policy(session, owner_id)
        session.commit()
        _assert_confirm_blocked(
            session, grant, "BUDGET_POLICY_REQUIRED", "c4-multiple-policies"
        )
    assert real_gateway_calls == []


def test_mixed_normal_unapproved_record_blocks_whole_external_batch(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        # The default real policy admits one record per batch. Raise only this
        # synthetic fixture's batch width so approval exact-set matching is reached.
        policy.max_records_per_batch = 2
        approved = create_record(session, owner_id, text="only this ID may send")
        _approve(session, owner_id, policy, [approved])
        unapproved = create_record(session, owner_id, text="same owner but not approved")
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [approved, unapproved], "EXTERNAL_APPROVAL_MISMATCH"
        )


def test_mixed_excluded_records_do_not_expand_exact_approval(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        approved = create_record(session, owner_id, text="only this may send")
        _approve(session, owner_id, policy, [approved])
        strict = create_record(session, owner_id, privacy="STRICT")
        deleted = create_record(session, owner_id, deleted=True)
        knowledge = create_record(session, owner_id, kind="KNOWLEDGE")
        session.commit()

        grant = _preview(
            session, owner_id, [approved.id, strict.id, deleted.id, knowledge.id]
        )
        assert [item["record_id"] for item in grant.input_snapshot_json] == [approved.id]
        assert grant.excluded_strict_count == 1
        assert grant.external_approval_id is not None
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0


def test_confirm_rechecks_policy_binding_before_grant_is_bound(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        other_policy = _formal_policy(session, owner_id)
        other_policy.is_active = False
        record = create_record(session, owner_id)
        approval = _approve(session, owner_id, policy, [record])
        grant = _preview(session, owner_id, [record.id])
        approval.policy_id = other_policy.id
        session.commit()

        _assert_confirm_blocked(
            session, grant, "EXTERNAL_APPROVAL_MISMATCH", "c4-confirm-policy-binding"
        )


def test_confirm_blocks_second_active_duplicate_approval(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=2)
        record = create_record(session, owner_id)
        _approve(session, owner_id, policy, [record])
        grant = _preview(session, owner_id, [record.id])
        session.commit()
        _approve(session, owner_id, policy, [record])
        session.commit()

        _assert_confirm_blocked(
            session, grant, "EXTERNAL_APPROVAL_AMBIGUOUS", "c4-confirm-ambiguous"
        )


def test_confirm_second_grant_over_approval_quota_is_atomic_after_rollback(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        record = create_record(session, owner_id)
        _approve(session, owner_id, policy, [record])
        first = _preview(session, owner_id, [record.id])
        second = _preview(session, owner_id, [record.id])
        first = GrantService(session).confirm(
            owner_id, first.id, first.request_fingerprint,
            idempotency_key="c4-quota-first",
        )
        session.commit()

        _assert_confirm_blocked(
            session, second, "EXTERNAL_APPROVAL_BUDGET_BLOCKED", "c4-quota-second"
        )
        first_current = session.get(ModelGrant, first.id)
        assert first_current.status == "CONFIRMED"
        usage = session.get(BudgetUsage, first_current.budget_usage_id)
        assert usage.reserved_calls == 1
        assert usage.consumed_calls == 0


@pytest.mark.parametrize(
    "mutation,expected_code",
    [
        ("record_hash", "GRANT_SCOPE_CHANGED"),
        ("record_strict", "GRANT_SCOPE_CHANGED"),
        ("record_deleted", "GRANT_SCOPE_CHANGED"),
        ("record_kind", "GRANT_SCOPE_CHANGED"),
        ("approval_hash", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_expired", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_disabled", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_policy_mismatch", "EXTERNAL_APPROVAL_MISMATCH"),
        ("grant_policy_mismatch", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_model", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_action", "EXTERNAL_APPROVAL_MISMATCH"),
        ("approval_missing", "EXTERNAL_APPROVAL_REQUIRED"),
    ],
)
def test_worker_negative_dispatch_has_zero_handler_and_zero_model_call(
    session_factory, owner_id, real_gateway_calls, mutation, expected_code
):
    handler_calls = []

    def handler(item, attempt, sink):
        handler_calls.append((item.id, attempt))
        raise AssertionError("blocked approval must never enter the model handler")

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            return handler(item, attempt, sink)

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        approval, grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key=mutation
        )
        if mutation == "record_hash":
            record.content_hash = "f" * 64
        elif mutation == "record_strict":
            record.privacy_level = "STRICT"
        elif mutation == "record_deleted":
            record.deleted_at = utc_now()
        elif mutation == "record_kind":
            record.record_kind = "KNOWLEDGE"
            record.memory_category = None
        elif mutation == "approval_hash":
            item = session.scalar(select(ExternalSendApprovalItem).where(
                ExternalSendApprovalItem.approval_id == approval.id
            ))
            item.content_hash = "d" * 64
        elif mutation == "approval_expired":
            approval.expires_at = utc_now() - timedelta(seconds=1)
        elif mutation == "approval_disabled":
            approval.status = "REVOKED"
        elif mutation == "approval_policy_mismatch":
            other_policy = _formal_policy(session, owner_id)
            approval.policy_id = other_policy.id
        elif mutation == "grant_policy_mismatch":
            other_policy = _formal_policy(session, owner_id)
            grant.budget_policy_id = other_policy.id
        elif mutation == "approval_model":
            approval.model = "other-model"
        elif mutation == "approval_action":
            approval.action = "STYLE_REWRITE"
        elif mutation == "approval_missing":
            grant.external_approval_id = None
        else:
            raise AssertionError(mutation)
        job_id = job.id
        session.commit()

    worker = SingleWorker(session_factory, IdentityHandler(), rethrow_handler_errors=True)
    assert worker.run_once() == job_id
    _assert_worker_blocked(
        session_factory, job_id, handler_calls, expected_code,
        expected_reserved_calls=1 if mutation == "grant_policy_mismatch" else 0,
        expected_item_codes=(
            [expected_code] if mutation == "grant_policy_mismatch" else None
        ),
    )
    assert real_gateway_calls == []


@pytest.mark.parametrize(
    "mutation,expected_code",
    [
        ("job_action_style", "GRANT_SCOPE_CHANGED"),
        ("job_action_knowledge", "GRANT_SCOPE_CHANGED"),
        ("job_provider", "GRANT_MODEL_MISMATCH"),
        ("job_model", "GRANT_MODEL_MISMATCH"),
        ("job_schema", "GRANT_SCOPE_CHANGED"),
        ("job_options", "GRANT_SCOPE_CHANGED"),
        ("item_hash", "GRANT_SCOPE_CHANGED"),
        ("item_version", "GRANT_SCOPE_CHANGED"),
        ("item_position", "GRANT_SCOPE_CHANGED"),
        ("job_max_attempts", "EXTERNAL_APPROVAL_SCOPE_INVALID"),
    ],
)
def test_worker_rechecks_job_item_and_attempt_binding_before_handler(
    session_factory, owner_id, mutation, expected_code
):
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("tampered job/item binding must not dispatch")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        _approval, _grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key=mutation
        )
        item = job.items[0]
        if mutation == "job_action_style":
            job.action = "STYLE_REWRITE"
        elif mutation == "job_action_knowledge":
            job.action = "KNOWLEDGE_ORGANIZE"
        elif mutation == "job_provider":
            job.provider = "other-provider"
        elif mutation == "job_model":
            job.model = "other-model"
        elif mutation == "job_schema":
            job.schema_version = "other-schema-v1"
        elif mutation == "job_options":
            job.request_options_json = {"style": "XINI"}
        elif mutation == "item_hash":
            item.input_content_hash = "b" * 64
        elif mutation == "item_version":
            item.input_content_version = 2
        elif mutation == "item_position":
            item.position = 99
        elif mutation == "job_max_attempts":
            job.max_attempts = 2
        else:
            raise AssertionError(mutation)
        job_id = job.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == job_id
    _assert_worker_blocked(session_factory, job_id, handler_calls, expected_code)


def test_worker_cross_owner_item_substitution_has_zero_handler_and_call(
    session_factory, owner_id
):
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("cross-owner substitution must not dispatch")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="identical synthetic content")
        _approval, _grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key="cross-owner"
        )
        ensure_owner(session, "other-owner")
        other = create_record(
            session, "other-owner", text="identical synthetic content"
        )
        other_id = other.id
        job.items[0].source_record_id = other.id
        job_id = job.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == job_id
    _assert_worker_blocked(session_factory, job_id, handler_calls, "GRANT_SCOPE_CHANGED")
    with session_factory() as session:
        assert session.get(SourceRecord, other_id).owner_id == "other-owner"


def test_same_owner_identical_text_but_unapproved_item_id_never_reaches_gateway(
    session_factory, owner_id
):
    """The approval binds record ID, not only owner/hash/text."""
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id, text="identical synthetic content")
        _approval, _grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key="same-owner-unapproved"
        )
        other = create_record(session, owner_id, text="identical synthetic content")
        assert other.content_hash == record.content_hash
        job.items[0].source_record_id = other.id
        job_id = job.id
        session.commit()

    gateway = RecordingGateway()
    dispatcher = ActionDispatcher(session_factory, gateway=gateway)
    assert SingleWorker(
        session_factory, dispatcher, rethrow_handler_errors=True
    ).run_once() == job_id
    assert gateway.requests == []
    _assert_worker_blocked(session_factory, job_id, [], "GRANT_SCOPE_CHANGED")


def test_worker_blocks_second_active_duplicate_approval(
    session_factory, owner_id
):
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("ambiguous approval must not dispatch")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=2)
        record = create_record(session, owner_id)
        _approval, _grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key="worker-ambiguous"
        )
        _approve(session, owner_id, policy, [record])
        job_id = job.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == job_id
    _assert_worker_blocked(
        session_factory, job_id, handler_calls, "EXTERNAL_APPROVAL_AMBIGUOUS"
    )


def test_worker_approval_quota_counts_current_grant(
    session_factory, owner_id
):
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("exhausted approval must not dispatch")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        record = create_record(session, owner_id)
        approval = _approve(session, owner_id, policy, [record])
        first = _preview(session, owner_id, [record.id])
        first = GrantService(session).confirm(
            owner_id, first.id, first.request_fingerprint,
            idempotency_key="confirm-quota-current-first",
        )
        # Temporarily allow the second confirmation, then tighten the synthetic
        # approval before Worker dispatch to isolate current-grant accounting.
        approval.max_calls = 2
        session.flush()
        second = _preview(session, owner_id, [record.id])
        second = GrantService(session).confirm(
            owner_id, second.id, second.request_fingerprint,
            idempotency_key="confirm-quota-current-second",
        )
        second_job = JobService(session).create(
            owner_id, second.id, max_attempts=1, idempotency_key="job-quota-current-second"
        )
        approval.max_calls = 1
        second_job_id = second_job.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == second_job_id
    _assert_worker_blocked(
        session_factory, second_job_id, handler_calls,
        "EXTERNAL_APPROVAL_BUDGET_BLOCKED", expected_reserved_calls=1,
    )


def test_style_workflow_rejects_changed_hash_before_gateway(
    session_factory, owner_id
):
    from tests.grants.factories import create_test_policy

    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = GrantService(session).preview(
            owner_id, "STYLE_REWRITE", [record.id],
            schema_version="style-candidate-v1",
            options={"style": "BAIMIAO", "source_type": "ORIGINAL"},
        )
        grant = GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key="c4-direct-style-confirm",
        )
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1,
            idempotency_key="c4-direct-style-job",
        )
        item = job.items[0]
        item.input_content_hash = "f" * 64
        session.flush()
        gateway = RecordingGateway()
        from app.styles.workflow import StyleRewriteWorkflow

        workflow = StyleRewriteWorkflow(
            session, PromptRegistry(), ModelCallService(gateway=gateway),
            style="BAIMIAO", source_type="ORIGINAL",
        )
        result = workflow.run(item, 1, None)
        assert result.status == "SECURITY_BLOCKED"
        assert result.not_sent is True
        assert gateway.requests == []


def test_preview_requires_enough_approval_calls_for_entire_batch(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        policy.max_records_per_batch = 2
        first = create_record(session, owner_id, text="first approved")
        second = create_record(session, owner_id, text="second approved")
        _approve(session, owner_id, policy, [first, second])
        approval_item = session.scalar(select(ExternalSendApprovalItem).limit(1))
        approval_row = session.get(ExternalSendApproval, approval_item.approval_id)
        approval_row.max_calls = 1
        session.commit()
        _assert_preview_blocked(
            session, owner_id, [first, second],
            "EXTERNAL_APPROVAL_BUDGET_BLOCKED",
        )


def test_preview_checks_output_tokens_before_creating_grant(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        policy.max_total_output_tokens = 2000
        first = create_record(session, owner_id, text="reserved first synthetic")
        second = create_record(session, owner_id, text="unreserved second synthetic")
        _approve(session, owner_id, policy, [first])
        _approve(session, owner_id, policy, [second])
        first_grant = _preview(session, owner_id, [first.id])
        GrantService(session).confirm(
            owner_id, first_grant.id, first_grant.request_fingerprint,
            idempotency_key="i4-output-reserve-first",
        )
        session.commit()
        usage_id = policy.usage.id
        before = (
            policy.usage.consumed_calls, policy.usage.reserved_calls,
            policy.usage.consumed_output_tokens,
            policy.usage.reserved_output_tokens,
        )
        grants_before = session.scalar(select(func.count(ModelGrant.id)))
        with pytest.raises(GrantError) as caught:
            _preview(session, owner_id, [second.id])
        assert caught.value.code == "BUDGET_BLOCKED"
        session.rollback()
        assert session.scalar(select(func.count(ModelGrant.id))) == grants_before
        usage = session.get(BudgetUsage, usage_id)
        after = (
            usage.consumed_calls, usage.reserved_calls,
            usage.consumed_output_tokens, usage.reserved_output_tokens,
        )
        assert after == before == (0, 1, 0, 2000)
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0


def test_preview_output_token_boundary_includes_entire_batch(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        policy.max_total_output_tokens = 4000
        first = create_record(session, owner_id, text="reserved boundary first")
        second = create_record(session, owner_id, text="boundary second")
        _approve(session, owner_id, policy, [first])
        _approve(session, owner_id, policy, [second])
        first_grant = _preview(session, owner_id, [first.id])
        GrantService(session).confirm(
            owner_id, first_grant.id, first_grant.request_fingerprint,
            idempotency_key="i4-boundary-first",
        )
        session.commit()
        # 2000 reserved + one estimated 2000-token call = exactly 4000: allowed.
        second_grant = _preview(session, owner_id, [second.id])
        assert second_grant.status == "PREVIEW"

        # One token less total output makes the same preview fail before insert.
        policy.max_total_output_tokens = 3999
        session.commit()
        with pytest.raises(GrantError) as caught:
            _preview(session, owner_id, [second.id])
        assert caught.value.code == "BUDGET_BLOCKED"
        session.rollback()
        usage = session.get(BudgetUsage, policy.usage.id)
        assert usage.reserved_output_tokens == 2000
        assert usage.reserved_calls == 1
        assert session.scalar(select(func.count(ModelCall.id))) == 0


@pytest.mark.parametrize(
    "budget_state",
    [
        ("PREVIEW", "NONE"),
        ("CANCELLED", "RELEASED"),
        ("REVOKED", "RELEASED"),
        ("EXPIRED", "NONE"),
        ("CONFIRMED", "NONE"),
        ("CONSUMED", "RESERVED"),
    ],
)
def test_worker_rejects_invalid_grant_lifecycle_before_handler(
    session_factory, owner_id, budget_state
):
    status, budget = budget_state
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("invalid grant lifecycle must not dispatch")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        _approval, grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key=f"lifecycle-{status}-{budget}"
        )
        grant.status = status
        grant.budget_state = budget
        job_id = job.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == job_id
    _assert_worker_blocked(
        session_factory, job_id, handler_calls, "GRANT_STATE_INVALID",
        expected_reserved_calls=0,
    )


def test_corrupt_budget_usage_pointer_does_not_release_another_policy(
    session_factory, owner_id, caplog
):
    handler_calls = []

    class IdentityHandler:
        gateway_identity = (PROVIDER, MODEL)

        def __call__(self, item, attempt, sink):
            handler_calls.append(item.id)
            raise AssertionError("approval mutation must stop before handler")

    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        approval, grant, job = _confirmed_real_job(
            session, owner_id, record, policy, key="bad-usage-pointer"
        )
        # A second policy would block preview/job creation, so introduce the
        # corrupt alternate pointer only after the valid job exists.
        other_policy = _formal_policy(session, owner_id)
        grant.budget_usage_id = other_policy.usage.id
        approval.status = "REVOKED"
        job_id = job.id
        other_usage_id = other_policy.usage.id
        session.commit()

    assert SingleWorker(
        session_factory, IdentityHandler(), rethrow_handler_errors=True
    ).run_once() == job_id
    assert handler_calls == []
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "SECURITY_BLOCKED"
        assert job.items[0].error_code == "EXTERNAL_APPROVAL_MISMATCH"
        assert job.error_code == "SCOPE_OR_SECURITY_BLOCKED"
        assert job.initial_released_calls == 0
        assert job.finished_at is not None
        assert job.worker_id is None
        current_grant = session.get(ModelGrant, job.grant_id)
        actual_usage = session.get(BudgetUsage, current_grant.budget_usage_id)
        # Re-read the real grant-owned usage by policy to avoid following the
        # deliberately corrupted pointer in assertions.
        real_usage = session.scalar(select(BudgetUsage).where(
            BudgetUsage.policy_id == approval.policy_id
        ))
        other_usage = session.get(BudgetUsage, other_usage_id)
        assert real_usage.reserved_calls == 1
        assert other_usage.reserved_calls == 0
        assert job.initial_reserved_calls == 1
        assert actual_usage.id == other_usage.id
        assert session.scalar(select(func.count(ModelCall.id))) == 0
    assert "initial reservation release deferred" in caplog.text
    assert "JOB_BUDGET_NOT_FOUND" in caplog.text


@pytest.mark.parametrize(
    "mutation,expected_code",
    [
        ("record_hash", "GRANT_SCOPE_CHANGED"),
        ("record_deleted", "GRANT_SCOPE_CHANGED"),
        ("record_strict", "GRANT_SCOPE_CHANGED"),
        ("record_kind", "GRANT_SCOPE_CHANGED"),
        ("approval_hash", "JOB_GRANT_NOT_READY"),
        ("approval_expired", "JOB_GRANT_NOT_READY"),
        ("approval_revoked", "JOB_GRANT_NOT_READY"),
        ("approval_policy", "JOB_GRANT_NOT_READY"),
        ("approval_model", "JOB_GRANT_NOT_READY"),
        ("approval_action", "JOB_GRANT_NOT_READY"),
        ("approval_missing", "JOB_GRANT_NOT_READY"),
        ("second_approval", "JOB_GRANT_NOT_READY"),
        ("approval_quota", "JOB_GRANT_NOT_READY"),
        ("policy_expired", "JOB_GRANT_NOT_READY"),
        ("policy_disabled", "JOB_GRANT_NOT_READY"),
    ],
)
def test_create_job_negative_matrix_inserts_no_job_or_model_call(
    session_factory, owner_id, mutation, expected_code
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id, calls=3)
        record = create_record(session, owner_id)
        approval = _approve(session, owner_id, policy, [record])
        grant = _preview(session, owner_id, [record.id])
        grant = GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key=f"create-matrix-confirm-{mutation}",
        )
        if mutation == "record_hash":
            assert record.content_hash == "a" * 64
            record.content_hash = "f" * 64
        elif mutation == "record_deleted":
            record.deleted_at = utc_now()
        elif mutation == "record_strict":
            record.privacy_level = "STRICT"
        elif mutation == "record_kind":
            record.record_kind = "KNOWLEDGE"
            record.memory_category = None
        elif mutation == "approval_hash":
            item = session.scalar(select(ExternalSendApprovalItem).where(
                ExternalSendApprovalItem.approval_id == approval.id
            ))
            item.content_hash = "d" * 64
        elif mutation == "approval_expired":
            approval.expires_at = utc_now() - timedelta(seconds=1)
        elif mutation == "approval_revoked":
            approval.status = "REVOKED"
        elif mutation == "approval_policy":
            other = _formal_policy(session, owner_id)
            approval.policy_id = other.id
        elif mutation == "approval_model":
            approval.model = "other-model"
        elif mutation == "approval_action":
            approval.action = "STYLE_REWRITE"
        elif mutation == "approval_missing":
            grant.external_approval_id = None
        elif mutation == "second_approval":
            _approve(session, owner_id, policy, [record])
        elif mutation == "approval_quota":
            # A different confirmed grant consumes the only remaining call.
            approval.max_calls = 2
            session.flush()
            other_grant = _preview(session, owner_id, [record.id])
            other_grant = GrantService(session).confirm(
                owner_id, other_grant.id, other_grant.request_fingerprint,
                idempotency_key=f"create-matrix-quota-other-{mutation}",
            )
            assert other_grant.status == "CONFIRMED"
            approval.max_calls = 1
        elif mutation == "policy_expired":
            policy.expires_at = utc_now() - timedelta(seconds=1)
        elif mutation == "policy_disabled":
            policy.is_active = False
        else:
            raise AssertionError(mutation)
        grant_id = grant.id
        session.commit()

        with pytest.raises(JobError) as caught:
            JobService(session).create(
                owner_id, grant_id, max_attempts=1,
                idempotency_key=f"create-matrix-job-{mutation}",
            )
        assert caught.value.code == expected_code
        session.rollback()
        current_grant = session.get(ModelGrant, grant_id)
        assert current_grant.status == "CONFIRMED"
        assert current_grant.budget_state == "RESERVED"
        # The other quota grant is also CONFIRMED; neither may produce a job.
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0
        assert session.scalar(select(func.count(AnalysisItem.id))) == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0


def test_create_job_rechecks_changed_scope_and_approval_before_inserting_job(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        approval, grant, _job = _confirmed_real_job(
            session, owner_id, record, policy, key="unexpected-existing-job"
        )
        # Use a fresh confirmed grant because one grant permits only one job.
        grant_id = grant.id

        # The existing job is removed only from this synthetic setup so the same
        # confirmed grant reaches JobService.create; this is not a product path.
        for item in list(_job.items):
            session.delete(item)
        session.delete(_job)
        session.flush()
        grant.status = "CONFIRMED"
        grant.budget_state = "RESERVED"
        grant.consumed_at = None
        session.commit()

        approval.expires_at = utc_now() - timedelta(seconds=1)
        session.commit()
        with pytest.raises(JobError) as caught:
            JobService(session).create(
                owner_id, grant_id, max_attempts=1, idempotency_key="c4-create-expired"
            )
        assert caught.value.code == "JOB_GRANT_NOT_READY"
        session.rollback()
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0
        assert session.scalar(select(func.count(AnalysisItem.id))) == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0


def test_create_job_rejects_attempts_above_external_approval(
    session_factory, owner_id
):
    with session_factory() as session:
        policy = _formal_policy(session, owner_id)
        record = create_record(session, owner_id)
        approval = _approve(session, owner_id, policy, [record])
        grant = _preview(session, owner_id, [record.id])
        grant = GrantService(session).confirm(
            owner_id, grant.id, grant.request_fingerprint,
            idempotency_key="c4-create-attempt-confirm",
        )
        with pytest.raises(JobError) as caught:
            JobService(session).create(
                owner_id, grant.id, max_attempts=2,
                idempotency_key="c4-create-too-many-attempts",
            )
        assert caught.value.code == "JOB_INVALID_ATTEMPTS"
        assert approval.max_attempts == 1
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0
        assert session.scalar(select(func.count(ModelCall.id))) == 0
