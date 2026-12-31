from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.grants.models import ExternalSendApproval, ExternalSendApprovalItem

from .factories import create_record


@pytest.fixture
def session(session_factory):
    with session_factory() as value:
        yield value


def _approve(session, *, path="data/demo/v02-smoke-demo.sqlite3", **overrides):
    from app.grants.smoke import WEB_SMOKE_APPROVAL_PHRASE, approve_synthetic_smoke

    arguments = {
        "owner_id": "owner-1",
        "database_path": Path(path),
        "phrase": WEB_SMOKE_APPROVAL_PHRASE,
        "provider": "bailian",
        "model": "qwen3.8-flash",
        "max_calls": 1,
        "max_output_tokens": 2000,
    }
    arguments.update(overrides)
    return approve_synthetic_smoke(session, **arguments)


def test_smoke_approval_rejects_unsafe_inputs_before_writing(session) -> None:
    from app.grants.smoke import SmokeCommandError

    record = create_record(
        session,
        "owner-1",
        text="演示记录（非真实个人数据）：2026年12月14日，小林在合成城市整理了一本关于记忆的书。",
    )
    for kwargs, code in [
        ({"database_path": Path("data/memory-agent.sqlite3")}, "DEMO_DB_REQUIRED"),
        ({"phrase": "approve"}, "APPROVAL_PHRASE_MISMATCH"),
        ({"max_calls": 2}, "APPROVAL_LIMIT_INVALID"),
        ({"max_output_tokens": 4000}, "APPROVAL_LIMIT_INVALID"),
        ({"model": "other-model"}, "MODEL_MISMATCH"),
    ]:
        with pytest.raises(SmokeCommandError) as caught:
            _approve(session, **kwargs)
        assert caught.value.code == code
        assert session.scalar(select(func.count()).select_from(ExternalSendApproval)) == 0

    record.content_hash = "f" * 64
    session.flush()
    with pytest.raises(SmokeCommandError) as caught:
        _approve(session)
    assert caught.value.code == "SMOKE_RECORD_REQUIRED"
    assert session.scalar(select(func.count()).select_from(ExternalSendApproval)) == 0


def test_smoke_approval_is_exact_single_use_and_idempotent(session) -> None:
    from app.grants.smoke import create_smoke_demo_record

    from .factories import ensure_owner

    ensure_owner(session, "owner-1")
    record = create_smoke_demo_record(session, owner_id="owner-1")
    approval = _approve(session)
    repeated = _approve(session)

    assert repeated.id == approval.id
    assert approval.max_calls == 1
    assert approval.max_attempts == 1
    assert approval.approved_via == "OWNER_CLI"
    from app.budget.models import BudgetPolicy

    policy = session.get(BudgetPolicy, approval.policy_id)
    assert policy.max_total_calls == 1
    assert policy.max_total_output_tokens == 2000
    items = session.scalars(select(ExternalSendApprovalItem)).all()
    assert len(items) == 1
    assert items[0].source_record_id == record.id
    assert items[0].content_hash == record.content_hash
    assert session.scalar(select(func.count()).select_from(ExternalSendApproval)) == 1


def test_smoke_demo_rejects_mixing_with_other_records(session) -> None:
    from app.grants.smoke import SmokeCommandError, create_smoke_demo_record

    create_record(session, "owner-1", text="unrelated existing record")
    with pytest.raises(SmokeCommandError) as caught:
        create_smoke_demo_record(session, owner_id="owner-1")
    assert caught.value.code == "SMOKE_DB_NOT_ISOLATED"
