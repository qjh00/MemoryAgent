from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TextIO

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.audit.service import AuditService
from app.capture.models import SourceRecord
from app.capture.service import CaptureService, TextValidationError
from app.config import Settings
from app.integrations.feishu.adapter import parse_event_dict
from app.integrations.feishu.client import ReplyClient
from app.integrations.feishu.message_renderer import (
    MessageTextError,
    already_processed_deleted,
    already_saved,
    failed,
    invalid_text,
    saved,
    unknown,
    unsupported,
)
from app.integrations.feishu.models import EventParseError, FeishuMessageEvent
from app.integrations.feishu.policy import authorize_event

SAFE_LOGGER = logging.getLogger("memory_agent.feishu")


@dataclass(frozen=True, slots=True)
class HandleResult:
    status: str
    record_id: str | None = None
    reply_status: str = "NOT_SENT"


def message_form_key(message_id: str) -> str:
    return "feishu:message:" + hashlib.sha256(message_id.encode("utf-8")).hexdigest()


class FeishuEventHandler:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        owner_id: str,
        settings: Settings,
        reply_client: ReplyClient,
        clock: Callable[[], datetime],
        log_stream: TextIO | None = None,
        commit_outcome: Literal["NORMAL", "UNKNOWN"] = "NORMAL",
    ) -> None:
        self.session_factory = session_factory
        self.owner_id = owner_id
        self.settings = settings
        self.reply_client = reply_client
        self.clock = clock
        self.log_stream = log_stream
        self.commit_outcome = commit_outcome

    def _log(self, event: str, **fields: str) -> None:
        # 仅允许调用方传入固定结果码；不要把原始事件或错误对象传到这里。
        payload = {"event": event, **fields}
        line = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        if self.log_stream is not None:
            self.log_stream.write(line + "\n")
            self.log_stream.flush()
        else:
            SAFE_LOGGER.info(line)

    def _reply(self, event: FeishuMessageEvent, text: str) -> str:
        if not self.settings.feishu_reply_enabled:
            return "DISABLED"
        try:
            self.reply_client.reply_text(message_id=event.message_id, text=text)
            return "SENT"
        except Exception:
            self._log("feishu_reply_failed", result="REPLY_FAILED")
            return "FAILED"

    def _reject(self, reason: str) -> HandleResult:
        try:
            with self.session_factory() as session:
                AuditService(session).record(
                    owner_id=self.owner_id,
                    actor_type="SYSTEM",
                    action="FEISHU_EVENT_REJECTED",
                    entity_type="INTEGRATION_EVENT",
                    metadata={"decision": "REJECTED", "reason": reason},
                )
                session.commit()
        except SQLAlchemyError:
            # 审计失败也不能 fail-open（放开未授权消息）；只记录固定错误类别。
            self._log("feishu_rejection_audit_failed", result="AUDIT_FAILED")
        self._log("feishu_event_rejected", result="REJECTED", reason=reason)
        return HandleResult("REJECTED")

    def handle_raw(self, raw: dict) -> HandleResult:
        try:
            event = parse_event_dict(raw)
        except EventParseError:
            return self._reject("MALFORMED_EVENT")
        return self.handle_event(event)

    def handle_event(self, event: FeishuMessageEvent) -> HandleResult:
        decision = authorize_event(self.settings, event)
        if decision is not None:
            return self._reject(decision.reason)

        from app.integrations.feishu.message_renderer import extract_text

        try:
            text = extract_text(event)
        except MessageTextError as exc:
            status = exc.status
            reply = unsupported() if status == "UNSUPPORTED" else invalid_text(
                self.settings.record_max_chars
            )
            reply_status = self._reply(event, reply)
            return HandleResult(status, reply_status=reply_status)

        form_key = message_form_key(event.message_id)
        try:
            with self.session_factory() as session:
                service = CaptureService(
                    session,
                    clock=self.clock,
                    max_text_chars=self.settings.record_max_chars,
                )
                existing_before = session.scalar(
                    select(SourceRecord).where(
                        SourceRecord.owner_id == self.owner_id,
                        SourceRecord.source_type == "FEISHU",
                        SourceRecord.source_connection_id == "feishu:default",
                        SourceRecord.platform_message_id == event.message_id,
                    )
                )
                was_existing = existing_before is not None
                if existing_before is not None and existing_before.deleted_at is not None:
                    return self._deleted_result(event)
                try:
                    record = service.create_text_record(
                        owner_id=self.owner_id,
                        text=text,
                        form_key=form_key,
                        source_type="FEISHU",
                        source_connection_id="feishu:default",
                        platform_message_id=event.message_id,
                        platform_event_id=event.event_id,
                    )
                    record_id = record.id
                    is_new = not was_existing
                    if self.commit_outcome == "UNKNOWN":
                        raise _UnknownCommit()
                    try:
                        session.commit()
                    except Exception as exc:
                        # commit 抛错不能证明事务一定未提交；按结果未知处理。
                        raise _UnknownCommit() from exc
                except IntegrityError:
                    session.rollback()
                    return self._handle_duplicate_after_integrity_error(event)
                except _UnknownCommit:
                    raise
                except Exception:
                    session.rollback()
                    raise
        except _UnknownCommit:
            self._log("feishu_commit_unknown", result="UNKNOWN")
            reply_status = self._reply(event, unknown())
            return HandleResult("UNKNOWN", reply_status=reply_status)
        except TextValidationError:
            reply_status = self._reply(
                event, invalid_text(self.settings.record_max_chars)
            )
            return HandleResult("INVALID_TEXT", reply_status=reply_status)
        except Exception:
            self._log("feishu_capture_failed", result="FAILED")
            reply_status = self._reply(event, failed())
            return HandleResult("FAILED", reply_status=reply_status)

        status = "SAVED" if is_new else "ALREADY_SAVED"
        self._log("feishu_capture_completed", result=status)
        message = saved(self.settings.feishu_workspace_base_url, record_id) if is_new else already_saved(
            self.settings.feishu_workspace_base_url, record_id
        )
        reply_status = self._reply(event, message)
        return HandleResult(status, record_id=record_id, reply_status=reply_status)

    def _deleted_result(self, event: FeishuMessageEvent) -> HandleResult:
        reply_status = self._reply(event, already_processed_deleted())
        return HandleResult("ALREADY_PROCESSED_DELETED", reply_status=reply_status)

    def _handle_duplicate_after_integrity_error(
        self, event: FeishuMessageEvent
    ) -> HandleResult:
        with self.session_factory() as session:
            record = session.scalar(
                select(SourceRecord).where(
                    SourceRecord.owner_id == self.owner_id,
                    SourceRecord.source_type == "FEISHU",
                    SourceRecord.source_connection_id == "feishu:default",
                    SourceRecord.platform_message_id == event.message_id,
                )
            )
            if record is None:
                self._log("feishu_duplicate_lookup_failed", result="FAILED")
                reply_status = self._reply(event, failed())
                return HandleResult("FAILED", reply_status=reply_status)
            if record.deleted_at is not None:
                reply_status = self._reply(event, already_processed_deleted())
                return HandleResult(
                    "ALREADY_PROCESSED_DELETED", reply_status=reply_status
                )
            record_id = record.id
        reply_status = self._reply(
            event, already_saved(self.settings.feishu_workspace_base_url, record_id)
        )
        return HandleResult(
            "ALREADY_SAVED", record_id=record_id, reply_status=reply_status
        )


class _UnknownCommit(RuntimeError):
    pass
