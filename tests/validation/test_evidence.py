from __future__ import annotations

import json

import pytest

from app.schemas.fact_candidate import FactCandidate
from app.validation.evidence import validate_candidate_evidence
from tests.workflows.test_fact import extraction_json


def candidate(text: str, record_id: str = "r1", **changes):
    data = json.loads(extraction_json(record_id, text))["candidates"][0]
    data.update(changes)
    return FactCandidate.model_validate(data)


def test_unicode_code_point_offsets_cover_chinese_and_emoji():
    text = "昨天😊和小甲在西湖边散步。"
    parsed = candidate(text)
    result = validate_candidate_evidence(
        parsed, expected_record_id="r1", source_text=text, content_hash="a" * 64
    )
    assert result.valid
    assert len(text.encode("utf-8")) > len(text)


def test_utf8_byte_offsets_are_not_silently_accepted():
    text = "昨天和小甲在西湖边散步。"
    byte_end = len(text.encode("utf-8"))
    parsed = candidate(text)
    data = parsed.model_dump()
    data["evidence"][0]["end"] = byte_end
    parsed = FactCandidate.model_validate(data)
    result = validate_candidate_evidence(
        parsed, expected_record_id="r1", source_text=text, content_hash="a" * 64
    )
    assert not result.valid
    assert result.code in {"EVIDENCE_OFFSET_OUT_OF_RANGE", "EVIDENCE_QUOTE_MISMATCH"}


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ({"record_id": "other"}, "EVIDENCE_RECORD_OUT_OF_SCOPE"),
        ({"start": 4, "end": 2}, "EVIDENCE_OFFSET_OUT_OF_RANGE"),
        ({"start": 0, "end": 999}, "EVIDENCE_OFFSET_OUT_OF_RANGE"),
        ({"quote": "原文没有的天气"}, "EVIDENCE_QUOTE_MISMATCH"),
    ],
)
def test_invalid_evidence_is_rejected(mutation, code):
    text = "昨天和小甲在西湖边散步。"
    parsed = candidate(text)
    evidence = parsed.evidence[0].model_dump()
    evidence.update(mutation)
    data = parsed.model_dump()
    data["evidence"] = [evidence]
    parsed = FactCandidate.model_validate(data)
    result = validate_candidate_evidence(
        parsed, expected_record_id="r1", source_text=text, content_hash="a" * 64
    )
    assert result.code == code


def test_unknown_time_cannot_carry_a_fabricated_date():
    text = "记不清哪天，和小甲见过面。"
    parsed = candidate(text)
    time = parsed.time.model_dump()
    time.update(precision="UNKNOWN", uncertainty="UNKNOWN", date="2026-12-13")
    data = parsed.model_dump()
    data["time"] = time
    parsed = FactCandidate.model_validate(data)
    result = validate_candidate_evidence(
        parsed, expected_record_id="r1", source_text=text, content_hash="a" * 64
    )
    assert result.code == "UNKNOWN_TIME_HAS_DATE"
