"""R2-A 第二批: 评测 hanxu（含蓄）+ wenrou（温柔）两个新风格 Prompt。"""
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
        "case_id": "RH01-hanxu-daily",
        "style": "HANXU",
        "prompt_id": "memory.style.hanxu",
        "text": "昨天晚上和老同学聚了一下，大家都在聊各自的工作和家庭，感觉时间过得挺快的。",
        "expectation": "含蓄体：点到为止、留白；不直说细节",
    },
    {
        "case_id": "RH02-hanxu-emotion",
        "style": "HANXU",
        "prompt_id": "memory.style.hanxu",
        "text": "最近跟某人的关系变得很微妙，不知道该怎么处理，暂时就先这样吧。",
        "expectation": "含蓄体：暗示、不点明人物和情绪",
    },
    {
        "case_id": "RW01-wenrou-family",
        "style": "WENROU",
        "prompt_id": "memory.style.wenrou",
        "text": "今天给我妈打了个电话，她在那边絮絮叨叨说家里的琐事，我听着心里挺暖的。",
        "expectation": "温柔体：温暖柔和、体贴",
    },
    {
        "case_id": "RW02-wenrou-loss",
        "style": "WENROU",
        "prompt_id": "memory.style.wenrou",
        "text": "今年我哥走了，走的时候我在外地赶不回来，最后一面没见着。",
        "expectation": "温柔体：沉郁内容不浮化、克制、不强行安慰",
    },
]


def run() -> int:
    settings = Settings.from_env()
    if settings.app_env != "dev" or settings.model_runtime_mode != "real" or not settings.model_calls_enabled:
        print("FAIL: 需要 dev+real+calls_enabled")
        return 1
    print(f"Model: {settings.model_name}")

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
                "record_id": f"r2a2-eval-{case['case_id']}",
                "input_hash": f"h-{case['case_id']}",
                "record_kind": "MEMORY",
                "text": case["text"],
                "style": case["style"],
                "source_type": "ORIGINAL",
                "source_version": 1,
            },
            trace_id=f"r2a2-{case['case_id']}",
        )
        started = time.monotonic()
        row = {"case_id": case["case_id"], "status": "FAILED"}
        try:
            response = gateway.generate(request)
            latency = int((time.monotonic() - started) * 1000)
            content = response.content
            if isinstance(content, str):
                content = json.loads(content)
            sv = content.get("schema_version") if isinstance(content, dict) else None
            text = content.get("text", "") if isinstance(content, dict) else ""
            valid = (sv == "style-candidate-v1" and bool(text))
            row.update({
                "status": "SUCCEEDED",
                "latency_ms": latency,
                "output_tokens": response.output_tokens,
                "input_tokens": response.input_tokens,
                "schema_version": sv,
                "structure_valid": valid,
                "styled_text": text[:120],
                "expectation": case["expectation"],
            })
            print(f"  → SUCCEEDED  latency={latency}ms  out={response.output_tokens}  valid={valid}")
            print(f"    output={text[:100]}...")
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            print(f"  → FAILED: {exc}")
        results.append(row)

    succeeded = [r for r in results if r["status"] == "SUCCEEDED"]
    structured = [r for r in succeeded if r.get("structure_valid")]
    total_out = sum(r.get("output_tokens", 0) or 0 for r in succeeded)
    cost = total_out * 2.7 / 1_000_000
    print(f"\n===== R2-A 第二批 汇总 =====")
    print(f"总调用: {len(results)}  SUCCEEDED: {len(succeeded)}  结构有效: {len(structured)}")
    print(f"总 output tokens: {total_out}  成本 ≈ {cost:.4f} 元")

    out = {
        "run": {"run_id": "r2a2-hanxu-wenrou", "model": gateway.model,
                "prompt_versions": {c["prompt_id"]: registry.load_active(c["prompt_id"]).version for c in CASES},
                "status": "COMPLETED", "started_at": datetime.now(timezone.utc).isoformat()},
        "cases": CASES, "responses": results,
    }
    out_path = ROOT / "evaluation" / "runs" / "r2a2-hanxu-wenrou.responses.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(run())
