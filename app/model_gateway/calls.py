from __future__ import annotations

import json
import time
from collections.abc import Mapping

from app.db.base import new_uuid, utc_now
from app.prompts.contracts import StructuredOutputContract, StructuredOutputError
from app.prompts.loader import render_prompt
from app.prompts.registry import LoadedPrompt, PromptError
from app.model_gateway.base import (
    CallStatus,
    ErrorClass,
    ModelCallMetadata,
    ModelCallMetadataSink,
    ModelGateway,
    ModelGatewayError,
    ModelRequest,
    ModelResponse,
    TRACE_ID_PATTERN,
)

DEFAULT_TRACE_ID = "system"


class ModelCallService:
    def __init__(
        self,
        *,
        gateway: ModelGateway,
        sink: ModelCallMetadataSink | None = None,
    ) -> None:
        self.gateway = gateway
        self.sink = sink

    def call(
        self,
        *,
        prompt: LoadedPrompt,
        variables: Mapping[str, object],
        input_data: dict[str, object],
        contract: StructuredOutputContract,
        trace_id: str = DEFAULT_TRACE_ID,
    ):
        if not TRACE_ID_PATTERN.fullmatch(trace_id):
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        if prompt.schema_version != contract.schema_version:
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        try:
            system_instruction = render_prompt(prompt, variables)
            # 在任何外部请求前确认数据能确定性地序列化；不调用模型。
            json.dumps(input_data, ensure_ascii=False, allow_nan=False)
        except (PromptError, TypeError, ValueError):
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED) from None

        request = ModelRequest(
            provider=self.gateway.provider,
            model=self.gateway.model,
            prompt_id=prompt.prompt_id,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            schema_version=prompt.schema_version,
            system_instruction=system_instruction,
            input_data=input_data,
            trace_id=trace_id,
        )

        started_at = utc_now()
        started_clock = time.monotonic()
        response: ModelResponse | None = None
        error_class: ErrorClass | None = None
        try:
            response = self.gateway.generate(request)
            if response.refusal is not None:
                error_class = ErrorClass.POLICY_REFUSAL
                raise ModelGatewayError(error_class)
            if response.finish_reason in {"length", "content_filter"}:
                error_class = ErrorClass.POLICY_REFUSAL
                raise ModelGatewayError(error_class)
            if response.content is None:
                error_class = ErrorClass.INVALID_OUTPUT
                raise ModelGatewayError(error_class)
            try:
                return contract.parse(response.content)
            except StructuredOutputError:
                error_class = ErrorClass.INVALID_OUTPUT
                raise ModelGatewayError(error_class) from None
        except ModelGatewayError as exc:
            error_class = exc.error_class
            raise
        finally:
            finished_at = utc_now()
            latency_ms = max(0, int((time.monotonic() - started_clock) * 1000))
            if error_class is not None or response is not None:
                status = self._status(error_class)
                metadata = ModelCallMetadata(
                    call_id=new_uuid(),
                    trace_id=trace_id,
                    provider=request.provider,
                    model=request.model,
                    prompt_id=request.prompt_id,
                    prompt_version=request.prompt_version,
                    prompt_sha256=request.prompt_sha256,
                    schema_version=request.schema_version,
                    status=status,
                    error_class=error_class,
                    input_tokens=response.input_tokens if response is not None else None,
                    output_tokens=response.output_tokens if response is not None else None,
                    estimated_cost=None,
                    currency=None,
                    latency_ms=latency_ms,
                    started_at=started_at,
                    finished_at=finished_at,
                )
                if self.sink is not None:
                    self.sink(metadata)

    @staticmethod
    def _status(error_class: ErrorClass | None) -> CallStatus:
        if error_class is None:
            return CallStatus.SUCCEEDED
        if error_class == ErrorClass.UNKNOWN_OUTCOME:
            return CallStatus.UNKNOWN
        return CallStatus.FAILED
