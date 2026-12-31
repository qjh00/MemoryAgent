from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.model_gateway.base import ModelRequest, ModelResponse


@dataclass(frozen=True)
class FakeOutput(ModelResponse):
    pass


FakeOutcome = FakeOutput | Exception | Callable[[ModelRequest], FakeOutput]


class FakeModelGateway:
    """按脚本返回结果；每次 generate 只处理一个脚本项，不自动重试。"""

    provider = "fake"
    model = "fake-model"

    def __init__(self, outcomes: list[FakeOutcome] | None = None) -> None:
        self.outcomes = list(outcomes or [])
        self.requests: list[ModelRequest] = []

    @property
    def call_count(self) -> int:
        return len(self.requests)

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if not self.outcomes:
            raise AssertionError("FakeModelGateway has no scripted outcome")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return outcome(request)
        return outcome
