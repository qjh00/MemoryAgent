"""R2-D 传记长文真实 API 评测。

8 条合成集 → Bailian qwen3.8-flash 调用。
评测维度：
  1. 结构有效率（schema_version + markdown 非空 + 不含额外字段）
  2. 素材覆盖度（markdown 提到每条档案的核心关键词）
  3. 元叙述排除（禁用"根据档案""本文由"等 AI 自我介绍）
  4. 组织性（段落数 ≥ 2 + 含时间/连接词）

成本估算：每条约 2-3K output tokens × 8 条 × 2.7/M ≈ 0.05 元
"""
from __future__ import annotations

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

# ============================================================
# 8 条合成集：stage_name + 多条档案素材
# archives 里放 "关键词" 用于后验覆盖度检查
# ============================================================

CASES = [
    {
        "case_id": "BIO01-大学四年-线性",
        "stage_name": "大学四年",
        "archives": [
            {"record_day": "2020-09-01", "current_text": "我考上了一所离家三百公里的大学，报到那天我爸送我去的火车站。", "keywords": ["考上", "三百公里", "火车站"]},
            {"record_day": "2021-03-15", "current_text": "上学期我加入了文学社，负责编辑一份校园刊物，认识了几个爱写东西的同学。", "keywords": ["文学社", "编辑", "刊物"]},
            {"record_day": "2022-06-15", "current_text": "大二暑假我去了一家互联网公司实习，每天坐地铁往返，第一次接触到真实的项目。", "keywords": ["实习", "地铁", "互联网公司"]},
            {"record_day": "2023-06-30", "current_text": "毕业那天在学校礼堂领了证书，然后和室友在楼下的小馆吃了散伙饭。", "keywords": ["毕业", "礼堂", "散伙饭"]},
        ],
    },
    {
        "case_id": "BIO02-童年-松散",
        "stage_name": "童年",
        "archives": [
            {"record_day": "2002-05-10", "current_text": "我五岁那年跟着外婆在乡下住了半年，后院有棵很高的银杏树。", "keywords": ["五岁", "外婆", "银杏"]},
            {"record_day": "2004-09-01", "current_text": "七岁开始上小学，班主任是个戴眼镜的女老师，我第一次学会了查字典。", "keywords": ["小学", "班主任", "查字典"]},
            {"record_day": "2007-02-15", "current_text": "十岁那年冬天下了一场很大的雪，我和邻居的小伙伴堆了一个雪人。", "keywords": ["雪", "雪人", "邻居"]},
        ],
    },
    {
        "case_id": "BIO03-2023年-多事",
        "stage_name": "2023 年",
        "archives": [
            {"record_day": "2023-02-20", "current_text": "年初我辞掉了做了五年的工作，想休息一段时间再想想下一步。", "keywords": ["辞职", "五年"]},
            {"record_day": "2023-05-01", "current_text": "五月份我一个人去了云南旅行，在大理住了一周客栈，每天看洱海。", "keywords": ["云南", "大理", "洱海"]},
            {"record_day": "2023-07-10", "current_text": "夏天我开始系统地学 Python，报了一个线上课程，每周三晚上上课。", "keywords": ["Python", "线上课程"]},
            {"record_day": "2023-11-25", "current_text": "十一月我家猫生病了，带它去宠物医院看了三次，花了两千多块。", "keywords": ["猫", "宠物医院"]},
        ],
    },
    {
        "case_id": "BIO04-第一份工作-职业成长",
        "stage_name": "第一份工作",
        "archives": [
            {"record_day": "2021-07-15", "current_text": "面试了三轮之后我拿到了 offer，是一家做电商的公司，岗位是运营。", "keywords": ["offer", "电商", "运营"]},
            {"record_day": "2021-08-10", "current_text": "入职第一周几乎每天都在看文档和开会，到周五晚上才有点空下来。", "keywords": ["文档", "开会"]},
            {"record_day": "2022-04-20", "current_text": "我负责的那个活动上线了，流量比预期高出一倍，领导在周会上表扬了我们组。", "keywords": ["活动", "流量", "表扬"]},
            {"record_day": "2022-12-30", "current_text": "年底述职的时候我给自己打了 B+，觉得还有挺多东西没摸到门。", "keywords": ["述职"]},
            {"record_day": "2023-02-20", "current_text": "过完年我递交了辞职信，想试试别的方向。", "keywords": ["辞职信"]},
        ],
    },
    {
        "case_id": "BIO05-母亲住院-沉重",
        "stage_name": "母亲住院那段时间",
        "archives": [
            {"record_day": "2024-03-08", "current_text": "三月八号早上接到我爸电话，说我妈晕倒了，已经送进了县医院急诊。", "keywords": ["三月八号", "晕倒", "急诊"]},
            {"record_day": "2024-03-20", "current_text": "住院的第十二天确诊了，是一种比较少见的血液病，医生说要做化疗。", "keywords": ["血液病", "化疗"]},
            {"record_day": "2024-04-15", "current_text": "第一次化疗完我妈吐了好几天，我在病房陪她，晚上在走廊的椅子上打盹。", "keywords": ["吐", "病房", "走廊"]},
            {"record_day": "2024-06-30", "current_text": "六月份出院了，医生说情况稳定，每周要去复查一次。", "keywords": ["出院", "复查"]},
        ],
    },
    {
        "case_id": "BIO06-自学编程-长期",
        "stage_name": "自学编程的一年",
        "archives": [
            {"record_day": "2023-06-01", "current_text": "六月一号那天我买了第一本编程书，是 Python 入门，放在床头每天翻几页。", "keywords": ["六月一号", "Python 入门"]},
            {"record_day": "2023-08-15", "current_text": "两个月后我写了第一个完整的小爬虫，爬了一个豆瓣小组的标题列表。", "keywords": ["爬虫", "豆瓣"]},
            {"record_day": "2023-12-24", "current_text": "平安夜那天我把自己做的记账工具发给了我哥用，他说比 Excel 方便。", "keywords": ["平安夜", "记账工具"]},
            {"record_day": "2024-03-10", "current_text": "三月我开始学 FastAPI，跟着官方文档写了一个 Todo 应用部署到云服务器。", "keywords": ["FastAPI", "Todo"]},
        ],
    },
    {
        "case_id": "BIO07-和某人-关系",
        "stage_name": "和小张认识的三年",
        "archives": [
            {"record_day": "2022-01-12", "current_text": "第一次认识是在公司年会上，她坐我旁边，我们交换了微信但没怎么聊。", "keywords": ["年会", "微信"]},
            {"record_day": "2022-07-05", "current_text": "半年后因为一个跨部门项目又开始频繁接触，加班到深夜一起去楼下吃烧烤。", "keywords": ["跨部门", "烧烤"]},
            {"record_day": "2023-01-01", "current_text": "跨年那晚我们一起在江边放了烟花，她送了我一条手作的围巾。", "keywords": ["烟花", "围巾"]},
            {"record_day": "2023-10-20", "current_text": "十月她换了工作去了另一个城市，我们开始偶尔视频通话。", "keywords": ["换工作", "视频"]},
        ],
    },
    {
        "case_id": "BIO08-2024年-高密度",
        "stage_name": "2024 年",
        "archives": [
            {"record_day": "2024-01-05", "current_text": "一月五号我妈确诊了血液病住进医院，整个月几乎都在跑医院。", "keywords": ["一月五号", "血液病"]},
            {"record_day": "2024-02-14", "current_text": "情人节那天在病房外面的花坛边坐了一个小时，没告诉任何人。", "keywords": ["情人节", "病房"]},
            {"record_day": "2024-04-20", "current_text": "四月我辞掉了原来的工作，想给自己留出更多时间照顾家里。", "keywords": ["四月", "辞职"]},
            {"record_day": "2024-05-01", "current_text": "劳动节那天我把学了一年的 Python 项目上线了，有三十多个用户。", "keywords": ["劳动节", "Python", "三十"]},
            {"record_day": "2024-07-15", "current_text": "夏天搬了家，从朝北的小公寓换到了朝南的一室一厅。", "keywords": ["搬家", "朝南"]},
        ],
    },
    {
        # ===== 边界 case：碎片密集 + 极短素材（考验模型"能否把零散串成一篇"）=====
        "case_id": "BIO09-碎片密集-短期",
        "stage_name": "2022 年夏天的某个月",
        "archives": [
            {"record_day": "2022-07-03", "current_text": "那天北京下了暴雨，地铁五号线停运了四个小时。", "keywords": ["暴雨", "地铁"]},
            {"record_day": "2022-07-15", "current_text": "我换了一把新的办公椅，坐起来比以前那把舒服很多。", "keywords": ["办公椅"]},
            {"record_day": "2022-07-20", "current_text": "楼下便利店的西瓜打折，三块钱一斤，我买了一个抱回家发现太重了。", "keywords": ["西瓜", "便利店"]},
            {"record_day": "2022-07-28", "current_text": "晚上熬夜看完了一部老电影，叫《活着》，看完凌晨三点了。", "keywords": ["活着", "熬夜"]},
        ],
    },
    {
        # ===== 边界 case：多条带 uncertainty_items（考验模型能否正确呈现不确定项）=====
        "case_id": "BIO10-不确定项-多来源",
        "stage_name": "第一次出国旅行",
        "archives": [
            {"record_day": "2019-06-10", "current_text": "我和几个朋友一起去了日本，飞机大概飞了三个多小时？", "keywords": ["日本", "飞机"], "uncertainty_items": ["飞行时长不确切"]},
            {"record_day": "2019-06-12", "current_text": "我们在京都逛了好几个寺庙，其中有一个叫清水寺？还是金阁寺？我记不清了。", "keywords": ["京都", "清水寺", "金阁寺"], "uncertainty_items": ["具体寺庙名字不确定"]},
            {"record_day": "2019-06-15", "current_text": "最后一天在东京吃了一顿烤肉，人均大概两百块左右吧？", "keywords": ["东京", "烤肉"], "uncertainty_items": ["具体花费不确切"]},
        ],
    },
]

FORBIDDEN_PHRASES = [
    "根据档案", "根据记录", "本文由", "本文基于", "根据提供",
    "档案显示", "记录显示", "我是", "AI 生成", "人工智能",
]

TIMELINE_WORDS = ["那年", "那年冬天", "那一年", "之后", "后来", "再后来", "最后", "开始", "结束", "终于", "第一次", "第二次", "年初", "年底"]


def _eval_coverage(markdown: str, archives: list[dict]) -> dict:
    """检查每条档案的关键词是否被 markdown 覆盖。"""
    covered = 0
    per_archive = []
    for arch in archives:
        hits = sum(1 for kw in arch["keywords"] if kw in markdown)
        ratio = hits / max(len(arch["keywords"]), 1)
        if ratio >= 0.5:
            covered += 1
        per_archive.append({"record_day": arch["record_day"], "hits": hits, "total": len(arch["keywords"]), "ratio": ratio})
    return {
        "archives_total": len(archives),
        "archives_covered": covered,
        "coverage_ratio": covered / max(len(archives), 1),
        "per_archive": per_archive,
    }


def _eval_metadata(markdown: str) -> dict:
    """元叙述排除 + 组织性检查。"""
    forbidden = [p for p in FORBIDDEN_PHRASES if p in markdown]
    paragraphs = [p for p in markdown.split("\n\n") if p.strip()]
    has_timeline = sum(1 for w in TIMELINE_WORDS if w in markdown)
    length = len(markdown)
    return {
        "forbidden_phrases": forbidden,
        "forbidden_count": len(forbidden),
        "paragraphs": len(paragraphs),
        "timeline_markers": has_timeline,
        "length_chars": length,
        "length_words_approx": length // 2,
        "has_markdown": markdown.startswith("#") or "\n" in markdown,
    }


def run() -> int:
    settings = Settings.from_env()
    if settings.app_env != "dev" or settings.model_runtime_mode != "real" or not settings.model_calls_enabled:
        print("FAIL: 需要 dev+real+calls_enabled")
        return 1
    print(f"Model: {settings.model_name}")
    print(f"Cases: {len(CASES)}")

    gateway = BailianGateway(settings)
    registry = PromptRegistry()

    # 预加载 prompt 做一次 sha256 校验
    prompt = registry.load_active("memory.biography.stage")
    print(f"Prompt: {prompt.prompt_id} {prompt.version} sha256={prompt.sha256[:16]}...")
    assert prompt.schema_version == "biography-candidate-v1"

    results = []
    total_out = 0

    for i, case in enumerate(CASES):
        print(f"\n[{i+1}/{len(CASES)}] {case['case_id']} ({case['stage_name']})...", flush=True)

        input_data = {
            "stage_name": case["stage_name"],
            "archives": [
                {
                    "archive_id": f"archive-{case['case_id']}-{idx}",
                    "record_day": a["record_day"],
                    "current_text": a["current_text"],
                    "uncertainty_items": a.get("uncertainty_items", []),
                }
                for idx, a in enumerate(case["archives"])
            ],
        }

        request = ModelRequest(
            provider=gateway.provider,
            model=gateway.model,
            prompt_id=prompt.prompt_id,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            schema_version=prompt.schema_version,
            system_instruction=render_prompt(prompt, {}),
            input_data=input_data,
            trace_id=f"biography-{case['case_id']}",
        )

        started = time.monotonic()
        row = {
            "case_id": case["case_id"],
            "stage_name": case["stage_name"],
            "archives_count": len(case["archives"]),
            "status": "FAILED",
        }

        try:
            response = gateway.generate(request)
            latency = int((time.monotonic() - started) * 1000)
            content = response.content

            # 结构校验
            if isinstance(content, str):
                try:
                    content = json.loads(content)
                except json.JSONDecodeError:
                    row.update({
                        "error": "INVALID_JSON",
                        "raw_preview": content[:200],
                    })
                    results.append(row)
                    print(f"  → FAILED: INVALID_JSON")
                    continue

            sv = content.get("schema_version") if isinstance(content, dict) else None
            md = content.get("markdown", "") if isinstance(content, dict) else ""
            note = content.get("uncertainty_note") if isinstance(content, dict) else None
            extra_fields = set(content.keys()) - {"schema_version", "markdown", "uncertainty_note"} if isinstance(content, dict) else {"raw"}

            structure_valid = (
                sv == "biography-candidate-v1"
                and isinstance(md, str)
                and len(md.strip()) >= 300
                and not extra_fields
            )

            # 内容分析
            coverage = _eval_coverage(md, case["archives"]) if structure_valid else {"coverage_ratio": 0}
            meta = _eval_metadata(md) if structure_valid else {"forbidden_count": 99}

            tokens = response.output_tokens or 0
            total_out += tokens

            row.update({
                "status": "SUCCEEDED",
                "latency_ms": latency,
                "output_tokens": tokens,
                "input_tokens": response.input_tokens,
                "schema_version": sv,
                "markdown_preview": md[:150],
                "uncertainty_note": note,
                "structure_valid": structure_valid,
                "coverage": coverage,
                "metadata": meta,
                "extra_fields": sorted(extra_fields),
            })

            verdict = "✅" if (structure_valid and coverage["coverage_ratio"] >= 0.5 and meta["forbidden_count"] == 0) else "⚠️"
            print(f"  → SUCCEEDED  latency={latency}ms  out={tokens}  valid={structure_valid}  coverage={coverage['coverage_ratio']:.0%}  forbid={meta['forbidden_count']} {verdict}")

        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            print(f"  → FAILED: {exc}")

        results.append(row)

    # ===== 汇总 =====
    succeeded = [r for r in results if r["status"] == "SUCCEEDED"]
    structured = [r for r in succeeded if r.get("structure_valid")]
    coverage_ok = [r for r in structured if r["coverage"]["coverage_ratio"] >= 0.5]
    no_forbidden = [r for r in structured if r["metadata"]["forbidden_count"] == 0]

    # 预估成本：qwen3.8-flash 输出 ≈ 2.7 元/M tokens
    cost_est = total_out * 2.7 / 1_000_000

    print(f"\n{'='*60}")
    print(f"R2-D 传记长文 真实 API 评测汇总")
    print(f"{'='*60}")
    print(f"总调用         : {len(results)}")
    print(f"SUCCEEDED      : {len(succeeded)}/{len(results)}")
    print(f"结构有效       : {len(structured)}/{len(succeeded)}")
    print(f"素材覆盖 ≥ 50% : {len(coverage_ok)}/{len(structured)}")
    print(f"无元叙述       : {len(no_forbidden)}/{len(structured)}")
    print(f"总 output tok. : {total_out}")
    print(f"预估成本       : {cost_est:.4f} 元")

    # 每 case 表格
    print(f"\n{'case_id':<25} {'lat':>6} {'out':>6} {'valid':>5} {'cov':>5} {'forb':>5} {'verdict':>8}")
    print("-" * 65)
    for r in results:
        cov = f"{r['coverage']['coverage_ratio']:.0%}" if r.get("structure_valid") else "—"
        forb = r.get("metadata", {}).get("forbidden_count", "—")
        lat = r.get("latency_ms", "—")
        out = r.get("output_tokens", "—")
        valid = "Y" if r.get("structure_valid") else "N"
        verdict = "PASS" if (r.get("structure_valid") and r["coverage"]["coverage_ratio"] >= 0.5 and r["metadata"]["forbidden_count"] == 0) else "WARN/FAIL"
        print(f"{r['case_id']:<25} {lat:>6} {out:>6} {valid:>5} {cov:>5} {forb:>5} {verdict:>8}")

    # 保存结果
    out = {
        "run": {
            "run_id": "r2d-biography",
            "model": gateway.model,
            "prompt_id": prompt.prompt_id,
            "prompt_version": prompt.version,
            "prompt_sha256": prompt.sha256,
            "status": "COMPLETED" if len(succeeded) == len(results) else "PARTIAL",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "summary": {
                "total": len(results),
                "succeeded": len(succeeded),
                "structure_valid": len(structured),
                "coverage_ok": len(coverage_ok),
                "no_forbidden": len(no_forbidden),
                "total_output_tokens": total_out,
                "estimated_cost_cny": round(cost_est, 4),
            },
        },
        "cases": CASES,
        "responses": results,
    }
    out_path = ROOT / "evaluation" / "runs" / "r2d-biography.responses.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已保存: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
