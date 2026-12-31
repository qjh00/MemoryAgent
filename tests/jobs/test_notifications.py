from __future__ import annotations

from app.jobs.models import NotificationOutbox
from app.jobs.notifications import OutboxDispatcher
from app.jobs.service import JobService
from tests.jobs.factories import make_confirmed_grant


def _job_with_event(session_factory, owner_id):
    with session_factory() as session:
        grant = make_confirmed_grant(session, owner_id)
        job = JobService(session).create(owner_id, grant.id, max_attempts=1, idempotency_key="n")
        job.status = "CANCELLED"
        JobService(session).notify(job, "JOB_CANCELLED")
        session.commit()
        return job.id


def test_outbox_success_is_marked_sent_without_body(session_factory, owner_id):
    job_id = _job_with_event(session_factory, owner_id)
    sent = []
    dispatcher = OutboxDispatcher(session_factory, type("Sink", (), {"send": lambda self, p: sent.append(p)})(),
                                  max_attempts=2)
    assert dispatcher.dispatch_one()
    assert dispatcher.dispatch_one() is None
    assert len(sent) == 1
    assert "record_text" not in sent[0]
    with session_factory() as session:
        event = session.query(NotificationOutbox).one()
        assert event.status == "SENT"
        assert event.attempt_count == 1
        assert event.sent_at is not None


def test_outbox_rejects_free_text_error_code_without_sending(session_factory, owner_id):
    job_id = _job_with_event(session_factory, owner_id)
    sent = []
    with session_factory() as session:
        event = session.query(NotificationOutbox).one()
        event.payload_json = {
            "job_id": job_id,
            "status": "FAILED_FINAL",
            "counts": {"FAILED_FINAL": 1},
            "error_code": "exception text with record body and search terms",
        }
        session.commit()

    dispatcher = OutboxDispatcher(
        session_factory,
        type("Sink", (), {"send": lambda self, p: sent.append(p)})(),
        max_attempts=2,
    )
    assert dispatcher.dispatch_one()
    assert sent == []
    with session_factory() as session:
        event = session.query(NotificationOutbox).one()
        assert event.status == "FAILED"
        assert event.last_error == "PAYLOAD_INVALID_ERROR_CODE"


def test_outbox_failure_stops_at_explicit_limit(session_factory, owner_id):
    _job_with_event(session_factory, owner_id)

    class FailingSink:
        def __init__(self):
            self.calls = 0

        def send(self, payload):
            self.calls += 1
            raise RuntimeError("offline synthetic failure")

    sink = FailingSink()
    dispatcher = OutboxDispatcher(session_factory, sink, max_attempts=2)
    dispatcher.dispatch_one()
    dispatcher.dispatch_one()
    assert dispatcher.dispatch_one() is None
    assert sink.calls == 2
    with session_factory() as session:
        event = session.query(NotificationOutbox).one()
        assert event.status == "FAILED"
        assert event.attempt_count == 2
        assert event.last_error == "NOTIFICATION_SEND_FAILED"
