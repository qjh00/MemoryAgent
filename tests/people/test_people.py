from __future__ import annotations

from app.people.models import Person, PersonMention
from app.people.service import PersonError, PersonService
from tests.review.test_archive_service import make_candidate


def make_fact(session_factory, owner_id, text, day="2026-08-01", people=("小王",)):
    with session_factory() as session:
        record, run, candidate = make_candidate(session, owner_id, text=text)
        record.record_date = day
        candidate.payload_json = {
            **candidate.payload_json,
            "people": list(people),
            "evidence": [{"record_id": record.id, "start": 0, "end": len(text), "quote": text}],
        }
        session.commit()
        run_id = run.id
        record_id = record.id
    with session_factory() as session:
        count = PersonService(session).generate_from_fact_run(owner_id, run_id)
        session.commit()
        assert count == len(people)
    return record_id


def test_same_name_across_records_not_merged_and_confirmation_controls_filter(
    session_factory, owner_id
):
    first = make_fact(session_factory, owner_id, "小王和甲散步", people=("小王",))
    second = make_fact(session_factory, owner_id, "小王在另一个城市", day="2026-08-02", people=("小王",))
    with session_factory() as session:
        people = list(session.query(Person).order_by(Person.created_at).all())
        assert len(people) == 2
        assert all(person.canonical_person_id is None for person in people)
        service = PersonService(session)
        assert service.filter_records(owner_id, people[0].id) == []
        service.decide(owner_id, people[0].id, "confirm", display_name="小王（甲记录）")
        session.commit()
        assert [r.id for r in service.filter_records(owner_id, people[0].id)] == [first]
        assert service.filter_records(owner_id, people[1].id) == []
        assert [r.id for r in service.filter_records(owner_id, people[0].id, "2026-08-02")] == []
        assert [r.id for r in service.filter_records(owner_id, people[0].id, "2026-08-01")] == [first]
        assert second != first


def test_bad_evidence_offset_or_name_not_located_creates_nothing(session_factory, owner_id):
    with session_factory() as session:
        record, run, candidate = make_candidate(session, owner_id, text="原文只有甲")
        candidate.payload_json = {
            **candidate.payload_json, "people": ["小王"],
            "evidence": [{"record_id": record.id, "start": 0, "end": 4, "quote": "原文只有甲"}],
        }
        session.commit()
        assert PersonService(session).generate_from_fact_run(owner_id, run.id) == 0
        assert session.query(Person).count() == 0


def test_unlink_and_stale_after_source_edit(session_factory, owner_id):
    record_id = make_fact(session_factory, owner_id, "小王今天来了")
    with session_factory() as session:
        mention = session.query(PersonMention).one()
        person_id = mention.person_id
        service = PersonService(session)
        service.decide(owner_id, person_id, "confirm")
        session.commit()
        service.unlink(owner_id, mention.id)
        session.commit()
        assert session.query(PersonMention).count() == 0
        assert service.filter_records(owner_id, person_id) == []

    second = make_fact(session_factory, owner_id, "小王明天再来", day="2026-08-03")
    with session_factory() as session:
        from app.capture.models import SourceRecord

        record = session.get(SourceRecord, second)
        record.current_text = "原话已改变"
        record.content_hash = "b" * 64
        record.content_version += 1
        session.commit()
        service = PersonService(session)
        service.refresh_stale(owner_id, second)
        session.commit()
        stale = session.query(PersonMention).filter_by(source_record_id=second).one()
        assert stale.status == "STALE"
        assert service.filter_records(owner_id, stale.person_id) == []


def test_cross_owner_cannot_decide_or_filter(session_factory, owner_id):
    make_fact(session_factory, owner_id, "小王")
    with session_factory() as session:
        person_id = session.query(Person).one().id
        try:
            PersonService(session).decide("other", person_id, "confirm")
            raise AssertionError("cross-owner accepted")
        except PersonError as exc:
            assert exc.code == "PERSON_NOT_FOUND"


def test_delete_record_removes_mention_and_name(session_factory, owner_id, tmp_path):
    from app.deletion.service import DeletionScope, DeletionService

    record_id = make_fact(session_factory, owner_id, "小王的秘密")
    with session_factory() as session:
        deletion = DeletionService(
            session, manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
        )
        deletion.execute(owner_id, DeletionScope("RECORDS", (record_id,)), "delete-person")
        session.commit()
        assert session.query(PersonMention).count() == 0
        assert session.query(Person).count() == 0
