from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.audit.models import AuditLog

ACTOR_TYPES = {"USER", "SYSTEM", "PLATFORM"}
SAFE_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
SAFE_ENTITY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
SAFE_TRACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

# 只允许已知的元数据键；新增字段必须同步 SpecDD、测试和决策评审。
ALLOWED_METADATA_KEYS = {
    "version",
    "expected_version",
    "content_version",
    "previous_content_version",
    "count",
    "status",
    "error_code",
    "retryable",
    "job_id",
    "item_id",
    "prompt_id",
    "prompt_version",
    "prompt_sha256",
    "schema_version",
    "model",
    "provider",
    "attempt_no",
    "duration_ms",
    "http_status",
    "record_kind",
    "previous_kind",
    "memory_category",
    "previous_memory_category",
    "section",
    "privacy_level",
    "previous_privacy",
    "event_time_precision",
    "previous_event_time_precision",
    "event_time_status",
    "decision",
    "reason",
    "reply_status",
    "grant_id",
    "record_count",
    "excluded_count",
    "budget_state",
}

MAX_METADATA_STRING_LENGTH = 256
MAX_METADATA_FIELDS = 32


class UnsafeAuditMetadataError(ValueError):
    """审计元数据超出固定白名单或包含不受支持的结构。"""


def _validate_identifier(value: str, *, field: str, pattern: re.Pattern[str]) -> None:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"invalid audit field: {field}")


def validate_metadata(metadata: dict[str, Any] | None) -> dict[str, object]:
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise UnsafeAuditMetadataError("metadata must be an object")
    if len(metadata) > MAX_METADATA_FIELDS:
        raise UnsafeAuditMetadataError("too many metadata fields")

    cleaned: dict[str, object] = {}
    for key, value in metadata.items():
        if key not in ALLOWED_METADATA_KEYS:
            # 不回显未知键，因为调用方可能误把秘密或正文放进键名。
            raise UnsafeAuditMetadataError("metadata key not allowed")
        if value is not None and not isinstance(value, (str, int, float, bool)):
            raise UnsafeAuditMetadataError(
                f"metadata value must be a scalar: {key}"
            )
        if isinstance(value, str) and len(value) > MAX_METADATA_STRING_LENGTH:
            raise UnsafeAuditMetadataError(f"metadata string too long: {key}")
        cleaned[key] = value
    return cleaned


class AuditService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self,
        *,
        owner_id: str | None,
        actor_type: str,
        action: str,
        entity_type: str,
        entity_id: str | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AuditLog:
        if actor_type not in ACTOR_TYPES:
            raise ValueError("invalid actor_type")
        if actor_type == "USER" and owner_id is None:
            raise ValueError("USER audit events require owner_id")
        if owner_id is not None:
            _validate_identifier(owner_id, field="owner_id", pattern=SAFE_ENTITY_ID_PATTERN)
        _validate_identifier(action, field="action", pattern=SAFE_CODE_PATTERN)
        _validate_identifier(entity_type, field="entity_type", pattern=SAFE_CODE_PATTERN)
        if entity_id is not None:
            _validate_identifier(entity_id, field="entity_id", pattern=SAFE_ENTITY_ID_PATTERN)
        if request_id is not None:
            _validate_identifier(request_id, field="request_id", pattern=SAFE_TRACE_ID_PATTERN)
        if trace_id is not None:
            _validate_identifier(trace_id, field="trace_id", pattern=SAFE_TRACE_ID_PATTERN)

        audit = AuditLog(
            owner_id=owner_id,
            actor_type=actor_type,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=request_id,
            trace_id=trace_id,
            metadata_json=validate_metadata(metadata),
        )
        self.session.add(audit)
        self.session.flush()
        return audit
