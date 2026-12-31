from __future__ import annotations

import pytest

from app.day.selection import DaySelectionError, DaySelectionService, SelectionChoice
from app.review.models import CurrentArchive, ReviewDraft
from tests.review.test_archive_service import make_candidate


def prepared_record(session_factory, owner_id, text="某天记录", day="2026-08-01"):
    with session_factory() as session:
        record, _run, candidate = make_candidate(session, owner_id, text=text)
        record.record_date = day
        session.commit()
        return record.id, candidate.id


def confirm(record_id, key, text="人工核对后的事实", version=1, **kwargs):
    return SelectionChoice(
        record_id=record_id, text=text, draft_version=version,
        confirm_key=key, preserve_unknown=True, **kwargs,
    )


def test_confirm_one_record_does_not_touch_same_day_or_other_day(session_factory, owner_id):
    first, _ = prepared_record(session_factory, owner_id, "第一条", "2026-08-01")
    second, _ = prepared_record(session_factory, owner_id, "第二条", "2026-08-01")
    other, _ = prepared_record(session_factory, owner_id, "另一天", "2026-08-02")
    with session_factory() as session:
        service = DaySelectionService(session)
        archive = service.confirm_choice(owner_id, confirm(first, "day-key-1"))
        session.commit()
        assert archive.current_text == "人工核对后的事实"
        assert session.query(CurrentArchive).count() == 1
        assert session.get(CurrentArchive, archive.id).source_record_id == first
        assert session.query(ReviewDraft).filter_by(source_record_id=second).count() == 0
        assert session.query(CurrentArchive).filter_by(source_record_id=other).count() == 0


def test_edited_confirm_and_idempotent_replay(session_factory, owner_id):
    record_id, _ = prepared_record(session_factory, owner_id)
    with session_factory() as session:
        service = DaySelectionService(session)
        choice = confirm(record_id, "same-key", text="修改后的准确文本")
        archive = service.confirm_choice(owner_id, choice)
        version = archive.version
        again = service.confirm_choice(owner_id, choice)
        session.commit()
        assert again.id == archive.id
        assert again.version == version
        assert again.current_text == "修改后的准确文本"


def test_later_and_reject_only_current_record(session_factory, owner_id):
    first, _ = prepared_record(session_factory, owner_id, "第一条")
    second, _ = prepared_record(session_factory, owner_id, "第二条")
    with session_factory() as session:
        service = DaySelectionService(session)
        service.later(owner_id, first, "第一条", 1)
        service.reject(owner_id, second, "第二条", 1)
        session.commit()
        first_draft = session.query(ReviewDraft).filter_by(source_record_id=first).one()
        second_draft = session.query(ReviewDraft).filter_by(source_record_id=second).one()
        assert first_draft.status == "LATER"
        assert second_draft.status == "REJECTED"
        assert session.query(CurrentArchive).count() == 0


def test_cross_owner_and_stale_version_rejected(session_factory, owner_id):
    record_id, _ = prepared_record(session_factory, owner_id)
    with session_factory() as session:
        service = DaySelectionService(session)
        try:
            service.confirm_choice("other-owner", confirm(record_id, "cross"))
            raise AssertionError("cross-owner accepted")
        except DaySelectionError as exc:
            assert exc.code == "DAY_RECORD_NOT_FOUND"
        try:
            service.confirm_choice(owner_id, confirm(record_id, "stale", version=99))
            raise AssertionError("stale version accepted")
        except Exception as exc:
            assert getattr(exc, "code", "") == "REVIEW_DRAFT_CONFLICT"


def test_confirm_key_replay_cannot_switch_between_plain_and_style_candidate(
    session_factory, owner_id
):
    from app.styles.models import StyleCandidate
    from tests.styles.test_style_workflow import prepare_style, run_style

    with session_factory() as session:
        record, _run, _candidate = make_candidate(session, owner_id)
        record_id = record.id
        session.commit()
    job, _ = prepare_style(
        session_factory, owner_id, "BAIMIAO", record_id=record_id, label="replay-binding"
    )
    run_style(session_factory, "BAIMIAO", record_id, "相同确认文本", job)
    with session_factory() as session:
        candidate_id = session.query(StyleCandidate).one().id
        service = DaySelectionService(session)
        first = service.confirm_choice(owner_id, SelectionChoice(
            record_id=record_id, text="相同确认文本", draft_version=1,
            confirm_key="shared-day-confirm-key", preserve_unknown=True,
        ))
        session.commit()
        with pytest.raises(DaySelectionError) as exc:
            service.confirm_choice(owner_id, SelectionChoice(
                record_id=record_id, text="相同确认文本", draft_version=2,
                confirm_key="shared-day-confirm-key", candidate_id=candidate_id,
                acknowledge_replace=True, preserve_unknown=True,
            ))
        assert exc.value.code == "DAY_IDEMPOTENCY_REUSED"
        assert session.get(StyleCandidate, candidate_id).status == "PENDING"
        assert session.query(CurrentArchive).one().id == first.id


def test_style_choice_requires_fact_draft_and_marks_only_record_candidates(
    session_factory, owner_id
):
    from app.styles.models import StyleCandidate
    from tests.styles.test_style_workflow import prepare_style, run_style

    record_id, _ = prepared_record(session_factory, owner_id)
    prepare_style(
        session_factory, owner_id, "BAIMIAO", record_id=record_id, label="day"
    )
    run_style(session_factory, "BAIMIAO", record_id, "事实候选文本")
    with session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        service = DaySelectionService(session)
        archive = service.confirm_choice(owner_id, SelectionChoice(
            record_id=record_id, text="风格文本", draft_version=1,
            confirm_key="style-day-key", candidate_id=candidate.id,
            acknowledge_replace=True, preserve_unknown=True,
        ))
        session.commit()
        assert archive.current_text == "风格文本"
        assert candidate.status == "ADOPTED"
