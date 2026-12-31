from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.budget.models import BudgetPolicy
from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.base import new_uuid
from app.grants.external_policy import ExternalApprovalError, ExternalApprovalService
from app.grants.local_dev import (
    LOCAL_APPROVAL_VIA,
    LOCAL_POLICY_TOTAL_CALLS,
    LocalDevApprovalError,
    LocalDevExternalApprovalService,
)
from app.grants.models import ExternalSendApproval
from app.grants.service import GrantService
from tests.identity.conftest import TEST_OWNER_ID

DEV_REAL_SETTINGS = SimpleNamespace(
    app_env="dev", model_runtime_mode="real", model_calls_enabled=True,
)
PROVIDER = "bailian"
MODEL = "qwen3.8-flash"


def _record(session, *, kind: str = "MEMORY", category: str | None = "DAILY_NOTE",
            privacy: str = "NORMAL"):
    return CaptureService(session).create_text_record(
        owner_id=TEST_OWNER_ID, text="本地真实模型测试正文",
        form_key="local-" + new_uuid(),
        record_kind=kind, memory_category=category, privacy_level=privacy,
    )


def test_local_dev_approval_is_created_reused_and_rotated_after_confirm(
    identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        record = _record(session)
        service = LocalDevExternalApprovalService(session)
        approval = service.ensure_for_inline_preview(
            TEST_OWNER_ID, record=record, action="FACT_EXTRACT",
            provider=PROVIDER, model=MODEL, settings=DEV_REAL_SETTINGS,
        )
        session.commit()
        assert approval.approved_via == LOCAL_APPROVAL_VIA
        assert approval.max_calls == 1 and approval.max_attempts == 1
        policy = session.get(BudgetPolicy, approval.policy_id)
        assert policy.is_test_only is False
        assert policy.max_total_calls == LOCAL_POLICY_TOTAL_CALLS
        assert policy.name == "V02_APPROVED_SYNTHETIC_EXTERNAL"

        grants = GrantService(session)
        grant = grants.preview(
            TEST_OWNER_ID, "FACT_EXTRACT", [record.id],
            provider=PROVIDER, model=MODEL, schema_version="fact-candidate-v1",
        )
        session.commit()
        assert grant.external_approval_id == approval.id
        grants.confirm(
            TEST_OWNER_ID, grant.id, grant.request_fingerprint,
            idempotency_key="local-confirm-1",
        )
        session.commit()

        rotated = service.ensure_for_inline_preview(
            TEST_OWNER_ID, record=record, action="FACT_EXTRACT",
            provider=PROVIDER, model=MODEL, settings=DEV_REAL_SETTINGS,
        )
        session.commit()
        assert rotated.id != approval.id
        assert rotated.approved_via == LOCAL_APPROVAL_VIA
        old = session.get(ExternalSendApproval, approval.id)
        assert old.expires_at is not None
        second = grants.preview(
            TEST_OWNER_ID, "FACT_EXTRACT", [record.id],
            provider=PROVIDER, model=MODEL, schema_version="fact-candidate-v1",
        )
        session.commit()
        assert second.external_approval_id == rotated.id


def test_local_dev_approval_allows_style_rewrite_but_keeps_cli_scope_restricted(
    identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        record = _record(session)
        approval = LocalDevExternalApprovalService(session).ensure_for_inline_preview(
            TEST_OWNER_ID, record=record, action="STYLE_REWRITE",
            provider=PROVIDER, model=MODEL, settings=DEV_REAL_SETTINGS,
        )
        session.commit()
        assert approval.action == "STYLE_REWRITE"
        grant = GrantService(session).preview(
            TEST_OWNER_ID, "STYLE_REWRITE", [record.id],
            provider=PROVIDER, model=MODEL, schema_version="style-candidate-v1",
            options={"style": "YOUMO", "source_type": "ORIGINAL"},
        )
        session.commit()
        assert grant.external_approval_id == approval.id

        policy = session.get(BudgetPolicy, approval.policy_id)
        with pytest.raises(ExternalApprovalError) as exc:
            ExternalApprovalService(session).create(
                TEST_OWNER_ID, policy=policy, provider=PROVIDER, model=MODEL,
                action="STYLE_REWRITE", records=[record], max_calls=1,
                max_attempts=1, expires_at=approval.expires_at,
            )
        assert exc.value.code == "EXTERNAL_APPROVAL_SCOPE_INVALID"


def test_local_dev_approval_gate_rejects_non_dev_or_unsafe_records(
    identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        normal = _record(session)
        strict = _record(session, privacy="STRICT")
        knowledge = _record(session, kind="KNOWLEDGE", category=None)
        service = LocalDevExternalApprovalService(session)
        bad_settings = SimpleNamespace(
            app_env="prod", model_runtime_mode="real", model_calls_enabled=True,
        )
        with pytest.raises(LocalDevApprovalError) as exc:
            service.ensure_for_inline_preview(
                TEST_OWNER_ID, record=normal, action="FACT_EXTRACT",
                provider=PROVIDER, model=MODEL, settings=bad_settings,
            )
        assert exc.value.code == "LOCAL_REAL_CALLS_DISABLED"
        for record in (strict, knowledge):
            with pytest.raises(LocalDevApprovalError) as exc:
                service.ensure_for_inline_preview(
                    TEST_OWNER_ID, record=record, action="FACT_EXTRACT",
                    provider=PROVIDER, model=MODEL, settings=DEV_REAL_SETTINGS,
                )
            assert exc.value.code == "EXTERNAL_APPROVAL_SCOPE_INVALID"
        assert session.get(SourceRecord, normal.id) is not None
