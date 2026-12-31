from __future__ import annotations

from app.db.base import new_uuid, utc_now
from tests.identity.conftest import login_authenticated
from tests.review.test_archive_service import make_candidate


def make_unresolved_only_run(session, owner_id, *, text="一条无法确定细节的合成记录。"):
    from app.jobs.service import JobService
    from app.workflows.models import FactExtractionRun
    from tests.grants.factories import create_record, create_test_policy
    from tests.jobs.factories import make_confirmed_grant

    create_test_policy(session, owner_id)
    record = create_record(session, owner_id, text=text)
    grant = make_confirmed_grant(session, owner_id, records=[record])
    job = JobService(session).create(
        owner_id, grant.id, max_attempts=1, idempotency_key=new_uuid()
    )
    item = job.items[0]
    run = FactExtractionRun(
        id=new_uuid(), job_id=job.id, item_id=item.id,
        source_record_id=record.id, attempt_no=1,
        content_hash=record.content_hash, status="NEEDS_REVIEW",
        unresolved_json=["无法确定具体事件和时间"],
        prompt_id="memory.fact.extract", prompt_version="v1",
        prompt_sha256="a" * 64, created_at=utc_now(),
    )
    session.add(run)
    session.commit()
    return record, run


def test_review_page_edit_confirm_and_archive(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run, _candidate = make_candidate(session, initialized_owner, unknown=True)
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    page = identity_client.get(f"/reviews/{record_id}")
    assert page.status_code == 200
    assert record.current_text in page.text
    assert "LOCATABLE" in page.text
    assert "保留未知" in page.text
    assert 'formaction="/reviews/' in page.text
    assert 'value="SAVE" formnovalidate' in page.text

    saved = identity_client.post(
        f"/reviews/{record_id}/save",
        data={
            "csrf_token": csrf, "version": 1, "action": "SAVE",
            "text": "用户编辑后的待确认稿",
        }, follow_redirects=False,
    )
    assert saved.status_code == 303
    confirmed = identity_client.post(
        f"/reviews/{record_id}/confirm",
        data={
            "csrf_token": csrf, "version": 2, "text": "用户编辑后的正式确认稿",
            "confirm_key": "web-confirm-1", "preserve_unknown": "yes",
        }, follow_redirects=False,
    )
    assert confirmed.status_code == 303
    assert confirmed.headers["location"] == f"/archives/{record_id}"
    archive = identity_client.get(confirmed.headers["location"])
    assert archive.status_code == 200
    assert "用户编辑后的正式确认稿" in archive.text
    assert "USER_EDITED" in archive.text


def test_unresolved_only_page_is_readable_and_cannot_bypass_candidates(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run = make_unresolved_only_run(session, initialized_owner)
        record_id = record.id
    csrf = login_authenticated(identity_client)

    page = identity_client.get(f"/reviews/{record_id}")
    assert page.status_code == 200
    assert record.current_text in page.text
    assert "无法确定具体事件和时间" in page.text
    assert "尚未整理出可确认的事实候选" in page.text
    assert 'id="confirm-form"' not in page.text
    assert "确认当前版" not in page.text

    denied = identity_client.post(
        f"/reviews/{record_id}/confirm",
        data={
            "csrf_token": csrf, "version": 1,
            "text": "绕过页面直接提交的新事实",
            "confirm_key": "empty-unresolved-confirm",
            "preserve_unknown": "yes",
        },
    )
    assert denied.status_code == 409
    with identity_session_factory() as session:
        from app.review.models import CurrentArchive, ReviewDraft

        assert session.query(CurrentArchive).count() == 0
        assert session.query(ReviewDraft).count() == 0


def test_review_without_any_run_explains_no_candidates_without_500(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.grants.factories import create_record

    with identity_session_factory() as session:
        record = create_record(session, initialized_owner)
        record_id = record.id
        session.commit()
    login_authenticated(identity_client)
    page = identity_client.get(f"/reviews/{record_id}")
    assert page.status_code == 200
    assert "还没有可核对的模型结果" in page.text
    assert record.current_text in page.text
    assert 'id="confirm-form"' not in page.text


def test_same_web_confirmation_form_replay_is_idempotent(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run, _candidate = make_candidate(session, initialized_owner)
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    assert identity_client.get(f"/reviews/{record_id}").status_code == 200
    form = {
        "csrf_token": csrf, "version": 1,
        "text": "重复提交的合成确认稿",
        "confirm_key": f"confirm-{record_id}-1",
    }
    first = identity_client.post(
        f"/reviews/{record_id}/confirm", data=form, follow_redirects=False
    )
    assert first.status_code == 303
    assert first.headers["location"] == f"/archives/{record_id}"

    replay = identity_client.post(
        f"/reviews/{record_id}/confirm", data=form, follow_redirects=False
    )
    assert replay.status_code == 303
    assert replay.headers["location"] == f"/archives/{record_id}"
    with identity_session_factory() as session:
        from app.review.models import CurrentArchive, ReviewDraft

        assert session.query(CurrentArchive).count() == 1
        archive = session.query(CurrentArchive).one()
        assert archive.current_text == "重复提交的合成确认稿"
        assert archive.draft_version == 2
        assert session.query(ReviewDraft).one().status == "CONFIRMED"

    changed = identity_client.post(
        f"/reviews/{record_id}/confirm",
        data={**form, "text": "同一确认键试图换成另一正文"},
    )
    assert changed.status_code == 409
    stale_version = identity_client.post(
        f"/reviews/{record_id}/confirm", data={**form, "version": 99}
    )
    assert stale_version.status_code == 409
    with identity_session_factory() as session:
        from app.review.models import CurrentArchive

        assert session.query(CurrentArchive).count() == 1
        assert session.query(CurrentArchive).one().current_text == "重复提交的合成确认稿"


def test_review_csrf_login_and_other_owner(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run, _candidate = make_candidate(session, initialized_owner)
        record_id = record.id
        session.commit()
    response = identity_client.get(f"/reviews/{record_id}", follow_redirects=False)
    assert response.status_code == 303
    csrf = login_authenticated(identity_client)
    denied = identity_client.post(
        f"/reviews/{record_id}/save", data={"version": 1, "text": "无 CSRF"}
    )
    assert denied.status_code == 403
    other = identity_client.get("/reviews/" + "e" * 36)
    assert other.status_code == 404


def test_changed_source_confirmation_returns_409_and_no_archive(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run, _candidate = make_candidate(session, initialized_owner)
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    assert identity_client.get(f"/reviews/{record_id}").status_code == 200
    with identity_session_factory() as session:
        from app.capture.models import SourceRecord

        record = session.get(SourceRecord, record_id)
        record.content_hash = "b" * 64
        record.content_version = 2
        session.commit()
    response = identity_client.post(
        f"/reviews/{record_id}/confirm",
        data={
            "csrf_token": csrf, "version": 1, "text": "不能确认的新稿",
            "confirm_key": "changed-web",
        },
    )
    assert response.status_code == 409
    assert "原文或隐私范围已变化" in response.text
    with identity_session_factory() as session:
        from app.review.models import CurrentArchive

        assert session.query(CurrentArchive).count() == 0
