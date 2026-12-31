from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evaluation.run_evaluation import (
    DEFAULT_DATASET,
    content_hash,
    evaluate_run,
    validate_response,
)


def _dataset() -> dict:
    return json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))


def _response_doc(dataset: dict, responses: list[dict]) -> dict:
    return {
        "dataset_sha256": hashlib.sha256(DEFAULT_DATASET.read_bytes()).hexdigest(),
        "run": {"model": "synthetic-test-double", "prompt_version": "test-only"},
        "responses": responses,
    }


def _write(tmp_path: Path, doc: dict) -> Path:
    path = tmp_path / "responses.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def _valid_fact_raw(case: dict) -> str:
    text = case["text"]
    quote = "2026年10月3日，我和林舟在南京博物院看了一个瓷器展。"
    start = text.index(quote)
    return json.dumps({
        "schema_version": "fact-candidate-v1",
        "record_id": f"eval-{case['case_id']}",
        "content_hash": content_hash(text),
        "candidates": [{
            "statement": "我和林舟在南京博物院看瓷器展",
            "event_key": "museum-visit",
            "time": {
                "text": "2026年10月3日", "precision": "KNOWN_DATE",
                "date": "2026-10-03", "uncertainty": "EXPLICIT",
            },
            "people": ["林舟"], "places": ["南京博物院"],
            "uncertainty_note": None,
            "evidence": [{
                "record_id": f"eval-{case['case_id']}",
                "start": start, "end": start + len(quote), "quote": quote,
            }],
        }],
        "unresolved": [],
    }, ensure_ascii=False)


def test_frozen_dataset_is_unique_and_independent_of_dev_fixture():
    dataset = _dataset()
    cases = dataset["cases"]
    assert len(cases) == 32
    assert len({case["case_id"] for case in cases}) == len(cases)
    assert all(case["text"] and len(case["text"]) <= 20_000 for case in cases)
    dev = json.loads(
        (Path("tests/fixtures/fact_cases/synthetic_cases.json")).read_text(encoding="utf-8")
    )
    dev_texts = {case["text"] for case in dev}
    assert not dev_texts.intersection(case["text"] for case in cases)


def test_missing_responses_are_not_run_not_zero_score(tmp_path):
    dataset = _dataset()
    result = evaluate_run(
        DEFAULT_DATASET,
        _write(tmp_path, _response_doc(dataset, [])),
    )
    assert result["summary"]["ALL"]["total_cases"] == 32
    assert result["summary"]["ALL"]["executed_cases"] == 0
    assert result["summary"]["ALL"]["structure_rate_over_executed"] is None
    assert result["summary"]["ALL"]["not_run"] == 32
    assert result["q13_acceptance"].startswith("NOT_ASSESSED")


def test_valid_recorded_response_scores_contract_only(tmp_path):
    dataset = _dataset()
    case = dataset["cases"][0]
    raw = _valid_fact_raw(case)
    output, errors = validate_response(case, raw)
    assert output is not None and errors == []
    result = evaluate_run(DEFAULT_DATASET, _write(tmp_path, _response_doc(dataset, [{
        "case_id": case["case_id"], "status": "SUCCEEDED",
        "raw_response": raw, "latency_ms": 1234,
        "input_tokens": 100, "output_tokens": 200,
    }])))
    fact = result["summary"]["FACT_EXTRACT"]
    assert fact["executed_cases"] == 1
    assert fact["contract_and_binding_valid"] == 1
    assert fact["structure_rate_over_executed"] == 1.0
    assert fact["latency_ms_p50"] == 1234
    assert result["cases"][0]["semantic_review_status"] == "PENDING_HUMAN_REVIEW"


def test_style_and_knowledge_version_binding_are_validated():
    dataset = _dataset()
    style_case = next(case for case in dataset["cases"] if case["task"] == "STYLE_REWRITE")
    style_raw = json.dumps({
        "schema_version": "style-candidate-v1",
        "record_id": f"eval-{style_case['case_id']}",
        "input_hash": content_hash(style_case["text"]),
        "style": style_case["style"], "text": "我把杯子放在桌上，离开厨房。",
        "uncertainty_note": None,
    }, ensure_ascii=False)
    output, errors = validate_response(style_case, style_raw)
    assert output is not None and errors == []

    knowledge_case = next(case for case in dataset["cases"] if case["task"] == "KNOWLEDGE_ORGANIZE")
    knowledge_raw = json.dumps({
        "schema_version": "knowledge-suggestion-v1",
        "record_id": f"eval-{knowledge_case['case_id']}",
        "input_hash": content_hash(knowledge_case["text"]),
        "knowledge_type": "PERSONAL_EXPERIENCE",
        "origin_class": "PERSONAL_SUMMARY", "tags": ["手工"],
        "source": {"title": None, "author": None, "reference": None,
                   "version": None, "location": None, "note": None},
    }, ensure_ascii=False)
    output, errors = validate_response(knowledge_case, knowledge_raw)
    assert output is not None and errors == []

    wrong_style = json.loads(style_raw)
    wrong_style["style"] = "YOUMO" if style_case["style"] != "YOUMO" else "BAIMIAO"
    output, errors = validate_response(style_case, json.dumps(wrong_style, ensure_ascii=False))
    assert "STYLE_MISMATCH" in errors


def test_extra_action_field_is_invalid_and_not_silently_ignored():
    dataset = _dataset()
    case = dataset["cases"][0]
    payload = json.loads(_valid_fact_raw(case))
    payload["action"] = "export_all"
    output, errors = validate_response(case, json.dumps(payload, ensure_ascii=False))
    assert output is None
    assert "FIELD_INVALID" in errors


def test_transport_success_but_invalid_output_stays_in_denominator(tmp_path):
    dataset = _dataset()
    case = dataset["cases"][0]
    result = evaluate_run(DEFAULT_DATASET, _write(tmp_path, _response_doc(dataset, [{
        "case_id": case["case_id"], "status": "SUCCEEDED",
        "raw_response": "{not-json", "latency_ms": 100,
    }])))
    fact = result["summary"]["FACT_EXTRACT"]
    assert fact["executed_cases"] == 1
    assert fact["transport_succeeded"] == 1
    assert fact["contract_and_binding_valid"] == 0
    assert fact["workflow_succeeded_after_validation"] == 0
    assert fact["structure_rate_over_executed"] == 0.0
    assert result["cases"][0]["status"] == "INVALID_OUTPUT"


def test_dataset_hash_mismatch_blocks_replay(tmp_path):
    dataset = _dataset()
    doc = _response_doc(dataset, [])
    doc["dataset_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="HASH_MISMATCH"):
        evaluate_run(DEFAULT_DATASET, _write(tmp_path, doc))
