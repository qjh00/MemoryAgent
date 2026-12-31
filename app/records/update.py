from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.analysis_limits import Q07_RECORD_MAX_CHARS
from app.audit.service import AuditService
from app.capture.models import SourceRecord
from app.capture.service import (
    CaptureService,
    FormKeyReusedError,
    RecordNotFoundError,
    validate_record_text,
)
from app.db.versioning import VersionConflictError, update_versioned
from app.idempotency.service import IdempotencyKeyReusedError, IdempotencyService

__all__ = ["RecordUpdateResult", "RecordUpdateService"]


@dataclass(frozen=True)
class RecordUpdateResult:
    record: SourceRecord
    changed: bool
    replayed: bool


class RecordUpdateService:
    """Explicit user edits to current original text, without retaining old text."""

    def __init__(
        self,
        session: Session,
        *,
        clock: Callable[[], datetime] | None = None,
        max_text_chars: int = Q07_RECORD_MAX_CHARS,
    ) -> None:
        self.session = session
        self.max_text_chars = max_text_chars
        self.records = CaptureService(session, clock=clock, max_text_chars=max_text_chars)
        self.audit = AuditService(session)
        self.idempotency = IdempotencyService(session)

    @staticmethod
    def _request_hash(
        *,
        record_id: str,
        expected_version: int,
        expected_content_version: int,
        text: str,
    ) -> str:
        digest = hashlib.sha256()
        for part in (
            record_id,
            str(expected_version),
            str(expected_content_version),
            text,
        ):
            encoded = part.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
        return digest.hexdigest()

    def update_text(
        self,
        *,
        owner_id: str,
        record_id: str,
        expected_version: int,
        expected_content_version: int,
        text: str,
        form_key: str,
    ) -> RecordUpdateResult:
        text = validate_record_text(text, max_chars=self.max_text_chars)
        # 资源不存在、跨 owner 和已删除统一为最小信息的 not found。
        record = self.records.get_owned_record(owner_id, record_id)
        request_hash = self._request_hash(
            record_id=record_id,
            expected_version=expected_version,
            expected_content_version=expected_content_version,
            text=text,
        )
        try:
            reservation = self.idempotency.reserve(owner_id, form_key, request_hash)
        except IdempotencyKeyReusedError as exc:
            raise FormKeyReusedError(
                "form key was already used by another text edit"
            ) from exc

        if not reservation.should_execute:
            # 重放发生在后续元数据修改之后时，不能再拿旧版本号比较。
            current = self.records.get_owned_record(owner_id, record_id)
            return RecordUpdateResult(current, changed=False, replayed=True)

        if (
            type(expected_version) is not int
            or type(expected_content_version) is not int
            or expected_version != record.version
            or expected_content_version != record.content_version
        ):
            raise VersionConflictError("record text or metadata has changed")

        previous_content_version = record.content_version
        if record.current_text == text:
            self.idempotency.complete(
                owner_id,
                form_key,
                request_hash,
                response_status=303,
                response_body_ref=record.id,
            )
            self.session.flush()
            return RecordUpdateResult(record, changed=False, replayed=False)

        updated = update_versioned(
            self.session,
            SourceRecord,
            owner_id=owner_id,
            entity_id=record_id,
            expected_version=expected_version,
            values={
                "current_text": text,
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "content_version": expected_content_version + 1,
            },
            additional_expected={
                "content_version": expected_content_version,
                "deleted_at": None,
            },
        )
        from app.people.service import PersonService

        PersonService(self.session).refresh_stale(owner_id, record_id)
        self.audit.record(
            owner_id=owner_id,
            actor_type="USER",
            action="RECORD_TEXT_CHANGED",
            entity_type="SOURCE_RECORD",
            entity_id=record_id,
            metadata={
                "expected_version": expected_version,
                "version": expected_version + 1,
                "previous_content_version": previous_content_version,
                "content_version": expected_content_version + 1,
            },
        )
        self.idempotency.complete(
            owner_id,
            form_key,
            request_hash,
            response_status=303,
            response_body_ref=record_id,
        )
        self.session.flush()
        return RecordUpdateResult(updated, changed=True, replayed=False)
