from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.model_gateway.base import (
    CallStatus,
    ErrorClass,
    ModelCallMetadata,
)


def fake_metadata(
    context,
    error_class: ErrorClass | None = None,
    *,
    input_tokens: int = 3,
    output_tokens: int = 7,
) -> ModelCallMetadata:
    now = datetime.now(timezone.utc)
    return ModelCallMetadata(
        call_id=f"00000000-0000-4000-8000-{context.attempt_no:012d}",
        trace_id=context.trace_id,
        provider="fake",
        model="fake-model",
        prompt_id="test.synthetic",
        prompt_version="v1",
        prompt_sha256="a" * 64,
        schema_version="synthetic-output-v1",
        status=(
            CallStatus.SUCCEEDED
            if error_class is None
            else CallStatus.UNKNOWN
            if error_class == ErrorClass.UNKNOWN_OUTCOME
            else CallStatus.FAILED
        ),
        error_class=error_class,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost=None,
        currency=None,
        latency_ms=1,
        started_at=now,
        finished_at=now,
    )


class ScriptedHandler:
    """每项每次 attempt 消费一个脚本；异常只使用固定 ErrorClass。"""

    def __init__(self, outcomes: list[object], *, on_call=None) -> None:
        self.outcomes = list(outcomes)
        self.contexts = []
        self.on_call = on_call

    @property
    def call_count(self) -> int:
        return len(self.contexts)

    def __call__(self, context) -> None:
        self.contexts.append(context)
        if self.on_call is not None:
            self.on_call(context)
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is None:
            context.sink(fake_metadata(context))
            return None
        error_class = outcome
        context.sink(fake_metadata(context, error_class))
        from app.jobs.worker import JobHandlerError

        raise JobHandlerError(error_class)
