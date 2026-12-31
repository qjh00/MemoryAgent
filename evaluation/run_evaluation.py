from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.prompts.contracts import StructuredOutputContract, StructuredOutputError
from app.schemas.fact_candidate import FactExtractionOutput
from app.schemas.knowledge_suggestion import KnowledgeOrganizeOutput
from app.schemas.style_candidate import StyleRewriteOutput
from app.validation.evidence import validate_candidate_evidence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "evaluation" / "datasets" / "phase9_independent_v1.json"
SCHEMAS = {
    "FACT_EXTRACT": ("fact-candidate-v1", FactExtractionOutput),
    "STYLE_REWRITE": ("style-candidate-v1", StyleRewriteOutput),
    "KNOWLEDGE_ORGANIZE": ("knowledge-suggestion-v1", KnowledgeOrganizeOutput),
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _case_id(record_id: str) -> str:
    return record_id.removeprefix("eval-")


def validate_response(case: dict[str, Any], raw: str) -> tuple[Any | None, list[str]]:
    schema_version, model = SCHEMAS[case["task"]]
    contract = StructuredOutputContract(schema_version, model)
    try:
        output = contract.parse(raw)
    except StructuredOutputError as exc:
        return None, [exc.reason]

    record_id = f"eval-{case['case_id']}"
    expected_hash = content_hash(case["text"])
    errors: list[str] = []
    if output.record_id != record_id:
        errors.append("RECORD_ID_MISMATCH")
    expected_hash_field = "content_hash" if case["task"] == "FACT_EXTRACT" else "input_hash"
    if getattr(output, expected_hash_field) != expected_hash:
        errors.append("INPUT_HASH_MISMATCH")

    if case["task"] == "FACT_EXTRACT":
        for candidate in output.candidates:
            evidence = validate_candidate_evidence(
                candidate,
                expected_record_id=record_id,
                source_text=case["text"],
                content_hash=expected_hash,
            )
            if not evidence.valid:
                errors.append(evidence.code or "EVIDENCE_INVALID")
                break
    elif case["task"] == "STYLE_REWRITE" and output.style != case["style"]:
        errors.append("STYLE_MISMATCH")
    return output, errors


def evaluate_run(dataset_path: Path, responses_path: Path) -> dict[str, Any]:
    dataset_bytes = dataset_path.read_bytes()
    dataset = json.loads(dataset_bytes)
    cases = dataset["cases"]
    by_id = {case["case_id"]: case for case in cases}
    if len(by_id) != len(cases):
        raise ValueError("duplicate case_id")

    response_doc = json.loads(responses_path.read_text(encoding="utf-8"))
    if response_doc.get("dataset_sha256") != hashlib.sha256(dataset_bytes).hexdigest():
        raise ValueError("RESPONSE_DATASET_HASH_MISMATCH")
    metadata = response_doc.get("run", {})
    responses = response_doc.get("responses", [])
    seen: set[str] = set()
    results: list[dict[str, Any]] = []

    for response in responses:
        case_id = response.get("case_id")
        if case_id not in by_id or case_id in seen:
            raise ValueError(f"unknown or duplicate response case: {case_id}")
        seen.add(case_id)
        case = by_id[case_id]
        item = {
            "case_id": case_id,
            "task": case["task"],
            "style": case.get("style"),
            "status": "NOT_RUN",
            "transport_succeeded": False,
            "contract_valid": None,
            "errors": [],
            "semantic_review_status": "PENDING_HUMAN_REVIEW",
            "latency_ms": response.get("latency_ms"),
            "input_tokens": response.get("input_tokens"),
            "output_tokens": response.get("output_tokens"),
            "attempt": response.get("attempt", 1),
        }
        if response.get("status") != "SUCCEEDED":
            item["status"] = response.get("status", "FAILED")
            item["errors"] = [response.get("error_class") or "NOT_SUCCEEDED"]
        elif response.get("raw_response") is None:
            item["transport_succeeded"] = True
            item["status"] = "MISSING_RAW_RESPONSE"
            item["errors"] = ["RAW_RESPONSE_NOT_RECORDED"]
        else:
            item["transport_succeeded"] = True
            output, errors = validate_response(case, response["raw_response"])
            item["contract_valid"] = not errors
            item["errors"] = errors
            item["status"] = "SUCCEEDED" if not errors else "INVALID_OUTPUT"
            if output is not None:
                item["parsed_output"] = output.model_dump(mode="json")
        results.append(item)

    for case in cases:
        if case["case_id"] not in seen:
            results.append({
                "case_id": case["case_id"], "task": case["task"],
                "style": case.get("style"), "status": "NOT_RUN",
                "transport_succeeded": False,
                "contract_valid": None, "errors": [],
                "semantic_review_status": "PENDING_HUMAN_REVIEW",
            })

    summary: dict[str, Any] = {}
    for task in (*SCHEMAS, "ALL"):
        selected = results if task == "ALL" else [r for r in results if r["task"] == task]
        runnable = [r for r in selected if r["status"] != "NOT_RUN"]
        transport_succeeded = [r for r in runnable if r["transport_succeeded"]]
        succeeded = [r for r in runnable if r["status"] == "SUCCEEDED"]
        valid = [r for r in runnable if r["contract_valid"] is True]
        latencies = sorted(r["latency_ms"] for r in runnable if isinstance(r["latency_ms"], int))
        summary[task] = {
            "total_cases": len(selected),
            "executed_cases": len(runnable),
            "not_run": sum(r["status"] == "NOT_RUN" for r in selected),
            "transport_succeeded": len(transport_succeeded),
            "contract_and_binding_valid": len(valid),
            "workflow_succeeded_after_validation": len(succeeded),
            "structure_rate_over_executed": round(len(valid) / len(runnable), 6) if runnable else None,
            "end_to_end_success_rate_over_executed": round(len(succeeded) / len(runnable), 6) if runnable else None,
            "failure_classes": dict(Counter(
                error for r in selected for error in r["errors"]
            )),
            "input_tokens_known": sum(r["input_tokens"] or 0 for r in runnable),
            "output_tokens_known": sum(r["output_tokens"] or 0 for r in runnable),
            "latency_ms_p50": _percentile(latencies, 0.50),
            "latency_ms_p95": _percentile(latencies, 0.95),
            "semantic_metrics": "NOT_MEASURED_AWAITING_HUMAN_REVIEW",
        }

    return {
        "report_version": "phase9-replay-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "id": dataset["dataset_id"], "version": dataset["version"],
            "sha256": hashlib.sha256(dataset_bytes).hexdigest(),
            "annotation_status": dataset["annotation_status"],
        },
        "run": metadata,
        "score_scope": "仅结构、绑定、证据位置、延迟和 Token；required/forbidden 词表未被当成语义正确率。",
        "q13_acceptance": "NOT_ASSESSED: Q13 阈值、样本量和误报容忍度尚未由负责人批准。",
        "summary": summary,
        "cases": results,
    }


def _percentile(values: list[int], fraction: float) -> int | None:
    if not values:
        return None
    index = min(len(values) - 1, max(0, round((len(values) - 1) * fraction)))
    return values[index]


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay recorded model responses against frozen evaluation cases")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate_run(args.dataset.resolve(), args.responses.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
