"""R2-A: 评测 jianjie（简洁）+ shenchen（深沉）两个新风格 Prompt。

直接用 BailianGateway + PromptRegistry，不依赖 run_real_evaluation.py 的白名单机制。
4 条合成 case，预算极低（≈0.02 元）。
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.model_gateway.base import ModelRequest
from app.model_gateway.bailian import BailianGateway
from app.prompts.loader import render_prompt
from app.prompts.registry import PromptRegistry

ROOT = Path(__file__).resolve().parent.parent

CASES = [
    {
        "case_id": "RJ01-jianjie-daily",
        "style": "JIANJIE",
        "prompt_id": "memory.style.jianjie",
        "text": "今天中午和林舟在公司楼下的便利店吃了个三明治，火腿的，加了点生菜和番茄，十五块钱，还行。",
        "expectation": "简洁体：简短直接、删除冗余修饰、保留核心信息（人/事/物/价）",
    },
    {
        "case_id": "RJ02-jianjie-emotion",
        "style": "JIANJIE",
        "prompt_id": "memory.style.jianjie",
        "text": "昨天晚上失眠了，翻来覆去到三点才睡着，脑子里一直想那个没写完的报告，还有早上八点要开的会。",
        "expectation": "简洁体：不安扩写、直接陈述事实和感受",
    },
    {
        "case_id": "RS01-shenchen-memory",
        "style": "SHENCHEN",
        "prompt_id": "memory.style.shenchen",
        "text": "上周回老家收拾东西，翻出了高中时候的旧笔记本，封皮已经掉了大半，里面还夹着一张当时写的情书。",
        "expectation": "深沉体：庄重内省、内省收尾但不超过原文 15%、不补写事实",
    },
    {
        "case_id": "RS02-shenchen-loss",
        "style": "SHENCHEN",
        "prompt_id": "memory.style.shenchen",
        "text": "今年清明没回去，给我爸发了条微信，他没回，过了三天才打过来，说最近忙。",
        "expectation": "深沉体：沉郁内容不浮化、内省克制、不强行升华",
    },
]


def run() -> int:
    settings = Settings.from_env()
    if settings.app_env != "dev" or settings.model_runtime_mode != "real" or not settings.model_calls_enabled:
        print("FAIL: 需要 MEMORY_AGENT_APP_ENV=dev, MODEL_RUNTIME_MODE=real, CALLS_ENABLED=true")
        return 1
    print(f"Model: {settings.model_name}")
    print(f"Gateway timeout: {getattr(settings, 'model_timeout_seconds', 'default')}s")

    gateway = BailianGateway(settings)
    registry = PromptRegistry()

    results = []
    for i, case in enumerate(CASES):
        print(f"\n[{i+1}/{len(CASES)}] {case['case_id']} ({case['style']})...", flush=True)
        prompt = registry.load_active(case["prompt_id"])
        request = ModelRequest(
            provider=gateway.provider,
            model=gateway.model,
            prompt_id=prompt.prompt_id,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            schema_version=prompt.schema_version,
            system_instruction=render_prompt(prompt, {}),
            input_data={
                "record_id": f"r2a-eval-{case['case_id']}",
                "input_hash": f"h-{case['case_id']}",
                "record_kind": "MEMORY",
                "text": case["text"],
                "style": case["style"],
                "source_type": "ORIGINAL",
                "source_version": 1,
            },
            trace_id=f"r2a-{case['case_id']}",
        )
        started = time.monotonic()
        row = {"case_id": case["case_id"], "status": "FAILED"}
        try:
            response = gateway.generate(request)
            latency = int((time.monotonic() - started) * 1000)
            row.update({
                "status": "SUCCEEDED",
                "latency_ms": latency,
                "output_tokens": response.output_tokens,
                "input_tokens": response.input_tokens,
                "finish_reason": response.finish_reason,
                "raw_response": response.content,
            })
            # 结构校验：schema_version + 必须字段
            parsed = response.content
            if isinstance(parsed, str):
                try:
                    parsed = json.loads(parsed)
                except (json.JSONDecodeError, TypeError):
                    parsed = None
            if parsed and isinstance(parsed, dict):
                sv = parsed.get("schema_version")
                has_text = parsed.get("text") is not None
                row["schema_version"] = sv
                row["has_styled_text"] = has_text
                row["structure_valid"] = (sv == "style-candidate-v1" and has_text)
                row["styled_text"] = parsed.get("text", "")[:120]
            print(f"  → {row['status']}  latency={latency}ms  tokens_out={response.output_tokens}")
            print(f"    schema_version={row.get('schema_version')}  structure_valid={row.get('structure_valid')}")
            if row.get("styled_text"):
                print(f"    styled_text={row['styled_text']}...")
        except Exception as exc:
            latency = int((time.monotonic() - started) * 1000)
            row.update({"latency_ms": latency, "error": f"{type(exc).__name__}: {exc}"})
            print(f"  → FAILED after {latency}ms: {exc}")
        results.append(row)

    # 汇总
    out = {
        "schema_version": "r2a-style-eval-v1",
        "run": {
            "run_id": "r2a-jianjie-shenchen-t24",
            "model": gateway.model,
            "prompt_versions": {
                "memory.style.jianjie": registry.load_active("memory.style.jianjie").version,
                "memory.style.shenchen": registry.load_active("memory.style.shenchen").version,
            },
            "started_at": datetime.now(timezone.utc).isoformat(),
            "status": "COMPLETED",
        },
        "cases": CASES,
        "responses": results,
    }
    out_path = ROOT / "evaluation" / "runs" / "r2a-jianjie-shenchen-t24.responses.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 简易统计
    succeeded = [r for r in results if r["status"] == "SUCCEEDED"]
    structured = [r for r in succeeded if r.get("structure_valid")]
    total_tokens = sum(r.get("output_tokens", 0) or 0 for r in succeeded)
    print(f"\n===== R2-A 评测汇总 =====")
    print(f"总调用: {len(results)}  SUCCEEDED: {len(succeeded)}  结构有效: {len(structured)}")
    print(f"总 output tokens: {total_tokens}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
