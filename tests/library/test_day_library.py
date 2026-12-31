from __future__ import annotations

from datetime import date

from app.library.query import LibraryFilters, list_records, status_counts
from app.review.service import ReviewService
from tests.identity.conftest import login_authenticated
from tests.review.test_archive_service import make_candidate


def test_record_day_counts_and_unknown_event_time(session_factory, owner_id):
    with session_factory() as session:
        confirmed, _run, _candidate = make_candidate(session, owner_id, text="已确认原话：爬山")
        later, _run, _candidate = make_candidate(session, owner_id, text="稍后原话：看书")
        rejected, _run, _candidate = make_candidate(session, owner_id, text="拒绝原话：吃饭")
        for record in (confirmed, later, rejected):
            record.record_date = date(2026, 12, 14)
            record.event_time_precision = "UNKNOWN"
            record.event_time_value = None
            record.event_time_status = "NONE"
        service = ReviewService(session)
        confirmed_draft = service.initialize_from_latest_run(owner_id, confirmed.id)
        service.confirm(
            owner_id, confirmed.id, text="正式确认版：小甲爬山",
            version=confirmed_draft.version, confirm_key="day-confirmed",
        )
        later_draft = service.initialize_from_latest_run(owner_id, later.id)
        service.save(owner_id, later.id, text="稍后草稿秘密词", version=1, action="LATER")
        rejected_draft = service.initialize_from_latest_run(owner_id, rejected.id)
        service.save(owner_id, rejected.id, text="拒绝草稿秘密词", version=1, action="REJECT")
        session.commit()

        counts = status_counts(session, owner_id, record_date=date(2026, 12, 14))
        assert counts == {
            "PENDING": 0, "CONFIRMED": 1, "REJECTED": 1, "LATER": 1, "FAILED": 0,
        }
        rows, total = list_records(
            session, owner_id, LibraryFilters(record_date=date(2026, 12, 14))
        )
        assert total == 3
        for status in ("CONFIRMED", "REJECTED", "LATER"):
            filtered, total = list_records(session, owner_id, LibraryFilters(
                record_date=date(2026, 12, 14), status=status
            ))
            assert total == 1
            assert filtered[0].review_status == status


def test_calendar_opens_latest_record_day_and_day_has_library_navigation(
    identity_client, identity_session_factory, initialized_owner
):
    from datetime import timedelta

    from app.db.base import utc_now
    from tests.grants.factories import create_record

    with identity_session_factory() as session:
        older = create_record(session, initialized_owner)
        older.record_date = date(2026, 12, 10)
        latest = create_record(session, initialized_owner)
        latest.record_date = date(2026, 12, 14)
        latest.received_at = utc_now() + timedelta(seconds=1)
        session.commit()
    login_authenticated(identity_client)
    response = identity_client.get("/calendar", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/display/daily"

    page = identity_client.get("/days/2026-12-14")
    assert page.status_code == 200
    assert 'href="/days/2026-12-13"' in page.text
    assert 'href="/days/2026-12-15"' in page.text
    assert 'href="/library"' in page.text
    shell = identity_client.get("/manage/security")
    assert 'href="/organize/classify"' in shell.text


def test_library_default_excludes_drafts_and_keyword_searches_archive(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        confirmed, _run, _candidate = make_candidate(session, initialized_owner, text="原话包含旧词")
        later, _run, _candidate = make_candidate(session, initialized_owner, text="另一条原话")
        for record in (confirmed, later):
            record.record_date = date(2026, 12, 14)
        service = ReviewService(session)
        draft = service.initialize_from_latest_run(initialized_owner, confirmed.id)
        service.confirm(
            initialized_owner, confirmed.id, text="正式档案包含独特词蓝鲸",
            version=draft.version, confirm_key="library-1",
        )
        later_draft = service.initialize_from_latest_run(initialized_owner, later.id)
        service.save(
            initialized_owner, later.id, text="稍后草稿包含秘密词海豚",
            version=later_draft.version, action="LATER",
        )
        session.commit()
    login_authenticated(identity_client)
    page = identity_client.get("/library")
    assert page.status_code == 200
    assert "蓝鲸" in page.text
    assert "另一条原话" not in page.text
    search = identity_client.get("/library?q=蓝鲸")
    assert "蓝鲸" in search.text
    assert "共 1 条" in search.text
    draft_search = identity_client.get("/library?status=LATER&q=海豚")
    assert "筛选没有结果" in draft_search.text
    original_search = identity_client.get("/library?q=旧词")
    assert "共 1 条" in original_search.text


def test_cross_day_backfill_stays_on_record_day_not_event_date(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        record, _run, _candidate = make_candidate(session, initialized_owner)
        record.record_date = date(2026, 12, 14)
        record.event_time_precision = "DATE"
        record.event_time_value = "2020-01-02"
        record.event_time_status = "USER_CONFIRMED"
        session.commit()
    login_authenticated(identity_client)
    page = identity_client.get("/days/2026-12-14")
    assert page.status_code == 200
    assert "2020-01-02" in page.text
    old_day = identity_client.get("/days/2020-01-02")
    assert "这一天还没有记录" in old_day.text
    filtered = identity_client.get("/library?event_from=2020-01-01&event_to=2020-12-31&status=")
    assert filtered.status_code == 200
    assert "共 1 条" in filtered.text


def test_empty_invalid_and_owner_scoped_pages(identity_client, initialized_owner):
    login_authenticated(identity_client)
    assert identity_client.get("/days/2026-12-14").status_code == 200
    invalid = identity_client.get("/days/not-a-date")
    assert invalid.status_code == 404
    assert identity_client.get("/library?page=0").status_code == 400
    assert identity_client.get("/library?status=UNKNOWN").status_code == 400
