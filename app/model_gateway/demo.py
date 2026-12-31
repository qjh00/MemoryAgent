"""Deterministic local responses for the isolated synthetic demo.

This is not an AI model and performs no inference.  Only exact demo sentences
receive a candidate; every other record receives an empty candidate list so the
user can test the human review path without fabricated facts.
"""

from __future__ import annotations

import json

from app.model_gateway.base import (
    ErrorClass,
    ModelGatewayError,
    ModelRequest,
    ModelResponse,
)

DEMO_RECORD_PREFIX = "演示记录（非真实个人数据）："


class DemoFactGateway:
    # 与网页现有 fake 授权范围保持一致；它只用于本地合成演示，不是外部供应商。
    provider = "fake"
    model = "fake-model"

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def generate(self, request: ModelRequest) -> ModelResponse:
        if request.schema_version != "fact-candidate-v1":
            raise ModelGatewayError(ErrorClass.REQUEST_REJECTED)
        self.requests.append(request)
        record = request.input_data
        text = record["text"]
        candidates = []
        if text.startswith(DEMO_RECORD_PREFIX):
            quote = text.removeprefix(DEMO_RECORD_PREFIX)
            candidates.append({
                "statement": quote,
                "event_key": "demo-event",
                "time": {
                    "text": "2026-12-14",
                    "precision": "KNOWN_DATE",
                    "date": "2026-12-14",
                    "uncertainty": "EXPLICIT",
                },
                "people": ["小林"],
                "places": ["合成城市"],
                "uncertainty_note": "仅为本地演示候选，不代表真实事件。",
                "evidence": [{
                    "record_id": record["record_id"],
                    "start": len(DEMO_RECORD_PREFIX),
                    "end": len(text),
                    "quote": quote[:500],
                }],
            })
        output = {
            "schema_version": "fact-candidate-v1",
            "record_id": record["record_id"],
            "content_hash": record["content_hash"],
            "candidates": candidates,
            "unresolved": [] if candidates else ["演示网关不推断此文本，请人工核对或手动整理。"],
        }
        return ModelResponse(
            content=json.dumps(output, ensure_ascii=False),
            input_tokens=0,
            output_tokens=0,
            finish_reason="stop",
        )
