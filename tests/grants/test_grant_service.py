from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from app.grants.service import GrantError, GrantService
from app.db.base import utc_now

from .factories import create_record, create_test_policy


def _preview(session, owner_id: str, record_ids: list[str], action: str = "FACT_EXTRACT"):
    return GrantService(session).preview(owner_id, action, record_ids)


def _confirm(session, owner_id: str, grant, key: str = "form-key-1"):
    return GrantService(session).confirm(
        owner_id,
        grant.id,
        grant.request_fingerprint,
        idempotency_key=key,
    )


def test_preview_filters_strict_wrong_kind_deleted_and_other_owner(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        create_test_policy(session, owner_id)
        allowed = create_record(session, owner_id, kind="UNCLASSIFIED")
        strict = create_record(session, owner_id, privacy="STRICT")
        wrong_kind = create_record(session, owner_id, kind="KNOWLEDGE")
        deleted = create_record(session, owner_id, deleted=True)
        other = create_record(session, "b" * 36)
        session.commit()
        grant = _preview(
            session,
            owner_id,
            [allowed.id, strict.id, wrong_kind.id, deleted.id, other.id],
        )
        assert grant.record_count == 1
        assert grant.input_snapshot_json[0]["record_id"] == allowed.id
        assert grant.excluded_strict_count == 1
        assert len(grant.scope_snapshot_json) == 5
        assert all("current_text" not in item for item in grant.scope_snapshot_json)
        assert "current_text" not in str(grant.input_snapshot_json)
        assert "合成记忆原文" not in repr(grant.input_snapshot_json)
        session.rollback()


def test_preview_requires_nonempty_unique_existing_selection(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        with pytest.raises(GrantError) as caught:
            _preview(session, owner_id, [])
        assert caught.value.code == "GRANT_INVALID_SELECTION"
        with pytest.raises(GrantError):
            _preview(session, owner_id, ["not-a-uuid"])
        with pytest.raises(GrantError):
            _preview(session, owner_id, ["a" * 36], action="UNKNOWN")


def test_confirm_success_is_atomic_and_replay_returns_same_grant(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        policy = create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = _preview(session, owner_id, [record.id])
        confirmed = _confirm(session, owner_id, grant)
        assert confirmed.status == "CONFIRMED"
        assert confirmed.confirmed_at is not None
        assert confirmed.budget_state == "RESERVED"
        usage = policy.usage
        assert usage.reserved_calls == 1
        assert usage.reserved_output_tokens == 10
        replay = _confirm(session, owner_id, grant)
        assert replay.id == grant.id
        assert session.query(type(confirmed)).count() == 1
        assert usage.reserved_calls == 1
        session.rollback()


@pytest.mark.parametrize(
    "change",
    ["text", "kind", "privacy", "delete", "version"],
)
def test_confirm_rejects_any_scope_change_without_reservation(
    session_factory: sessionmaker, owner_id: str, change: str
) -> None:
    with session_factory() as session:
        policy = create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = _preview(session, owner_id, [record.id])
        if change == "text":
            record.current_text = "改过的原文"
            record.content_version += 1
            record.content_hash = "b" * 64
        elif change == "kind":
            record.record_kind = "KNOWLEDGE"
            record.memory_category = None
        elif change == "privacy":
            record.privacy_level = "STRICT"
        elif change == "delete":
            record.deleted_at = utc_now()
        else:
            record.version += 1
        session.flush()
        with pytest.raises(GrantError) as caught:
            _confirm(session, owner_id, grant)
        assert caught.value.code == "GRANT_SCOPE_CHANGED"
        assert policy.usage.reserved_calls == 0
        assert grant.status == "PREVIEW"
        session.rollback()


def test_fingerprint_owner_expiry_and_state_are_enforced(
    session_factory: sessionmaker, owner_id: str
) -> None:
    other_owner = "c" * 36
    with session_factory() as session:
        create_test_policy(session, owner_id)
        create_test_policy(session, other_owner)
        record = create_record(session, owner_id)
        grant = _preview(session, owner_id, [record.id])
        service = GrantService(session)
        with pytest.raises(GrantError) as caught:
            service.confirm(
                other_owner,
                grant.id,
                grant.request_fingerprint,
                idempotency_key="other-key",
            )
        assert caught.value.code == "GRANT_NOT_FOUND"
        with pytest.raises(GrantError) as caught:
            service.confirm(
                owner_id,
                grant.id,
                "0" * 64,
                idempotency_key="wrong-fingerprint",
            )
        assert caught.value.code == "GRANT_FINGERPRINT_MISMATCH"
        grant.expires_at = utc_now() - timedelta(seconds=1)
        with pytest.raises(GrantError) as caught:
            service.confirm(
                owner_id,
                grant.id,
                grant.request_fingerprint,
                idempotency_key="expired-key",
            )
        assert caught.value.code == "GRANT_EXPIRED"
        session.rollback()


def test_dispatch_rechecks_scope_and_consume_is_single_use(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        grant = _preview(session, owner_id, [record.id])
        _confirm(session, owner_id, grant)
        service = GrantService(session)
        assert service.assert_dispatch_allowed(owner_id, grant.id).id == grant.id
        service.consume(owner_id, grant.id)
        assert grant.status == "CONSUMED"
        with pytest.raises(GrantError) as caught:
            service.consume(owner_id, grant.id)
        assert caught.value.code == "GRANT_STATE_INVALID"
        session.rollback()


def test_reused_idempotency_key_cannot_confirm_another_grant(
    session_factory: sessionmaker, owner_id: str
) -> None:
    with session_factory() as session:
        create_test_policy(session, owner_id, max_total_calls=10)
        first = create_record(session, owner_id)
        second = create_record(session, owner_id)
        grant1 = _preview(session, owner_id, [first.id])
        grant2 = _preview(session, owner_id, [second.id])
        _confirm(session, owner_id, grant1, "same-form-key")
        with pytest.raises(GrantError) as caught:
            _confirm(session, owner_id, grant2, "same-form-key")
        assert caught.value.code == "GRANT_IDEMPOTENCY_REUSED"
        assert grant2.status == "PREVIEW"
        session.rollback()
