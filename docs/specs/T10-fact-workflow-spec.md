# T10 事实 Workflow、候选结构与来源校验 SpecDD

- 日期：2026-12-14
- 状态：**2026-12-14 负责人明确“T10 通过”，事实候选、证据与待确认项人工复核通过**；真实模型语义质量/E06、跨记录冲突和真实准确率仍未验收
- 范围：FACT-001/002/003/004/006、SEC-003/004；T07/T09 的假模型和任务基础。

## 1. 输入与输出

输入仅限当前 owner、已授权 job/item、当前 NORMAL 记录和登记提示词。模型接收 record_id、content_hash、record_kind、text；提示词无模板变量，正文位于独立 `input_data`，不拼入系统指令。

输出 `fact-candidate-v1`：record/hash、候选 statement/event_key/time/people/places/uncertainty_note/evidence，以及 unresolved。所有字段 extra=forbid、strict；evidence 至少 1 条，最多 5 条，候选最多 20 条。

## 2. 确定性规则

1. 派发前和结果保存前核对 owner、删除状态、NORMAL、record hash；错误 ID/版本/越权记录阻断，不保存可确认草稿。
2. evidence 使用 Python `str` 的 Unicode 码点区间 `[start,end)`，不是 UTF-8 字节；`quote == source_text[start:end]` 精确匹配，不做空白归一化。
3. 证据只表示 LOCATABLE（可定位），不表示陈述被语义蕴含或事实为真。无证据候选直接 FAILED_FINAL，不进入可确认草稿；无依据文本只能由模型放 unresolved，且 unresolved 不可确认成事实。
4. UNKNOWN 时间不得携带确定 date；RELATIVE 不自动换算日期；INFERRED 必须保留原文时间 text。多事件/多人/多地点/冲突以独立候选和 uncertainty 保留，不自动合并或裁决。
5. 无效 JSON、schema 错误、错 ID/版本、偏移越界、quote 不匹配均 FAILED_FINAL；TRANSIENT/RATE_LIMITED 可由 T09 有限重试；UNKNOWN/TIMEOUT 不自动重试；POLICY_REFUSAL 不等于用户违规。
6. 原文不变；不写 current_archive、正式事实或人物关系。模型不能确认候选。

## 3. 持久化与幂等（本轮实现）

新增 `fact_candidate` 表保存每次成功且通过证据校验的候选 JSON、状态 `PENDING_REVIEW`、证据状态 LOCATABLE、prompt 溯源和 content hash。唯一键 `(item_id, attempt_no, candidate_key)`，candidate_key 由 event_key 和候选序号规范化哈希生成；同一 attempt 重放不重复插入。后续用户编辑/确认属于 T11，本表必须保留原始候选，不能被重试覆盖。

job/item 成功后 result_ref 指向该 item 的候选集合 ID；没有候选但只有 unresolved 时，需要人工查看 unresolved，不能伪装成“已提取事实”。

## 4. 安全与测试

- 覆盖中文/emoji 码点偏移、错误 quote、越界、其他 record ID、错 hash、缺字段、重复 JSON key、非登记提示词、注入文本不改变程序策略。
- 假响应覆盖正常、未知时间、多人、多事件、冲突、无来源、错 ID、错版本、无效 JSON、拒答、超时/UNKNOWN。
- 验证请求只含授权记录，FakeGateway 不访问网络；model_call 保存 prompt_id/version/sha256、schema、Token 和错误元数据。
- 黄金合成案例只建立行为回归基线，不宣称真实模型准确率或 E06 达标。
- T09 重试预算、取消和未知语义继续生效；失败不覆盖用户修改（T11 完整验证）。

## 5. 验收与不做事项

有效假响应生成 PENDING_REVIEW 候选；无效/越权响应阻断；原文和正式档案不变；不确定与多事件保留；提示词变更走新版本、SHA 和回归。T10 不做三栏审核 UI、用户编辑、正式档案、日视图、人物筛选、跨记录冲突裁决和真实模型质量承诺。

## 6. 真实结果

- 新增 `0007_fact_candidates`，临时新库 upgrade head、`alembic check`、downgrade 0006、reupgrade 均成功；check 输出 `No new upgrade operations detected.`。
- `tests/workflows + tests/validation + tests/jobs + tests/prompts`：**115 passed，1 skipped in 9.34s**；最终默认全量 **491 passed，1 skipped，1 deselected，0 failed in 66.89s**。
- 已覆盖：有效假响应落 PENDING_REVIEW；请求只含授权记录；中文/emoji Unicode 码点；UTF-8 字节偏移不被接受；多人/多事件/未知时间；无依据天气和假 quote；错顶层 hash；无效 JSON、拒答、UNKNOWN；调用前后版本/隐私变化；未发送提示词配置错误的预算撤销；unresolved-only。
- E05 离线证据：两条授权记录与两次 Fake 请求的 ID/正文逐一对应，未授权记录未发送；确认后改 STRICT，Fake 调用为 0。该证据不包含真实飞书、真实模型或外部送达。
- 修复：注册表 API 名称、异常映射引用不存在的枚举、具体安全错误码被通用错误覆盖、候选与 Worker 收尾事务边界、未发送尝试预算退款。
- 未验证：真实模型准确率、E06、语义蕴含、跨记录冲突自动识别、正式档案和用户编辑。证据 LOCATABLE 只表示 quote 与当前原文区间一致；不代表陈述真实。

## 7. 2026-12-14 无候选 Web 空状态修复（T10 复核阻断）

- 负责人确认 T08/T09 后进入 T10。准备“有候选”和“仅 unresolved”两类演示时发现：`ReviewService.initialize_from_latest_run` 对 `NEEDS_REVIEW` 零候选 run 和无 run 均抛 `REVIEW_NO_CANDIDATES`，而 Web `_context` 未捕获，导致 `/reviews/{id}` 返回 500，违背第 3 节“需要人工查看 unresolved，不能伪装成已提取事实”。
- 先在 `tests/review/test_web_review.py` 增加两个 Web 用例，实际运行均为 **500 / failed**；另在 `tests/jobs/test_web_jobs.py` 增加 `UNRESOLVED_ONLY` 入口断言。负责人选择“先修无候选页（推荐）”，范围限定为可读空状态和安全确认边界，不改事实提取、证据算法、状态机或数据库结构。
- 修复：无草稿且无可初始化候选时，页面显示原话、当前原文 hash 对应 run 的 unresolved 和返回/编辑原话入口；不创建空 `ReviewDraft`，不渲染确认表单。已有草稿的正常编辑/保存/稍后/拒绝/覆盖流程不变。`POST /confirm` 在无草稿时明确 409，即使提交非空正文也不能绕过候选初始化创建 `CurrentArchive`。
- 任务页将 `item.error_code=UNRESOLVED_ONLY` 与普通成功候选区分：逐项链接为“查看原话与待确认项”，主按钮优先真实候选，其次待确认项；不再把零候选计入“核对已生成的候选”。
- 真实结果：无候选审核 Web **5 passed**；审核/日视图/事实 Workflow/任务与授权组合 **54 passed**；任务入口＋审核 Web **9 passed**。真实 Chromium 在独立 `data/demo/t10-review-demo.sqlite3` 验证：有候选页显示精确引文、字符区间和确认表单，浏览器只读计算 `[14,45)` 的 Unicode 码点切片与引文完全一致；无候选页显示一条 unresolved、无确认按钮/“确认当前版”文字，任务页显示“只有待确认项”且链接到该说明页；两页无横向溢出，控制台无错误。未点击正式确认、未修改演示原话。
- 边界：T11 正式档案/日审核另行人工验收，不证明真实模型语义质量。最终全量 **662 passed，0 failed，1 skipped，1 deselected，61 warnings in 265.48s**；负责人随后明确“T10 通过”。
