from __future__ import annotations

import re
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.base import utc_now
from app.jobs.models import NotificationOutbox
from app.security.redaction import PayloadSecurityError, assert_safe_metadata_payload

NOTIFICATION_FIELDS = {"job_id", "status", "counts", "error_code", "unknown_outcome"}
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,79}$")
_SAFE_JOB_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _validate_notification_values(payload: dict) -> None:
    job_id = payload.get("job_id")
    if not isinstance(job_id, str) or not _SAFE_JOB_ID.fullmatch(job_id):
        raise PayloadSecurityError("PAYLOAD_INVALID_JOB_ID")
    status = payload.get("status")
    if not isinstance(status, str) or not _SAFE_CODE.fullmatch(status):
        raise PayloadSecurityError("PAYLOAD_INVALID_STATUS")
    if "error_code" in payload and payload["error_code"] is not None:
        error_code = payload["error_code"]
        if not isinstance(error_code, str) or not _SAFE_CODE.fullmatch(error_code):
            raise PayloadSecurityError("PAYLOAD_INVALID_ERROR_CODE")
    if "unknown_outcome" in payload and not isinstance(payload["unknown_outcome"], bool):
        raise PayloadSecurityError("PAYLOAD_INVALID_BOOLEAN")
    counts = payload.get("counts", {})
    if not isinstance(counts, dict):
        raise PayloadSecurityError("PAYLOAD_INVALID_COUNTS")
    for key, value in counts.items():
        if (
            not isinstance(key, str)
            or not _SAFE_CODE.fullmatch(key)
            or isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
        ):
            raise PayloadSecurityError("PAYLOAD_INVALID_COUNTS")


class NotificationSink(Protocol):
    """测试/未来渠道端口；只接收无正文 payload，不接触记录原文。"""

    def send(self, payload: dict) -> None: ...


class LoggingNotificationSink:
    """本地占位发送器：不访问网络，视为已处理但不声称外部送达。"""

    def send(self, payload: dict) -> None:
        return None


class OutboxDispatcher:
    def __init__(
        self,
        session_factory: sessionmaker,
        sink: NotificationSink,
        *,
        max_attempts: int,
        clock=utc_now,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        self.session_factory = session_factory
        self.sink = sink
        self.max_attempts = max_attempts
        self.clock = clock

    def dispatch_one(self) -> str | None:
        with self.session_factory() as session:
            event = session.scalar(
                select(NotificationOutbox)
                .where(NotificationOutbox.status.in_(["PENDING", "FAILED_RETRYABLE"]))
                .order_by(NotificationOutbox.created_at, NotificationOutbox.id)
                .limit(1)
            )
            if event is None:
                return None
            event.status = "SENDING"
            event.attempt_count += 1
            event_id = event.id
            payload = dict(event.payload_json)
            session.commit()
        try:
            assert_safe_metadata_payload(payload, allowed_top_level=NOTIFICATION_FIELDS)
            _validate_notification_values(payload)
            self.sink.send(payload)
        except PayloadSecurityError as exc:
            with self.session_factory() as session:
                event = session.get(NotificationOutbox, event_id)
                event.status = "FAILED"
                event.last_error = exc.code
                session.commit()
        except Exception:
            with self.session_factory() as session:
                event = session.get(NotificationOutbox, event_id)
                event.last_error = "NOTIFICATION_SEND_FAILED"
                if event.attempt_count >= self.max_attempts:
                    event.status = "FAILED"
                else:
                    event.status = "FAILED_RETRYABLE"
                session.commit()
        else:
            with self.session_factory() as session:
                event = session.get(NotificationOutbox, event_id)
                event.status = "SENT"
                event.sent_at = self.clock()
                event.last_error = None
                session.commit()
        return event_id
