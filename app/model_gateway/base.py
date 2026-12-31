from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

TRACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$")


class ErrorClass(StrEnum):
    TRANSIENT = "TRANSIENT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    POLICY_REFUSAL = "POLICY_REFUSAL"
    AUTH_ERROR = "AUTH_ERROR"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    REQUEST_REJECTED = "REQUEST_REJECTED"
    BUDGET_BLOCKED = "BUDGET_BLOCKED"
    SECURITY_BLOCKED = "SECURITY_BLOCKED"


class CallStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class ModelGatewayError(RuntimeError):
    def __init__(self, error_class: ErrorClass):
        self.error_class = error_class
        super().__init__(f"MODEL_CALL_{error_class.value}")

    def __repr__(self) -> str:
        return f"ModelGatewayError({self.error_class.value!r})"


@dataclass(frozen=True)
class ModelRequest:
    provider: str
    model: str
    prompt_id: str
    prompt_version: str
    prompt_sha256: str
    schema_version: str
    system_instruction: str = field(repr=False)
    input_data: dict[str, Any] = field(repr=False)
    trace_id: str

    def __repr__(self) -> str:
        return (
            "ModelRequest("
            f"provider={self.provider!r}, model={self.model!r}, "
            f"prompt_id={self.prompt_id!r}, prompt_version={self.prompt_version!r}, "
            "system_instruction=<hidden>, input_data=<hidden>, "
            f"trace_id={self.trace_id!r})"
        )


@dataclass(frozen=True)
class ModelResponse:
    content: str | None = field(repr=False)
    refusal: str | None = field(default=None, repr=False)
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def __post_init__(self) -> None:
        for value in (self.input_tokens, self.output_tokens):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)

    def __repr__(self) -> str:
        return (
            "ModelResponse(content=<hidden>, refusal=<hidden>, "
            f"finish_reason={self.finish_reason!r}, "
            f"input_tokens={self.input_tokens!r}, output_tokens={self.output_tokens!r})"
        )


@dataclass(frozen=True)
class ModelCallMetadata:
    call_id: str
    trace_id: str
    provider: str
    model: str
    prompt_id: str
    prompt_version: str
    prompt_sha256: str
    schema_version: str
    status: CallStatus
    error_class: ErrorClass | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost: Decimal | None
    currency: str | None
    latency_ms: int
    started_at: datetime
    finished_at: datetime


class ModelCallMetadataSink(Protocol):
    def __call__(self, metadata: ModelCallMetadata) -> None: ...


class InMemoryModelCallMetadataSink:
    """仅用于 T07 测试/演示；不持久化，不做预算汇总。"""

    def __init__(self) -> None:
        self._records: list[ModelCallMetadata] = []

    def __call__(self, metadata: ModelCallMetadata) -> None:
        self._records.append(metadata)

    def append(self, metadata: ModelCallMetadata) -> None:
        self._records.append(metadata)

    @property
    def records(self) -> tuple[ModelCallMetadata, ...]:
        return tuple(self._records)


class ModelGateway(Protocol):
    provider: str
    model: str

    def generate(self, request: ModelRequest) -> ModelResponse: ...
