# T18 四种风格候选与独立授权 SpecDD

- 日期：2026-12-14
- 状态：实现与离线自测完成，待负责人复核（不是负责人验收）
- 需求：STY-001—004、SEC-001/002/004、OPS-001；UX-P07。
- 范围：仅 MEMORY；白描 `BAIMIAO`、细腻 `XINI`、幽默 `YOUMO`、诗意 `SHIYI` 四种；不做名家风格、自动发布、知识正文改写或真实模型质量承诺。

## 1. 输入与授权

1. 用户从记录/审核页选择一种风格和输入来源：`ORIGINAL`（当前原话及 content_hash/version）或 `ARCHIVE`（当前正式版及 archive version/hash）。默认 ORIGINAL；ARCHIVE 不存在时拒绝。
2. 每次创建独立 `STYLE_REWRITE` Grant，record_ids 仅含当前记录；schema_version=`style-candidate-v1`，预算沿用确定性输出 token 上限。不同风格通过 `input_data.style` 与 prompt_id 区分，不能复用 FACT_EXTRACT Grant。
3. 模型请求只含 record_id/content_hash/record_kind/text、style、source_type、source_version；不含其他记录、全库、人物画像或密钥。调用前再次检查 owner、NORMAL、未删除、原文/档案版本未变化。
4. 同一记录同一风格可有多次历史运行，但未采用候选不能自动覆盖另一份未处理草稿；重新生成前在页面明确提示“旧候选仍未采用，继续将保留历史但只展示最新批次”。首版不删除旧候选。

## 2. 输出结构与业务规则

`StyleRewriteOutput`：schema_version、record_id、input_hash、style、text（1—2000 字符）、uncertainty_note（可空，≤300）。额外字段、错误枚举、hash/record/style 不匹配均 FAILED_FINAL，不保存可采用候选。

`StyleCandidate` 保存 job/item/run 关联、owner、source_type、source_version/hash、style、status=`PENDING/EDITED/ADOPTED/DISCARDED`、原始模型文本、用户编辑文本、prompt 元数据和时间。模型输出不写 SourceRecord.current_text、ReviewDraft 或 CurrentArchive。

- 可以编辑候选后“采用并进入确认”，但不能绕过 T11：仍需用户在正式确认页核对、未知项确认和覆盖确认；采用动作只生成/更新审核草稿并标记候选 ADOPTED，不直接改 CurrentArchive。
- 丢弃只改候选状态，不删原话/正式档案；重复采用同一幂等键返回原结果，同键不同文本拒绝。
- 知识记录 record_kind=KNOWLEDGE 拒绝；人物/知识条目不因风格生成而新增。
- 幽默入口显示“沉重/创伤内容可能不合适，请自行判断”的固定提示；不宣称自动识别沉重内容，也不自动禁用。

## 3. 提示词与审计

四个独立 prompt_id：`memory.style.baimiao`、`memory.style.xini`、`memory.style.youmo`、`memory.style.shiyi`，各 v1、独立 SHA-256 和 changelog，allowed_variables=[]。提示词只负责风格改写与不得新增事实的约束；安全边界仍由 Grant/Workflow/QueryPolicy 等程序保证。

每次 ModelCall 保存 prompt_id/version/sha256；候选和运行保存相同元数据。历史记录不随注册表 active 指针改变。

## 4. 异常、安全与测试

- 跨 owner、已删除、STRICT、KNOWLEDGE、版本变化、错误风格、非授权 action、伪造 hash、无效 JSON、输出超长均不得产生可采用候选或正式档案。
- 四种风格使用同一组合成事实分别测试；覆盖无环境细节/多人/沉重提示/注入文本。假模型仅验证结构、权限和状态，不验证文学质量、事实无新增或用户满意度；E06 真实风格评测仍未执行。
- 测试独立授权、任务元数据、重新生成、编辑/采用/丢弃、幂等、并发版本、删除清理、Web CSRF/owner 和全量回归。

## 5. 真实结果

- `tests/styles` 早期专项 **13 passed**；接入统一 `ActionDispatcher` 并修正测试任务定位后，知识、事实与风格定向组合 **36 passed**。
- 覆盖四种风格、候选不直接写档案、采用只生成/更新审核草稿、无事实候选不能绕过、ARCHIVE 快照、owner/CSRF、删除清理与幂等。
- 新增 `0011_style_candidates`；后续 `alembic check` 发现模型漏声明 `item_id` 索引，已补 `index=True`，最终 check 无新操作。
- 2026-12-15 验收缺口整改：新增独立风格页和日审核页的替换确认；已有不同草稿时未确认 POST 为 409，候选保持 PENDING，独立页和日审核失败页均保留本次文本/版本/幂等上下文，确认后才进入审核草稿。授权预览按本次记录+风格提示旧候选未采用。当前候选按 `record_id + style` 的最新一批（在全部状态中取最新）过滤，旧 PENDING/EDITED 仅在只读历史区保留，不物理删除；不同 style 可同时为最新。`tests/styles tests/days` 当时 **34 passed**，最终全量以 `docs/progress.md` 为准。
- 未验证真实模型文学质量、“不新增事实”的语义可靠性、沉重内容适配或用户满意度；E06 未执行。
- 测试辅助曾盲目执行队列中最早的事实 Job，导致风格用例失败；改为按 record_id 定位唯一风格 Job 并先 `claim_one(job_id)`，多 Job 时显式传 job_id。生产 Worker 默认仍按队列顺序领取。
