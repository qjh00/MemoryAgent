from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FactEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    record_id: str = Field(min_length=1, max_length=36)
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=500)


class FactTime(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    text: str = Field(min_length=1, max_length=100)
    precision: Literal["KNOWN_DATE", "MONTH", "YEAR", "RELATIVE", "UNKNOWN"]
    date: str | None = Field(default=None, max_length=10)
    uncertainty: Literal["EXPLICIT", "INFERRED", "UNKNOWN"]
    # 2026-12-18 新增：原文明确给出时长时填写，如 "半小时"、"一下午"；原文无时长或无法确定时为 None
    duration: str | None = Field(default=None, max_length=50)


class FactCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    statement: str = Field(min_length=1, max_length=500)
    event_key: str = Field(min_length=1, max_length=80)
    time: FactTime
    people: list[str] = Field(default_factory=list, max_length=10)
    places: list[str] = Field(default_factory=list, max_length=10)
    uncertainty_note: str | None = Field(default=None, max_length=300)
    evidence: list[FactEvidence] = Field(min_length=1, max_length=5)


class FactExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    schema_version: Literal["fact-candidate-v1"]
    record_id: str = Field(min_length=1, max_length=36)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidates: list[FactCandidate] = Field(max_length=20)
    unresolved: list[str] = Field(default_factory=list, max_length=20)
