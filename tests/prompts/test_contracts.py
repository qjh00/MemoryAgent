from __future__ import annotations

import pytest
from pydantic import BaseModel, ConfigDict

from app.prompts.contracts import (
    StructuredOutputContract,
    StructuredOutputError,
)


class SyntheticResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str
    answer: str
    confidence: int


@pytest.fixture
def contract() -> StructuredOutputContract[SyntheticResult]:
    return StructuredOutputContract("synthetic-output-v1", SyntheticResult)


def test_valid_json_is_parsed_strictly(
    contract: StructuredOutputContract[SyntheticResult],
) -> None:
    result = contract.parse(
        '{"schema_version":"synthetic-output-v1","answer":"ok","confidence":2}'
    )
    assert result.answer == "ok"
    assert result.confidence == 2


@pytest.mark.parametrize(
    "raw,reason",
    [
        ("not json", "INVALID_JSON"),
        ("[]", "INVALID_JSON"),
        ('{"schema_version":"other-v1","answer":"ok","confidence":2}', "SCHEMA_MISMATCH"),
        ('{"schema_version":"synthetic-output-v1","answer":"ok"}', "FIELD_INVALID"),
        (
            '{"schema_version":"synthetic-output-v1","answer":"ok",'
            '"confidence":2,"extra":"SENSITIVE_RAW_VALUE"}',
            "FIELD_INVALID",
        ),
        ('{"schema_version":"synthetic-output-v1","answer":12,"confidence":2}', "FIELD_INVALID"),
        ('{"schema_version":"synthetic-output-v1","answer":"ok","confidence":true}', "FIELD_INVALID"),
        (
            '{"schema_version":"synthetic-output-v1","schema_version":"other-v1",'
            '"answer":"ok","confidence":2}',
            "INVALID_JSON",
        ),
        ('{"schema_version":"synthetic-output-v1","answer":"ok","confidence":NaN}', "INVALID_JSON"),
    ],
)
def test_invalid_outputs_have_fixed_safe_errors(
    contract: StructuredOutputContract[SyntheticResult], raw: str, reason: str
) -> None:
    with pytest.raises(StructuredOutputError) as caught:
        contract.parse(raw)
    assert caught.value.reason == reason
    assert "SENSITIVE_RAW_VALUE" not in str(caught.value)
    assert raw not in str(caught.value)


def test_contract_requires_strict_extra_forbid_and_schema_field() -> None:
    class Lenient(BaseModel):
        schema_version: str
        answer: str

    with pytest.raises(ValueError):
        StructuredOutputContract("synthetic-output-v1", Lenient)

    class NoSchema(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        answer: str

    with pytest.raises(ValueError):
        StructuredOutputContract("synthetic-output-v1", NoSchema)

    class NotStrict(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        answer: str

    with pytest.raises(ValueError):
        StructuredOutputContract("synthetic-output-v1", NotStrict)
