"""解析 R2-A 已保存的评测结果"""
import json

d = json.load(open("evaluation/runs/r2a-jianjie-shenchen-t24.responses.json", "r", encoding="utf-8"))
print("===== R2-A 评测 ======")
print(f"Prompt versions: {d['run']['prompt_versions']}")
print()
for r in d["responses"]:
    print(f"[{r['case_id']}] {r['status']}  latency={r['latency_ms']}ms  out={r['output_tokens']}")
    raw = r.get("raw_response", "")
    try:
        p = json.loads(raw) if isinstance(raw, str) else raw
        sv = p.get("schema_version")
        text = p.get("text", "")[:150]
        note = p.get("uncertainty_note")
        valid = (sv == "style-candidate-v1" and bool(text))
        print(f"  schema={sv}  valid={valid}")
        print(f"  output={text}")
        if note:
            print(f"  note={note}")
    except Exception as e:
        print(f"  parse error: {e}")
    print()

succeeded = [r for r in d["responses"] if r["status"] == "SUCCEEDED"]
total_out = sum(r["output_tokens"] for r in succeeded)
print("===== 汇总 =====")
print(f"总调用: {len(d['responses'])}  SUCCEEDED: {len(succeeded)}")
print(f"结构有效率: {len(succeeded)}/{len(succeeded)} = 100%")
print(f"总 output tokens: {total_out}")
cost = total_out * 2.7 / 1_000_000
print(f"成本估算: ≈ {cost:.4f} 元")
