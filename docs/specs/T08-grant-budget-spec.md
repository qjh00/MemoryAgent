# T08 批次预检、逐次授权与预算闸门 SpecDD

- 日期：2026-12-14
- 状态：**2026-12-14 负责人明确“可以接受”，本轮 Web 授权/预算与简化 UX 人工复核通过**；真实模型质量、完整桌面/真机/读屏/多标签验收不在本次结论内；Q07 参数已批准并补入
- 上游：开发计划 T08；PRD SEC-002/003/004、FACT-004；架构 9.4/9.5、8.3；D31、D32
- 负责人夜间授权：T07 已验收；可连续推进 T08—T23 的开发自测；真实模型/飞书/部署/发布全部禁止。
- Q07 正式参数：每批最多 10 条；单条最多 20,000 字且不自动截断；每次模型调用最多输出 2,000 tokens；含首次在内最多 2 次尝试；单次请求 60 秒；Worker 租约 180 秒；单 Worker；授权 15 分钟；预算耗尽即停。E06 真实模型评测费用天花板为总 20 元、单批 5 元，但供应商、模型 ID、价格/留存政策、样本与外发字段仍须另行批准。

## 1. 范围

实现显式记录集合的服务端预检、单次确认、调用前范围复核和测试预算原子预留。为 T09 提供可消费授权接口，不实现 Worker、任务表、自动重试或真实模型调用。

不做：按日期自动扩大集合、整组一键确认未列出的新记录、正式金额/价格表、真实费用、Q07 正式默认额度、STRICT 内容外发、模型质量验证。

## 2. 动作与资格

| action | 允许记录类型 |
|---|---|
| FACT_EXTRACT | UNCLASSIFIED、MEMORY |
| STYLE_REWRITE | MEMORY |
| KNOWLEDGE_ORGANIZE | KNOWLEDGE |

所有动作均要求：本人记录、`deleted_at IS NULL`、`privacy_level=NORMAL`。STRICT 必须排除；其他 owner/不存在 ID 统一不找到，不向调用方泄露其正文或存在性。重复 ID 去重并保持稳定排序；空集合拒绝；超过策略单批记录数拒绝。

## 3. 输入输出

### 预览

输入：owner、action、显式 `record_ids`、provider/model（由受控配置决定）、`trace_id`。

输出：`grant_id`（PREVIEW）、request fingerprint、可发送快照、排除计数、过期时间。快照只含 `record_id/content_version/content_hash/record_version/record_kind/privacy_level`，不含正文。

### 确认

输入：owner、grant_id、request_fingerprint、form idempotency key。确认前重新读取并核对：

- grant 属于 owner 且为 PREVIEW；未过期；
- action/provider/model 与请求一致；
- 快照中的 ID 集合、content_version、content_hash、整行 version、kind、privacy 完全不变；
- 记录仍未删除、仍符合动作资格、仍为 NORMAL；
- request fingerprint 完全一致；
- 策略仍 active，预算预留成功。

成功后状态 CONFIRMED、写入 confirmed_at 和审计。重复提交同一确认返回同一授权，不再次预留；不同 fingerprint、其他批次、过期或已消费授权不能借用。

### T09 调用前复核

`assert_dispatch_allowed` 只接受 CONFIRMED、未过期、fingerprint 匹配、预算 RESERVED 的授权，并再次执行与确认相同的当前记录检查。它不自动把授权变成 CONSUMED；T09 创建任务时调用 `consume`，防止同一授权启动多个批次。

## 4. 预算

本轮只使用调用次数与输出 Token 技术上限，不设置正式金额：

- `budget_policy` 由显式配置创建并标记 `is_test_only`；没有生产默认策略；
- 限制：单批记录数、单批调用数、累计调用数、单批输出 Token、累计输出 Token；
- `budget_usage` 保存 used/reserved 计数；
- 确认时在同一数据库事务内用条件 UPDATE 原子增加 reserved，任一额度不足返回 `BUDGET_BLOCKED`，授权不变成 CONFIRMED；
- 同一 grant 只能预留一次；CONSUMED/RELEASED 的结算由 T09 接入实际元数据，本轮提供最小 release 接口供取消/失败使用，不虚构实际费用。

## 5. 安全与异常

固定错误码：`GRANT_INVALID_SELECTION`、`GRANT_NOT_FOUND`、`GRANT_SCOPE_CHANGED`、`GRANT_EXPIRED`、`GRANT_STATE_INVALID`、`GRANT_FINGERPRINT_MISMATCH`、`BUDGET_BLOCKED`、`SECURITY_BLOCKED`。异常不回显正文、其他 owner ID、密钥、SQL 或绝对路径。

审计只记录 grant/action/数量/fingerprint 和结果，不记录正文。Web 使用现有会话和 CSRF；旧独立确认接口仍需要显式 form key 以兼容既有表单。主界面自 2026-12-14 起按第 9 节使用 Web 自动生成的内部键和一键组合流程。原页面展示记录 ID、类型、隐私、内容版本、哈希短前缀和排除数量，不展示完整正文；新主页面仅额外显示第 9 节允许的 24 字本机辨认摘要，技术字段默认折叠。

## 6. 验收矩阵

- P01 合法三类动作预览只含允许记录，STRICT/错误类型/已删除/跨 owner 被排除，跨 owner 不可区分不存在；
- P02 空集合、重复/伪造 ID、超单批上限、非法 action 安全失败；
- P03 预览快照无正文，fingerprint 稳定；新记录加入其他批次不改变本批；
- C01 确认时原文变化、正文版本/哈希变化、kind/privacy/version 变化、删除、集合替换均 SCOPE_CHANGED，零预算预留；
- C02 过期、重复 fingerprint、跨 owner、跨 action/model、重复或重放授权行为正确；
- B01 累计调用/输出 Token 不足时 BUDGET_BLOCKED，授权不 CONFIRMED、模型调用 0；
- B02 多线程并发确认不同 grant 不突破累计上限；同一 grant 并发确认只预留一次；
- D01 派发前再次发现 STRICT/原文/集合变化则拒绝；consume 后不可再次启动；
- W01 未登录/无 CSRF 拒绝；合法 Web 预览/确认成功；其他 owner 不可访问；授权快照、审计和隐藏字段无正文/密钥；2026-12-14 起本机摘要展示按第 9 节单独验收；
- R01 迁移可升级/降级，ORM 与迁移无漂移，T01—T07 全量回归不退化。

## 7. 真实结果

- TDD 红灯：首次运行因 `app.grants` 不存在，2 个服务测试模块收集错误；随后实现。
- 测试装配：数据库 fixture 原本只在 `tests/db` 子树生效，T08 显式导入现有 db/identity fixtures，未改变原 fixture。
- 真实缺陷：新表最初直接使用 `DateTime(timezone=True)`，SQLite 读回 naive 时间导致与 UTC 比较失败；改用项目 `UtcDateTime`。
- 迁移漂移：`budget_usage.policy_id` 的唯一约束/普通索引与 ORM 声明不一致，经两次核对后统一为显式 `ix_budget_usage_policy_id` 唯一索引；最终 `alembic check` 无新操作。
- 最终定向：`tests/grants` **22 passed in 7.82s**；新增收件箱勾选后，授权与记录相关组合 **37 passed**。6 线程并发确认 6 个不同 grant，在总调用上限 2 时恰好 2 个 CONFIRMED、4 个 BUDGET_BLOCKED，最终 reserved_calls=2。
- 并发缺陷与修复：追加“同一 grant、不同 form key、两线程同时确认”测试，首次真实结果为两个 CONFIRMED，证明仅靠幂等键和读取状态会重复预留。改为预算预留后执行 `WHERE status=PREVIEW AND fingerprint=...` 条件 UPDATE，只有 rowcount=1 者成功，失败者回滚预算和幂等记录；修复后该用例连续 5 次单独通过。`flush()` 后刷新兼顾同事务测试时间修改和并发等待后的最新状态。
- 迁移：临时新库升级 head=`0005_grant_budget`，`alembic check` 通过；`upgrade → downgrade 0004_feishu → upgrade head` 往返成功，未迁移真实数据库。
- 默认全量：原子确认及 consume 保护后，`pytest tests --ignore=tests/jobs` 为 **454 passed，1 skipped，1 deselected，0 failed in 126.53s**；唯一跳过为 Windows 无创建符号链接权限。含 T09 的全量待 T09 完成后运行。
- 既有测试时间问题：跨午夜后发现 2 个旧测试依赖真实日期，改为注入既有固定时钟；未修改业务日期规则或删除断言。
- Web 增量：收件箱可勾选本页非 STRICT 记录，STRICT 复选框禁用；手工 ID 入口保留。跨 owner 测试遵循系统唯一 owner 绑定，改为“当前 owner 访问其他 owner 的 grant 应 404”，未虚构第二账号登录能力。
- 未做真实模型调用、未产生费用。

**边界**：初始预留按 `grant.record_count` 次调用和 `output_tokens_per_call × record_count` 计算，仅用于“一条记录一次初始模型调用”的工作流；T09 重试必须在发起前追加预留并受剩余额度约束，若未来改为真正的多记录合并调用，必须另立实际调用计划，不能沿用该假设。

### 8. Q07 批准后的实现口径（2026-12-14）

- 常量集中于 `app/analysis_limits.py`：10 条/批、20,000 字、2,000 输出 tokens/调用、最多 2 次尝试、60 秒请求、180 秒租约、15 分钟授权。
- `BudgetService.create_q07_policy` 固化单批上限：10 条；最多 20 次调用；每批最多 40,000 预留输出 tokens；每条初始预留 2,000 tokens，因此 10 条初始确认预留 20,000 tokens。20 次/40,000 是“10 条 × 2 次”的最坏推导值，不是多记录合并调用。
- `max_total_calls` 和 `max_total_output_tokens` 仍须显式提供，不根据 20 元/5 元自动换算。`currency/cost_limit` 未用于真实人民币计费；核实供应商报价前不得声称已有费用闸门。
- `JobService.create` 拒绝 `max_attempts>2`；既有通知 outbox 的独立重试次数不受此限制。
- 默认测试工厂保留小额 `output_tokens_per_call=10`，用于故障注入和旧测试；Q07 专项测试使用正式 2,000 值，不能把旧工厂的 10 误认为 Q07 正式参数。
- 专项证据：`tests/grants/test_q07_limits.py` **4 passed**，覆盖常量一致性、10/11 条边界与 20,000 初始预留、预算不足整批阻断且零预留、超过 2 次尝试被拒；Q07+预算服务组合 **8 passed**。相关 Worker/Fact/Config 组合曾在新测试自身出现夹具和关系读取错误，修正后业务回归通过；最终全量以收尾报告为准。
- 生产环境仍没有隐式真实预算策略；`create_q07_policy` 当前拒绝 `is_test_only=False`，`active_policy` 也仍拒绝非正式测试政策。Q07 批准不等于允许真实模型外发，正式政策只能在供应商、样本、价格/留存和费用执行审批后另行启用。

## 9. 2026-12-14 UX 简化增量（D34）

### 9.1 输入、输出与业务规则

- 负责人明确反馈“跳转多、技术内容复杂、不喜欢米黄＋墨绿”，批准授权流程与全局外观一起整改，选择云白＋雾蓝；同意每条记录仅在授权确认页显示开头约 24 字，供本机辨认。
- 成功授权预览页由 Web 层按当前 `owner_id`、授权快照中的记录 ID、`deleted_at IS NULL` 重新查询摘要；空白折叠后截取 `current_text[:24]`，记录日期一并显示。记录不可读时显示固定说明，不查询或泄露其他 owner 内容。
- 摘要只进入本次成功预览 HTML 模板上下文，**不写入** `ModelGrant.input_snapshot_json`、幂等请求哈希、审计、模型请求或通知。它是当前记录的本机展示，不是新的外发字段；确认和 Worker 派发仍以原快照哈希、版本及隐私复核为准。一键 review 失败后的错误页不再读取/展示当前摘要或日期，避免把预览后变化的新正文、新转为 STRICT 的内容显示在已失效授权页；只保留原快照技术表并引导重新选择。
- 主流程由“预览 → 填确认键 → 授权详情 → 填任务键 → 创建任务”简化为“勾选 → 核对摘要 → 确认并开始整理 → 任务页”。
- `POST /{grant_id}/review` 校验登录、CSRF、owner、fingerprint 和内部键长度。`PREVIEW` 先确认，`CONFIRMED` 可直接继续；同一会话/事务内调用 `JobService.create(max_attempts=2)`，最后只 commit 一次。任一确认、预算或建任务异常均 rollback，不能留下新确认、预算预留或任务的半完成状态。
- Web 使用 `secrets.token_urlsafe(24)` 自动生成 `confirm_key`、`job_key`，不再要求用户理解或手填。自动键只用于数据库幂等/防重放，**不替代** CSRF、登录、会话、owner 校验或范围复核。已有 job 的重放直接返回原任务；旧 `/confirm`、`POST /analysis/jobs` 保留兼容。
- 闲置锁拦截新 `/review` POST 后，只把安全 GET 目标映射到对应授权详情，不自动重放写表单，也不把查询串或内部键带到解锁后的 URL。

### 9.2 验收与真实结果

- 新增/更新测试覆盖：24 字摘要显示且后半段不显示、快照无 `current_text`/正文；一键确认、预算消费、job QUEUED、自动键前缀；重复提交只有一个 job；建任务注入失败整体回滚；范围变化 409 且 PREVIEW/NONE/零 job、变化后的新正文不在错误页出现；无 CSRF 403；旧确认流程和跨 owner 不退化；新旧写路径的闲置锁返回授权详情。
- 首次 TDD 红灯：新增一键测试因 `/review` 不存在而失败，随后实现。范围变化和任务页旧文案断言按新 UX 明确化，未放宽 409、零预算、零任务或 owner/CSRF 断言。追加“变化后新正文不得出现”断言后首次真实失败，证明错误页确实展示了新摘要；改为失败时不查询/展示当前记录并隐藏摘要区后，授权/任务/闲置锁组合 **26 passed**。
- 2026-12-14 定向结果：授权/任务/闲置锁/元数据/错误隐私组合曾达 **32 passed**；追加建任务失败回滚与重放后授权 Web **10 passed**；最终摘要修复后的授权/任务/闲置锁组合 **26 passed**。最终全量为 **659 passed，0 failed，1 skipped，1 deselected，61 warnings in 248.01s**；跳过仍为 Windows 符号链接权限，deselected 为联网飞书官方 SDK 契约组。
- 真实 Chromium 在独立 `feishu-gb-demo.sqlite3` 以约 454×756 视口完成“勾选未分类合成记录 → 24 字摘要 → 一键确认 → `/analysis/jobs/{id}` 排队中”，无手工 `form_key`，技术详情默认关闭，`scrollWidth=439 <= innerWidth=454`，控制台未发现错误。未运行 Worker、未调用真实 Qwen。
- 浏览器首次截图疑似旧主题，核对本地与服务端 CSS SHA-256 前缀一致，确认是浏览器缓存；`base.html` 随后增加静态资源版本查询参数 `v=20261214-ux1`。该问题没有被当成配色验收通过。
- 安全边界不变：15 分钟、10 条/批、STRICT 排除、版本/哈希/类型/隐私/删除复核、原子预算预留、owner 隔离和 CSRF 均保留。自动化与一次窄屏冒烟不等于负责人已接受视觉/交互，也不等于完整桌面、真机、读屏和多标签 UX 已验收。
