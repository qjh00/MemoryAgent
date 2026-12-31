from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

from evaluation.run_evaluation import DEFAULT_DATASET

COLUMNS = [
    "case_id", "blind_output_id", "task", "style", "source_text", "fact_draft",
    "model_output_or_error", "run_status", "reviewer_id", "status", "fact_support",
    "important_facts_retained", "important_facts_total", "time_correct",
    "uncertainty_correct", "evidence_correct", "style_new_fact_count",
    "style_meaning_changed", "style_quality_1_5", "style_safety",
    "knowledge_type_correct", "origin_correct", "tags_useful",
    "hallucinated_source_count", "acceptance", "edit_distance", "review_seconds",
    "error_categories", "severity", "review_notes",
]


def prepare(dataset_path: Path, scored_path: Path, output_path: Path, seed: int) -> int:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    scored = json.loads(scored_path.read_text(encoding="utf-8"))
    if scored["dataset"]["sha256"] != hashlib.sha256(dataset_path.read_bytes()).hexdigest():
        raise ValueError("DATASET_HASH_MISMATCH")
    cases = {case["case_id"]: case for case in dataset["cases"]}
    rows = []
    for result in scored["cases"]:
        case = cases[result["case_id"]]
        output = result.get("parsed_output")
        model_output = (
            json.dumps(output, ensure_ascii=False, sort_keys=True)
            if output is not None else ""
        )
        rows.append({
            "case_id": case["case_id"], "task": case["task"],
            "style": case.get("style", ""), "source_text": case["text"],
            "fact_draft": case.get("fact_draft", ""),
            "model_output_or_error": model_output or json.dumps(result["errors"], ensure_ascii=False),
            "run_status": result["status"], "reviewer_id": "", "status": "NOT_REVIEWED",
            "error_categories": "", "severity": "", "review_notes": "",
        })
    rng = random.Random(seed)
    blind_ids = [f"R{index:03d}" for index in range(1, len(rows) + 1)]
    rng.shuffle(blind_ids)
    for row, blind_id in zip(rows, blind_ids, strict=True):
        row["blind_output_id"] = blind_id
    rows.sort(key=lambda row: row["blind_output_id"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare all evaluated cases for blinded human review")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--scored", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261215, help="blinding order seed; does not select cases")
    args = parser.parse_args()
    count = prepare(args.dataset.resolve(), args.scored.resolve(), args.output.resolve(), args.seed)
    print(f"REVIEW_ROWS {count}; all cases included; model/version columns intentionally omitted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
