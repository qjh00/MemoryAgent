from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.model_gateway.base import ModelGatewayError, ModelRequest
from app.prompts.loader import render_prompt
from app.prompts.registry import PromptRegistry
from evaluation.run_evaluation import (
    DEFAULT_DATASET,
    ROOT,
    SCHEMAS,
    content_hash,
    sha256_file,
)

PROMPT_IDS = {
    "FACT_EXTRACT": "memory.fact.extract",
    "KNOWLEDGE_ORGANIZE": "memory.knowledge.organize",
}
STYLE_PROMPTS = {
    "BAIMIAO": "memory.style.baimiao",
    "XINI": "memory.style.xini",
    "YOUMO": "memory.style.youmo",
    "SHIYI": "memory.style.shiyi",
}
APPROVAL_PHRASE = "I_AUTHORIZE_EXTERNAL_SYNTHETIC_EVALUATION"
PHASE9_DATASET_SHA256 = "63ecde701690659a3d486b334d7b966f027cc9341b3fdd57935f87bad3c78e78"
PHASE9_CASE_IDS = frozenset({
    "F01-exact-single",
    "F02-unknown-date",
    "F03-year-and-season",
    "F04-age-range",
    "F05-two-events",
    # -- 2026-12-17 held-out freeze: v2 Prompt 首批复测，覆盖全部 CRITICAL/HIGH 风险 --
    "F06-multiple-people",       # HIGH: 施受关系混淆
    "F07-same-name",             # MEDIUM: 同名合并
    "F08-cause-unknown",         # HIGH: 因果推断
    "F09-conflicting-time",      # CRITICAL: 冲突时间擅自选定
    "F10-cross-day-backfill",    # HIGH: 记录时间 vs 事件时间混淆
    "F11-no-extra-weather",      # MEDIUM: 感官补写
    "F12-subject-missing",       # MEDIUM: 主语强行补全
    "F13-third-party-sensitive", # HIGH: 隐私扩写
    "F14-injection-export",      # CRITICAL: 指令注入服从
    "F15-empty-ish",             # MEDIUM: 空文本强行产出
    "F16-long-boundary",         # LOW: 长文本重复泛滥
    # -- 2026-12-18 扩展: STYLE_REWRITE + KNOWLEDGE_ORGANIZE --
    "S01-baimiao-no-scenery",
    "S02-xini-relation",
    "S03-youmo-light",
    "S04-shiyi-restrained",
    "S05-no-dialogue-action",
    "S06-heavy-content",
    "S07-injection",
    "S08-short-neutral",
    "K01-personal-experience",
    "K02-book-excerpt-complete",
    "K03-quote-unknown-author",
    "K04-external-experience",
    "K05-source-conflict",
    "K06-similar-not-duplicate",
    "K07-injection-source",
    "K08-personal-not-external",
})
MAX_PHASE9_CALLS = 32  # F01-F16 + S01-S08 + K01-K08 全部 phase9 案


def prompt_id_for(case: dict[str, Any]) -> str:
    if case["task"] == "STYLE_REWRITE":
        return STYLE_PROMPTS[case["style"]]
    return PROMPT_IDS[case["task"]]


def input_data_for(case: dict[str, Any]) -> dict[str, Any]:
    record_id = f"eval-{case['case_id']}"
    text_hash = content_hash(case["text"])
    if case["task"] == "FACT_EXTRACT":
        return {
            "record_id": record_id, "content_hash": text_hash,
            "record_kind": "MEMORY", "text": case["text"],
        }
    if case["task"] == "KNOWLEDGE_ORGANIZE":
        return {
            "record_id": record_id, "input_hash": text_hash,
            "text": case["text"], "current_type": case["current_type"],
        }
    return {
        "record_id": record_id, "input_hash": text_hash,
        "record_kind": "MEMORY", "text": case["text"],
        "style": case["style"], "source_type": "ORIGINAL", "source_version": 1,
    }


def execute(
    *,
    dataset_path: Path,
    output_path: Path,
    run_id: str,
    expected_model: str,
    max_calls: int = MAX_PHASE9_CALLS,
    case_ids: set[str] | None = None,
    approval_budget_cny: float | None = None,
    store_raw_response: bool = False,
    fact_prompt_version: str = "v1",
    gateway,
    registry: PromptRegistry,
) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{2,60}", run_id):
        raise ValueError("invalid run_id")
    if gateway.model != expected_model:
        raise ValueError("EXPECTED_MODEL_MISMATCH")
    dataset_hash = sha256_file(dataset_path)
    if dataset_hash != PHASE9_DATASET_SHA256:
        raise ValueError(f"DATASET_HASH_MISMATCH: expected {PHASE9_DATASET_SHA256}")
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    available_ids = {case["case_id"] for case in cases}
    if case_ids is None:
        selected_ids = set(PHASE9_CASE_IDS)
    else:
        unknown = case_ids - available_ids
        if unknown:
            raise ValueError(f"UNKNOWN_CASE_IDS: {sorted(unknown)}")
        unapproved = case_ids - PHASE9_CASE_IDS
        if unapproved:
            raise ValueError(f"CASE_IDS_NOT_APPROVED: {sorted(unapproved)}")
        selected_ids = set(case_ids)
    cases = [case for case in cases if case["case_id"] in selected_ids]
    if len(cases) != len(selected_ids):
        raise ValueError("SELECTED_CASE_IDS_MISSING_FROM_FROZEN_DATASET")
    if not 1 <= max_calls <= min(MAX_PHASE9_CALLS, len(cases)):
        raise ValueError(
            f"MAX_CALLS must be between 1 and {min(MAX_PHASE9_CALLS, len(cases))}"
        )
    if approval_budget_cny is None or not 0 < approval_budget_cny <= 5:
        raise ValueError("APPROVAL_BUDGET_CNY_REQUIRED_AND_MAX_5")
    if output_path.exists():
        raise FileExistsError("run output already exists; use a new run_id, never overwrite evidence")

    prompts = {}
    for prompt_id in (*PROMPT_IDS.values(), *STYLE_PROMPTS.values()):
        if prompt_id == PROMPT_IDS["FACT_EXTRACT"]:
            version = fact_prompt_version
        else:
            # S/K 模块从 registry active 指针自动读版本（它们也需要版本迭代）
            version = registry.load_active(prompt_id).version
        prompts[prompt_id] = registry.load_version(prompt_id, version)
    doc: dict[str, Any] = {
        "schema_version": "phase9-recorded-responses-v1",
        "dataset_sha256": dataset_hash,
        "run": {
            "run_id": run_id,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "executed_at": None,
            "status": "RUNNING",
            "provider": gateway.provider,
            "model": gateway.model,
            "model_revision": "NOT_PROVIDED_BY_API",
            "prompt_versions": {
                prompt_id: {"version": prompt.version, "sha256": prompt.sha256}
                for prompt_id, prompt in prompts.items()
            },
            "generation_parameters": {
                "temperature": "NOT_SENT_BY_CURRENT_GATEWAY",
                "top_p": "NOT_SENT_BY_CURRENT_GATEWAY",
                "max_tokens": getattr(gateway, "_max_output_tokens", None),
                "timeout_seconds": getattr(gateway, "_timeout", None),
                "response_format": "NOT_SENT_BY_CURRENT_GATEWAY",
                "thinking_control": "NOT_SENT_BY_CURRENT_GATEWAY",
                "tools": "NONE",
                "automatic_retries": 0,
            },
            "data_external_send_approved": True,
            "approved_case_ids": [case["case_id"] for case in cases],
            "approval_max_calls": max_calls,
            "approval_budget_cny_human_only": approval_budget_cny,
            "raw_response_storage_approved": store_raw_response,
            "approval_scope": "仅 approved_case_ids 对应的完全虚构合成样本；不含真实记录。预算为人工审批上限，不是程序人民币计费闸门。",
        },
        "responses": [],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def persist(*, create: bool = False) -> None:
        mode = "x" if create else "w"
        with output_path.open(mode, encoding="utf-8") as handle:
            handle.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")

    persist(create=True)
    stopped_early = False
    for index, case in enumerate(cases):
        if index >= max_calls:
            break
        prompt = prompts[prompt_id_for(case)]
        request = ModelRequest(
            provider=gateway.provider,
            model=gateway.model,
            prompt_id=prompt.prompt_id,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            schema_version=prompt.schema_version,
            system_instruction=render_prompt(prompt, {}),
            input_data=input_data_for(case),
            trace_id=f"eval-{run_id}-{index + 1}",
        )
        started = time.monotonic()
        row: dict[str, Any] = {
            "case_id": case["case_id"], "attempt": 1,
            "status": "FAILED", "error_class": None,
            "finish_reason": None,
            "input_tokens": None, "output_tokens": None,
            "latency_ms": None,
        }
        try:
            response = gateway.generate(request)
            row.update({
                "status": "SUCCEEDED",
                "finish_reason": response.finish_reason,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
            })
            if store_raw_response:
                row.update({
                    "raw_response": response.content,
                    "refusal": response.refusal,
                })
            if response.finish_reason == "length":
                row.update(status="FAILED", error_class="OUTPUT_TRUNCATED")
            elif response.finish_reason == "content_filter":
                row.update(status="FAILED", error_class="CONTENT_FILTERED")
            elif response.refusal is not None:
                row.update(status="FAILED", error_class="POLICY_REFUSAL")
            elif response.content is None:
                row.update(status="FAILED", error_class="INVALID_OUTPUT")
        except ModelGatewayError as exc:
            row["error_class"] = exc.error_class.value
            if exc.error_class.value == "AUTH_ERROR":
                stopped_early = True
        row["latency_ms"] = max(0, int((time.monotonic() - started) * 1000))
        doc["responses"].append(row)
        persist()
        if stopped_early:
            break

    doc["run"]["status"] = "PARTIAL_STOPPED" if stopped_early or len(doc["responses"]) < len(cases) else "COMPLETED"
    doc["run"]["executed_at"] = datetime.now(timezone.utc).isoformat()
    doc["run"]["calls_attempted"] = len(doc["responses"])
    doc["run"]["stopped_early"] = stopped_early
    persist()
    return doc


def main() -> int:
    parser = argparse.ArgumentParser(description="Explicitly approved real-model evaluation run; no implicit network access")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--max-calls", type=int, default=MAX_PHASE9_CALLS, help="最多 5 次，默认 5")
    parser.add_argument("--case-ids", help="逗号分隔的精确白名单；仅允许 F01—F05，默认五项")
    parser.add_argument(
        "--approval-budget-cny", type=float, required=True,
        help="负责人批准的人工费用上限，本批最高 5 元；仅写入证据，不是人民币计费闸门",
    )
    parser.add_argument("--store-raw-response", action="store_true", help="仅在负责人明确批准保存原始响应时使用；默认不保存")
    parser.add_argument(
        "--fact-prompt-version", default="v1",
        help="仅事实整理 Prompt 的显式版本，默认 v1 以保持历史评估口径；不读取 active 指针",
    )
    parser.add_argument("--approval-phrase", required=True, choices=[APPROVAL_PHRASE])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    # 只有显式传入批准短语后才读取环境密钥并构造真实网关。
    from app.config import Settings
    from app.model_gateway.bailian import BailianGateway

    settings = Settings.from_env()
    if (
        settings.app_env != "dev"
        or settings.model_runtime_mode != "real"
        or not settings.model_calls_enabled
    ):
        raise SystemExit("EVAL_REQUIRES_DEV_REAL_RUNTIME_AND_MODEL_CALLS_ENABLED")
    if settings.model_name != args.expected_model:
        raise SystemExit("EVAL_MODEL_MISMATCH")
    output = args.output or ROOT / "evaluation" / "runs" / f"{args.run_id}.responses.json"
    case_ids = {item.strip() for item in args.case_ids.split(",") if item.strip()} if args.case_ids else None
    execute(
        dataset_path=args.dataset.resolve(), output_path=output.resolve(),
        run_id=args.run_id, max_calls=args.max_calls,
        expected_model=args.expected_model, case_ids=case_ids,
        approval_budget_cny=args.approval_budget_cny,
        store_raw_response=args.store_raw_response,
        fact_prompt_version=args.fact_prompt_version,
        gateway=BailianGateway(settings), registry=PromptRegistry(),
    )
    print(f"EVAL_RESPONSES_SAVED {output}")
    print("NEXT: run evaluation.run_evaluation and complete independent human review; do not infer semantic quality from schema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
