from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_RECORD_MAX_CHARS
from app.audit.service import AuditService
from app.capture.models import (
    EVENT_TIME_STATUSES,
    MEMORY_CATEGORIES,
    PRIVACY_LEVELS,
    RECORD_KINDS,
    SourceRecord,
)
from app.capture.time import (
    RECORD_TIMEZONE,
    normalize_event_time,
    record_date_for,
    require_aware,
)
from app.db.base import utc_now
from app.db.versioning import VersionConflictError, update_versioned
from app.idempotency.service import (
    IdempotencyKeyReusedError,
    IdempotencyService,
)

__all__ = [
    "CaptureService",
    "EventTimeValidationError",
    "FormKeyReusedError",
    "RecordNotFoundError",
    "TextValidationError",
    "VersionConflictError",
]


class CaptureValidationError(ValueError):
    def __init__(self, message: str, code: str | None = None):
        self.code = code or message
        super().__init__(message)


_UNSET = object()


class TextValidationError(CaptureValidationError):
    pass


class EventTimeValidationError(CaptureValidationError):
    pass


def validate_record_text(text: object, *, max_chars: int = Q07_RECORD_MAX_CHARS) -> str:
    """Validate original text without trimming or rewriting the user's words."""
    if not isinstance(text, str) or not text.strip():
        raise TextValidationError("text must contain non-whitespace content")
    if len(text) > max_chars:
        raise TextValidationError("text exceeds temporary length limit")
    return text


class FormKeyReusedError(IdempotencyKeyReusedError):
    pass


class RecordNotFoundError(LookupError):
    pass


class CaptureService:
    def __init__(
        self,
        session: Session,
        *,
        clock: Callable[[], datetime] | None = None,
        max_text_chars: int = Q07_RECORD_MAX_CHARS,
    ) -> None:
        self.session = session
        self.clock = clock or utc_now
        self.max_text_chars = max_text_chars
        self.audit = AuditService(session)
        self.idempotency = IdempotencyService(session)

    def _now(self) -> datetime:
        return require_aware(self.clock())

    def _validate_text(self, text: str) -> str:
        return validate_record_text(text, max_chars=self.max_text_chars)

    @staticmethod
    def _validate_choice(value: str, allowed: tuple[str, ...], field: str) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise CaptureValidationError(f"invalid {field}")
        return value

    @staticmethod
    def _validate_memory_category(
        record_kind: str, memory_category: str | None
    ) -> str | None:
        if record_kind == "MEMORY":
            if memory_category not in MEMORY_CATEGORIES:
                raise CaptureValidationError(
                    "invalid memory_category", "MEMORY_CATEGORY_INVALID"
                )
            return memory_category
        if memory_category is not None:
            raise CaptureValidationError(
                "invalid memory_category", "MEMORY_CATEGORY_INVALID"
            )
        return None

    def _normalize_time(self, precision: str, value: str | None, text: str | None):
        try:
            return normalize_event_time(precision, value, text)
        except ValueError as exc:
            raise EventTimeValidationError("invalid event time") from exc

    @staticmethod
    def _request_hash(
        text: str,
        privacy_level: str,
        event_precision: str,
        event_value: str | None,
        event_text: str | None,
        record_kind: str = "UNCLASSIFIED",
        source_type: str = "WEB",
        source_connection_id: str | None = None,
        platform_message_id: str | None = None,
        memory_category: str | None = None,
    ) -> str:
        # 使用长度前缀，避免字段拼接产生歧义；form_key 本身不进入哈希。
        parts = (
            source_type,
            record_kind,
            text,
            privacy_level,
            event_precision,
            event_value or "",
            event_text or "",
        )
        if memory_category is not None:
            parts = parts + (memory_category,)
        digest = hashlib.sha256()
        if source_type == "FEISHU":
            # 仅飞书追加平台维度，保持 T04 Web 请求哈希完全不变。
            parts = parts + (source_connection_id or "", platform_message_id or "")
        for part in parts:
            encoded = part.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
        return digest.hexdigest()

    def create_text_record(
        self,
        *,
        owner_id: str,
        text: str,
        form_key: str,
        privacy_level: str = "NORMAL",
        record_kind: str = "UNCLASSIFIED",
        memory_category: str | None = None,
        event_time_precision: str = "UNKNOWN",
        event_time_value: str | None = None,
        event_time_text: str | None = None,
        source_type: str = "WEB",
        source_connection_id: str | None = None,
        platform_message_id: str | None = None,
        platform_event_id: str | None = None,
    ) -> SourceRecord:
        text = self._validate_text(text)
        privacy_level = self._validate_choice(privacy_level, PRIVACY_LEVELS, "privacy_level")
        record_kind = self._validate_choice(record_kind, RECORD_KINDS, "record_kind")
        if record_kind == "MEMORY" and memory_category is None:
            memory_category = "DAILY_NOTE"
        memory_category = self._validate_memory_category(record_kind, memory_category)
        source_type = self._validate_choice(source_type, ("WEB", "FEISHU"), "source_type")
        if source_type == "FEISHU":
            if (
                source_connection_id != "feishu:default"
                or not isinstance(platform_message_id, str)
                or not 1 <= len(platform_message_id) <= 256
            ):
                raise CaptureValidationError("invalid feishu source reference")
            if platform_event_id is not None and not 1 <= len(platform_event_id) <= 256:
                raise CaptureValidationError("invalid feishu event reference")
        elif any(
            value is not None
            for value in (source_connection_id, platform_message_id, platform_event_id)
        ):
            raise CaptureValidationError("web records cannot carry platform references")
        precision, event_value, event_text, event_status = self._normalize_time(
            event_time_precision, event_time_value, event_time_text
        )
        request_hash = self._request_hash(
            text,
            privacy_level,
            precision,
            event_value,
            event_text,
            record_kind,
            source_type,
            source_connection_id,
            platform_message_id,
            memory_category,
        )

        try:
            reservation = self.idempotency.reserve(owner_id, form_key, request_hash)
        except IdempotencyKeyReusedError as exc:
            raise FormKeyReusedError("form key was already used by another payload") from exc
        if not reservation.should_execute:
            existing = self.session.scalar(
                select(SourceRecord).where(
                    SourceRecord.owner_id == owner_id,
                    SourceRecord.id == reservation.record.response_body_ref,
                )
            )
            if existing is None:
                raise RecordNotFoundError("idempotent record reference is unavailable")
            return existing

        received_at = self._now()
        record = SourceRecord(
            owner_id=owner_id,
            source_type=source_type,
            source_connection_id=source_connection_id,
            platform_message_id=platform_message_id,
            platform_event_id=platform_event_id,
            record_kind=record_kind,
            memory_category=memory_category,
            privacy_level=privacy_level,
            current_text=text,
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            content_version=1,
            version=1,
            received_at=received_at,
            record_date=record_date_for(received_at),
            record_timezone=RECORD_TIMEZONE,
            event_time_precision=precision,
            event_time_value=event_value,
            event_time_text=event_text,
            event_time_status=event_status,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.record(
            owner_id=owner_id,
            actor_type="USER",
            action="RECORD_CREATED",
            entity_type="SOURCE_RECORD",
            entity_id=record.id,
            metadata={
                "version": 1,
                "record_kind": record.record_kind,
                "memory_category": record.memory_category,
                "privacy_level": record.privacy_level,
                "event_time_precision": record.event_time_precision,
                "event_time_status": record.event_time_status,
            },
        )
        self.idempotency.complete(
            owner_id,
            form_key,
            request_hash,
            response_status=303,
            response_body_ref=record.id,
        )
        self.session.flush()
        return record

    def get_owned_record(self, owner_id: str, record_id: str) -> SourceRecord:
        record = self.session.scalar(
            select(SourceRecord).where(
                SourceRecord.id == record_id,
                SourceRecord.owner_id == owner_id,
                SourceRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise RecordNotFoundError("record not found")
        return record

    def update_metadata(
        self,
        *,
        owner_id: str,
        record_id: str,
        expected_version: int,
        record_kind: str,
        privacy_level: str,
        event_time_precision: str,
        event_time_value: str | None,
        event_time_text: str | None,
        memory_category: str | None | object = _UNSET,
        event_time_status: str | None = None,
    ) -> SourceRecord:
        record = self.get_owned_record(owner_id, record_id)
        if not isinstance(expected_version, int) or expected_version != record.version:
            raise VersionConflictError("version conflict or stale record")
        if record.privacy_level == "STRICT" and privacy_level != "NORMAL":
            raise CaptureValidationError("strict record is read-only here", "RECORD_STRICT_BLOCKED")
        record_kind = self._validate_choice(record_kind, RECORD_KINDS, "record_kind")
        if memory_category is _UNSET or (
            memory_category is None and record_kind == "MEMORY"
        ):
            if record_kind == "MEMORY":
                memory_category = record.memory_category or "DAILY_NOTE"
            else:
                memory_category = None
        memory_category = self._validate_memory_category(record_kind, memory_category)
        privacy_level = self._validate_choice(privacy_level, PRIVACY_LEVELS, "privacy_level")
        precision, event_value, event_text, event_status = self._normalize_time(
            event_time_precision, event_time_value, event_time_text
        )
        if event_time_status is not None:
            if event_time_status not in EVENT_TIME_STATUSES:
                raise CaptureValidationError("invalid event time status", "EVENT_TIME_INVALID")
            if precision == "UNKNOWN":
                if event_time_status != "NONE":
                    raise CaptureValidationError("invalid event time status", "EVENT_TIME_INVALID")
            elif event_time_status == "NONE":
                raise CaptureValidationError("invalid event time status", "EVENT_TIME_INVALID")
            event_status = event_time_status
        changes: dict[str, object] = {}
        old_values: dict[str, str] = {}

        if record.record_kind != record_kind:
            from app.knowledge.models import KnowledgeItem

            has_knowledge_item = self.session.scalar(select(KnowledgeItem.id).where(
                KnowledgeItem.owner_id == owner_id,
                KnowledgeItem.source_record_id == record_id,
            ).limit(1)) is not None
            if has_knowledge_item:
                raise CaptureValidationError("KNOWLEDGE_KIND_LOCKED")
            changes["record_kind"] = record_kind
            old_values["previous_kind"] = record.record_kind
        if (record.memory_category or None) != memory_category:
            changes["memory_category"] = memory_category
            old_values["previous_memory_category"] = record.memory_category
        if record.privacy_level != privacy_level:
            changes["privacy_level"] = privacy_level
            old_values["previous_privacy"] = record.privacy_level
        time_changed = (
            record.event_time_precision != precision
            or (record.event_time_value or None) != event_value
            or (record.event_time_text or None) != event_text
            or record.event_time_status != event_status
        )
        if time_changed:
            changes.update(
                {
                    "event_time_precision": precision,
                    "event_time_value": event_value,
                    "event_time_text": event_text,
                    "event_time_status": event_status,
                }
            )
            old_values["previous_event_time_precision"] = record.event_time_precision

        if not changes:
            return record

        updated = update_versioned(
            self.session,
            SourceRecord,
            owner_id=owner_id,
            entity_id=record_id,
            expected_version=expected_version,
            values=changes,
        )
        if "record_kind" in changes:
            self.audit.record(
                owner_id=owner_id,
                actor_type="USER",
                action="RECORD_KIND_CHANGED",
                entity_type="SOURCE_RECORD",
                entity_id=record_id,
                metadata={
                    "version": expected_version + 1,
                    "expected_version": expected_version,
                    "record_kind": record_kind,
                    "previous_kind": old_values["previous_kind"],
                    "memory_category": memory_category,
                    "previous_memory_category": old_values.get("previous_memory_category"),
                },
            )
        elif "memory_category" in changes:
            self.audit.record(
                owner_id=owner_id,
                actor_type="USER",
                action="RECORD_KIND_CHANGED",
                entity_type="SOURCE_RECORD",
                entity_id=record_id,
                metadata={
                    "version": expected_version + 1,
                    "expected_version": expected_version,
                    "record_kind": record_kind,
                    "previous_kind": old_values.get("previous_kind", record.record_kind),
                    "memory_category": memory_category,
                    "previous_memory_category": old_values["previous_memory_category"],
                },
            )
        if "privacy_level" in changes:
            self.audit.record(
                owner_id=owner_id,
                actor_type="USER",
                action="RECORD_PRIVACY_CHANGED",
                entity_type="SOURCE_RECORD",
                entity_id=record_id,
                metadata={
                    "version": expected_version + 1,
                    "expected_version": expected_version,
                    "privacy_level": privacy_level,
                    "previous_privacy": old_values["previous_privacy"],
                },
            )
        if time_changed:
            self.audit.record(
                owner_id=owner_id,
                actor_type="USER",
                action="RECORD_EVENT_TIME_CHANGED",
                entity_type="SOURCE_RECORD",
                entity_id=record_id,
                metadata={
                    "version": expected_version + 1,
                    "expected_version": expected_version,
                    "event_time_precision": precision,
                    "previous_event_time_precision": old_values[
                        "previous_event_time_precision"
                    ],
                    "event_time_status": event_status,
                },
            )
        self.session.flush()
        return updated

    def classify_record(
        self,
        *,
        owner_id: str,
        record_id: str,
        expected_version: int,
        target: str,
    ) -> SourceRecord:
        """把未分类/已分类记录归入每日小记、回忆拾取或知识目录之一。"""
        targets = {
            "DAILY_NOTE": ("MEMORY", "DAILY_NOTE"),
            "RECALL": ("MEMORY", "RECALL"),
            "KNOWLEDGE": ("KNOWLEDGE", None),
        }
        if target not in targets:
            raise CaptureValidationError("invalid classify target", "CLASSIFY_TARGET_INVALID")
        record_kind, memory_category = targets[target]
        record = self.get_owned_record(owner_id, record_id)
        if record.privacy_level == "STRICT":
            raise CaptureValidationError("strict record cannot be classified", "RECORD_STRICT_BLOCKED")
        return self.update_metadata(
            owner_id=owner_id,
            record_id=record_id,
            expected_version=expected_version,
            record_kind=record_kind,
            memory_category=memory_category,
            privacy_level=record.privacy_level,
            event_time_precision=record.event_time_precision,
            event_time_value=record.event_time_value,
            event_time_text=record.event_time_text,
            event_time_status=record.event_time_status,
        )
