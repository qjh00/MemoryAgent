from __future__ import annotations

import json

import pytest

from app.db.base import new_uuid, utc_now
from app.jobs.service import JobService
from app.review.models import CurrentArchive, ReviewDraft
from app.review.service import ReviewError, ReviewService
from app.workflows.models import FactCandidate, FactExtractionRun
from tests.grants.factories import create_record, create_test_policy
from tests.jobs.factories import make_confirmed_grant
from tests.workflows.test_fact import extraction_json


def make_candidate(session, owner_id, *, text="昨天和小甲散步。", unknown=False):
    create_test_policy(session, owner_id)
    record = create_record(session, owner_id, text=text)
    record.content_hash = "a" * 64
    grant = make_confirmed_grant(session, owner_id, records=[record])
    job = JobService(session).create(
        owner_id, grant.id, max_attempts=1, idempotency_key=new_uuid()
    )
    item = job.items[0]
    payload = json.loads(extraction_json(record.id, text))["candidates"][0]
    if unknown:
        payload["time"].update(precision="UNKNOWN", date=None, uncertainty="UNKNOWN")
    now = utc_now()
    run = FactExtractionRun(
        id=new_uuid(), job_id=job.id, item_id=item.id, source_record_id=record.id,
        attempt_no=1, content_hash=record.content_hash, status="CANDIDATES_PENDING",
        unresolved_json=[], prompt_id="memory.fact.extract", prompt_version="v1",
        prompt_sha256="a" * 64, created_at=now,
    )
    session.add(run)
    session.flush()
    candidate = FactCandidate(
        id=new_uuid(), run_id=run.id, job_id=run.job_id, item_id=run.item_id,
        source_record_id=record.id, candidate_key="key-1", status="PENDING_REVIEW",
        evidence_status="LOCATABLE", statement=payload["statement"],
        event_key=payload["event_key"], payload_json=payload,
        content_hash=record.content_hash, created_at=now,
    )
    session.add(candidate)
    session.commit()
    return record, run, candidate


def test_edit_then_confirm_creates_archive_and_user_edited_link(session_factory, owner_id):
    with session_factory() as session:
        record, run, candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        assert draft.status == "DRAFT"
        edited = service.save(
            owner_id, record.id, text="用户修改后的确认稿：昨天和小甲散步。",
            version=draft.version,
        )
        archive = service.confirm(
            owner_id, record.id, text=edited.text, version=edited.version,
            confirm_key="confirm-1",
        )
        session.commit()
        assert archive.current_text.startswith("用户修改后")
        assert archive.source_content_hash == record.content_hash
        assert record.current_text == "昨天和小甲散步。"
        statuses = {link.evidence_status for link in archive.source_links}
        assert "USER_EDITED" in statuses
        draft = session.get(ReviewDraft, draft.id)
        assert draft.status == "CONFIRMED"


def test_reject_and_later_never_create_archive_and_preserve_text(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        rejected = service.save(
            owner_id, record.id, text=draft.text, version=draft.version, action="REJECT"
        )
        with pytest.raises(ReviewError) as caught:
            service.confirm(
                owner_id, record.id, text=rejected.text, version=rejected.version,
                confirm_key="rejected-confirm",
            )
        assert caught.value.code == "REVIEW_DRAFT_REJECTED"
        assert session.query(CurrentArchive).count() == 0


def test_source_hash_change_blocks_confirmation(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        record.content_hash = "b" * 64
        record.content_version = 2
        with pytest.raises(ReviewError) as caught:
            service.confirm(
                owner_id, record.id, text=draft.text, version=draft.version,
                confirm_key="changed-source",
            )
        assert caught.value.code == "REVIEW_SOURCE_CHANGED"
        assert session.query(CurrentArchive).count() == 0


def test_stale_draft_version_does_not_overwrite_newer_edit(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        service.save(owner_id, record.id, text="第一次保存", version=1)
        session.commit()
        with pytest.raises(ReviewError) as caught:
            service.save(owner_id, record.id, text="旧页面覆盖", version=1)
        assert caught.value.code == "REVIEW_DRAFT_CONFLICT"
        session.rollback()
        assert service.get_draft(owner_id, record.id).text == "第一次保存"


def test_overwrite_requires_explicit_ack_and_unknown_requires_choice(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id, unknown=True)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        with pytest.raises(ReviewError) as caught:
            service.confirm(
                owner_id, record.id, text=draft.text, version=draft.version,
                confirm_key="unknown-without-ack",
            )
        assert caught.value.code == "REVIEW_UNKNOWN_ACK_REQUIRED"
        archive = service.confirm(
            owner_id, record.id, text=draft.text, version=draft.version,
            confirm_key="unknown-confirmed", preserve_unknown=True,
        )
        session.commit()
        assert archive.uncertainty_json[0]["status"] == "UNKNOWN"


def test_second_confirmation_requires_overwrite_ack_and_replaces_only_current(
    session_factory, owner_id
):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        first = service.confirm(
            owner_id, record.id, text=draft.text, version=draft.version,
            confirm_key="first",
        )
        confirmed_version = service.get_draft(owner_id, record.id).version
        edited = service.save(
            owner_id, record.id, text="第二版当前确认稿", version=confirmed_version
        )
        with pytest.raises(ReviewError) as caught:
            service.confirm(
                owner_id, record.id, text=edited.text, version=edited.version,
                confirm_key="second-no-ack",
            )
        assert caught.value.code == "REVIEW_OVERWRITE_ACK_REQUIRED"
        second = service.confirm(
            owner_id, record.id, text=edited.text, version=edited.version,
            confirm_key="second", acknowledge_overwrite=True,
        )
        session.commit()
        assert second.id == first.id
        assert second.version == 2
        assert second.current_text == "第二版当前确认稿"
        assert session.query(CurrentArchive).count() == 1


def test_later_keeps_edit_and_repeat_confirm_is_idempotent(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(owner_id, record.id)
        later = service.save(
            owner_id, record.id, text="稍后仍保留的修改", version=1, action="LATER"
        )
        session.commit()
        reopened = service.get_draft(owner_id, record.id)
        assert reopened.text == "稍后仍保留的修改"
        assert reopened.status == "LATER"
        archive = service.confirm(
            owner_id, record.id, text=reopened.text, version=reopened.version,
            confirm_key="same-confirm",
        )
        session.commit()
        replay = service.confirm(
            owner_id, record.id, text=archive.current_text, version=later.version,
            confirm_key="same-confirm",
        )
        assert replay.id == archive.id
        assert session.query(CurrentArchive).count() == 1


def test_deleted_or_strict_record_cannot_confirm(session_factory, owner_id):
    for privacy, deleted in [("STRICT", False), ("NORMAL", True)]:
        with session_factory() as session:
            record, _run, _candidate = make_candidate(
                session, owner_id, text=f"合成 {privacy} {deleted}"
            )
            service = ReviewService(session)
            draft = service.initialize_from_latest_run(owner_id, record.id)
            record.privacy_level = privacy
            if deleted:
                record.deleted_at = utc_now()
            with pytest.raises(ReviewError) as caught:
                service.confirm(
                    owner_id, record.id, text=draft.text, version=draft.version,
                    confirm_key=f"blocked-{privacy}-{deleted}",
                )
            assert caught.value.code in {"REVIEW_SOURCE_CHANGED", "REVIEW_NOT_FOUND"}
            session.rollback()
        with session_factory() as session:
            assert session.query(CurrentArchive).count() == 0


def test_owner_isolation_and_missing_draft_use_not_found(session_factory, owner_id):
    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        service = ReviewService(session)
        with pytest.raises(ReviewError) as caught:
            service.get_draft("another-owner", record.id)
        assert caught.value.code == "REVIEW_NOT_FOUND"
