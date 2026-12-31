from __future__ import annotations

import json
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class StructuredOutputError(RuntimeError):
    """不含供应商原始输出的结构校验错误。"""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"STRUCTURED_OUTPUT_{reason}")


def _reject_constant(_value: str):
    raise ValueError("non-finite JSON number")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


class StructuredOutputContract(Generic[T]):
    def __init__(self, schema_version: str, model: type[T]) -> None:
        if not isinstance(schema_version, str) or not schema_version:
            raise ValueError("schema_version is required")
        if not issubclass(model, BaseModel):
            raise ValueError("model must be a Pydantic BaseModel")
        if model.model_config.get("extra") != "forbid":
            raise ValueError("output model must forbid extra fields")
        if model.model_config.get("strict") is not True:
            raise ValueError("output model must enable strict validation")
        if "schema_version" not in model.model_fields:
            raise ValueError("output model must declare schema_version")
        self.schema_version = schema_version
        self.model = model

    def parse(self, raw: str) -> T:
        try:
            data = json.loads(
                raw,
                parse_constant=_reject_constant,
                object_pairs_hook=_unique_object,
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            raise StructuredOutputError("INVALID_JSON") from None

        if not isinstance(data, dict):
            raise StructuredOutputError("INVALID_JSON")
        if data.get("schema_version") != self.schema_version:
            raise StructuredOutputError("SCHEMA_MISMATCH")
        try:
            return self.model.model_validate(data)
        except ValidationError:
            raise StructuredOutputError("FIELD_INVALID") from None
