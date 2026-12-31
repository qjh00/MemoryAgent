from __future__ import annotations

import json
import re
from typing import Any

# 这些字段永远不允许进入通知或普通日志；即使改名嵌套也拒绝。
FORBIDDEN_KEY_PARTS = (
    "source_text", "current_text", "draft_text", "archive_text", "prompt_text",
    "system_prompt", "user_prompt", "raw_response", "response_body", "content",
    "record_text", "original_text", "error_message", "exception", "password",
    "api_key", "secret", "access_token", "refresh_token", "csrf_token",
    "session_token", "authorization", "cookie",
)

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{12,}", re.IGNORECASE),
    re.compile(r"(?i)(?:api[_-]?key|password|secret|token)\s*[:=]\s*[^\s,;]{8,}"),
)


class PayloadSecurityError(ValueError):
    def __init__(self, code: str = "PAYLOAD_CONTAINS_SENSITIVE_FIELD"):
        self.code = code
        super().__init__(code)


def _walk(value: Any, prefix: str = ""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield f"{prefix}.{key}" if prefix else str(key), child
            yield from _walk(child, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            yield f"{prefix}[{index}]", child
            yield from _walk(child, f"{prefix}[{index}]")


def assert_safe_metadata_payload(
    payload: dict, *, allowed_top_level: set[str], max_bytes: int = 4096
) -> None:
    """Validate outbound metadata by key allowlist plus conservative leak patterns.

    This is a deterministic guard for known fields/markers, not a claim that all
    possible secrets or natural-language memories can be detected.
    """
    if not isinstance(payload, dict):
        raise PayloadSecurityError("PAYLOAD_NOT_OBJECT")
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > max_bytes:
        raise PayloadSecurityError("PAYLOAD_TOO_LARGE")
    if set(payload) - allowed_top_level:
        raise PayloadSecurityError("PAYLOAD_FIELD_NOT_ALLOWED")
    for key, value in _walk(payload):
        lowered = key.lower()
        if any(part in lowered for part in FORBIDDEN_KEY_PARTS):
            raise PayloadSecurityError("PAYLOAD_CONTAINS_SENSITIVE_FIELD")
        if isinstance(value, str):
            if any(pattern.search(value) for pattern in SECRET_PATTERNS):
                raise PayloadSecurityError("PAYLOAD_CONTAINS_SECRET_PATTERN")
