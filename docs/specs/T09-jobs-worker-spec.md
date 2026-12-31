# T09 持久化任务、单 Worker、重试与结果未知 SpecDD

- 日期：2026-12-14
- 状态：核心执行与离线测试已完成；2026-12-14 增加一键建任务和中文简化任务页，**负责人已明确“可以接受”，本轮人工复核通过**；真实 Worker 外部模型调用、完整桌面/真机/读屏/多标签验收不在本次结论内
- 上游：开发计划 T09；PRD ORG-003/004/005、OPS-001—004、NFR-001/002；架构 7.3/7.4/8.3；D31
- 数据边界：仅合成记录、假模型/故障注入和临时数据库；无真实模型、飞书、部署或费用。

## 1. 范围与不做事项

建立 `analysis_job`、`analysis_item`、`model_call`、`notification_outbox`，以及单 Worker 的领取、租约、逐项执行、有限重试、取消、部分成功、未知结果和无正文通知基础。

本轮不实现事实/风格/知识 Workflow、提示词正文、草稿表、正式档案、自动定时调度、真实模型、分布式队列、多 Worker 并发消费、费用价格表和通知外部渠道。测试使用显式合成 ItemHandler；生产入口在 T10 接入具体 Workflow。

Q07 单批参数已于 2026-12-14 批准：`max_attempts` 由调用方显式给出且只能为 1—2（含首次），默认 Web 表单为 2；SingleWorker/CLI 租约为 180 秒，单次模型请求 60 秒，单 Worker 顺序执行。累计预算和告警周期仍须显式配置；不自动启动 Worker，也不进行后台定时模型调用。

## 2. 创建与幂等

输入：当前 owner、已 CONFIRMED 且未过期的 grant、显式 `max_attempts`、`form_key`、`trace_id`。

- `grant_id` 唯一：同一授权最多一个 job；同一 form key 和请求哈希重放返回同一 job；同键不同请求拒绝。
- 创建时再次调用 GrantService 的范围检查；item 来自授权快照，保存 `source_record_id/input_content_version`，不复制正文。
- job 初始 QUEUED，item 初始 QUEUED；保存动作、模型、schema 和快照引用。
- 创建 job 不代表已经调用模型，不自动消费 grant。

## 3. 状态与转换

job 使用：`QUEUED/RUNNING/NEEDS_REVIEW/PARTIAL_SUCCESS/FAILED_RETRYABLE/FAILED_FINAL/UNKNOWN_OUTCOME/CANCEL_REQUESTED/CANCELLED/BUDGET_BLOCKED/SECURITY_BLOCKED/SUCCEEDED`。

item 使用：`QUEUED/RUNNING/SUCCEEDED/FAILED_RETRYABLE/FAILED_FINAL/UNKNOWN_OUTCOME/CANCELLED/BUDGET_BLOCKED/SECURITY_BLOCKED`。

- 全部 item 成功：job `SUCCEEDED`。这只表示 T09 执行器成功；T10 接入候选后，如需人工核对再使用 `NEEDS_REVIEW`。
- 成功与失败/未知同时存在：job `PARTIAL_SUCCESS`，逐项展示。
- 全部为明确可重试失败且尚未达上限：job `FAILED_RETRYABLE`，item 可在以后显式 `retry_due` 时由同一 Worker 继续。
- 达到上限、无效输出、拒绝、鉴权或请求明确拒绝：`FAILED_FINAL`，不自动重试。
- 任一 UNKNOWN_OUTCOME：对应 item/job 不得自动重试；其余未开始 item 停止，job 为 UNKNOWN_OUTCOME；如已有成功项则同时保留部分成功计数。
- 授权范围变化、跨 owner、STRICT：`SECURITY_BLOCKED`，停止新调用。
- 预算不足：`BUDGET_BLOCKED`，停止新调用。

## 4. 租约与崩溃恢复

- Worker 有稳定 `worker_id`；领取 job 时用条件 UPDATE 将 QUEUED 或到期的 FAILED_RETRYABLE 变为 RUNNING，并写入 `lease_owner/lease_expires_at`。
- `(item_id, attempt_no)` 唯一；每次尝试先持久化递增 attempt，再调用外部模型。
- 正常执行期间逐项续租；只有租约持有者能提交运行结果。
- 启动/周期性恢复只处理 `lease_expires_at < now` 的 RUNNING job：一律转 `UNKNOWN_OUTCOME`、`unknown_outcome=true`、error_code=`LEASE_EXPIRED_OUTCOME_UNKNOWN`，不重新执行其中任何 RUNNING attempt。未开始 item 保持未执行并取消，避免同一批次继续扩大未知范围。
- 已成功 item 不删除、不重复执行；T10 的草稿写入仍须以 job/item/attempt 幂等为键。
- 本次只做单进程、单 Worker 和线程竞争探针，不宣称多实例高可用或完整 E02。

## 5. 重试与预算

- `TRANSIENT` 可重试；`INVALID_OUTPUT/POLICY_REFUSAL/AUTH_ERROR/REQUEST_REJECTED/SECURITY_BLOCKED` 不自动重试；`UNKNOWN_OUTCOME` 禁止自动重试。
- 每次重试发起前通过 BudgetService 原子追加 1 次调用和策略规定的单次输出 Token 预留；不足则 BUDGET_BLOCKED，不调用。
- 已经发出的尝试无论成功、明确失败或未知，都把对应初始/追加预留转为已消耗技术额度；未发出且已取消/阻断的预留释放。Token 用量元数据与预算估算分开，无价格表不计算费用。
- grant 在首次实际派发时 CONSUMED，防止再建另一个 job；同一 job 的后续 item 和重试只在本 job 内允许，并继续复核范围。

## 6. model_call 与通知

每次实际进入模型网关的尝试保存一条元数据：job/item/attempt、provider/model、prompt_id/version/sha256、schema_version、status/error_class、Token、耗时、trace 和起止时间。唯一约束 `(item_id, attempt_no)`；不保存请求/响应正文，不用 metadata 存输入。

终态或需人工处理时创建唯一 `(job_id, event_type)` outbox 事件。payload 只含 job/item ID、状态、数量和错误码，不含正文、提示词、Token 以外的请求内容。同一状态重复转换不得重复建事件；通知发送失败标记 FAILED，不在无人干预下循环骚扰。

## 7. Web 与安全

- 授权详情可创建任务；2026-12-14 起主入口可在同一 POST 内完成授权确认和任务创建。任务详情只显示 ID、状态、版本、attempt、错误码、prompt 溯源和 Token，不显示记录正文；普通状态中文说明、逐项核对/候选入口和取消操作前置，ID、英文内部状态及模型调用元数据默认收进“技术详情”。
- 取消使用现有登录、CSRF、owner 条件查询和 POST；跨 owner/不存在统一 404。
- 排队任务可直接取消且 0 次模型调用；运行中只能设置取消请求，不能撤回已发出的调用，页面明确提示。
- 所有异常使用固定安全错误码；不回显 SQL、路径、密钥或正文。

## 8. 验收矩阵

- J01 同一 grant/form key 并发或重复创建只有一个 job；跨 owner 不可读/取消；未登录和无 CSRF 拒绝。
- J02 两项合成记录逐项执行，attempt 和 model_call 元数据准确，原文不变，无正式档案写入。
- R01 TRANSIENT 第一次、成功第二次：attempt=2、调用=2；达到 max_attempts 后 FAILED_FINAL；INVALID_OUTPUT 不自动重试。
- U01 UNKNOWN_OUTCOME 后不再自动调用；模拟 RUNNING 租约过期恢复为 UNKNOWN_OUTCOME，不重跑已执行 attempt。
- C01 QUEUED 取消后 Worker 0 调用；RUNNING 取消请求只阻止后续 item，已发出请求如实显示。
- P01 一项成功、一项最终失败为 PARTIAL_SUCCESS；逐项状态和错误码可见。
- B01 重试预算不足时不发起新调用，job BUDGET_BLOCKED；成功/失败/取消后的预留与消耗不为负。
- N01 同一终态重复处理只产生一个 outbox 事件；通知发送失败不无限重试；事件无正文。本地 OutboxDispatcher 已实现并验证成功只发送一次、失败到显式上限后 FAILED；**未接真实通知渠道，不代表外部送达。**
- M01 临时新库 upgrade/downgrade/upgrade 和 `alembic check` 通过；T01—T08 回归不退化。

## 9. 真实结果

### 已验证

- 新增 `0006_analysis_jobs`，临时新库 `alembic check` 为 **No new upgrade operations detected**；`upgrade → downgrade 0005_grant_budget → upgrade` 成功。
- 最终完整 `tests/jobs`：**18 passed in 6.14s**（含 Web、并发领取、outbox 成功与失败上限）。最终默认全量：**472 passed，1 skipped，1 deselected，0 failed in 99.90s**。
- 已实际覆盖：同授权唯一 job、同表单键幂等重放、逐项 model_call 元数据、成功/临时失败重试/无效输出不重试/未知停止、租约过期不重放、排队与运行中取消、部分成功、范围变化零调用、重试预算不足零新调用、Web CSRF/登录/owner 404、两线程竞争领取一个 job。
- 真实缺陷与修复：幂等重放最初被 `CONSUMED` 状态拦截，改为先查同 owner/form key 并核对 request hash；取消把 job 改为 `CANCEL_REQUESTED` 后，租约校验最初只接受 RUNNING 导致执行者退出，改为允许同一 worker 在取消请求状态收尾；处理器参数、Session expunge、UTC 测试导入等错误均按真实失败修复，没有删除安全断言。
- 预算新增 `consume_reserved`：实际尝试前将预留转技术消耗；未发出的取消/阻断才释放。真实 Token 缺失保持 NULL，不估算金额。

### 未验证 / 遗留

- 仅验证单 Worker 进程内和两个测试线程的条件 UPDATE 竞争，**不是多实例、PostgreSQL 或完整 E02 故障演练**；没有实现分布式锁、多 Worker 调度或自动恢复守护进程。
- 没有后台自动运行、定时重试、真实通知渠道或通知失败退避管理界面；本地 OutboxDispatcher 只提供可替换端口和显式次数上限，不代表外部通知已送达。
- T09 使用显式测试 handler；T07 网关 Sink 已可按 `(item_id, attempt_no)` 更新元数据，但 T10 才会把真实 FakeModelGateway + PromptRegistry + 输出校验接入 Workflow。
- `NEEDS_REVIEW` 状态保留给 T10/T11；当前成功执行器直接记 SUCCEEDED，不代表候选已被用户确认或正式事实已生成。
- Q07 已批准最大 2 次尝试与 180 秒租约；当前没有自动退避调度器，FAILED_RETRYABLE 由后续 `run_once` 再领取，因此“重试间隔”不是已实现的定时策略。累计预算、告警阈值和正式预算政策仍待执行审批；页面/测试显式传 `max_attempts`，服务层拒绝大于 2。

### 10. 2026-12-14 简化创建与任务页增量（D34）

- 新增 `POST /analysis/grants/{grant_id}/review`：PREVIEW 可在同一数据库事务内确认并创建 `max_attempts=2` 的任务；CONFIRMED 可直接创建；已有任务返回原地址。任务创建失败与范围变化均回滚确认和预算，不留下半完成状态。旧 `/analysis/jobs` 独立创建入口保留。
- 任务页主区域显示中文状态、记录数、尝试次数、逐条状态、错误码安全显示和下一步入口；事实任务仅对 `SUCCEEDED` item 显示 `/reviews/{source_record_id}` 核对入口，其他状态显示 `/records/{source_record_id}` 原话入口；风格任务进入 `/styles`，知识任务进入 `/knowledge`。候选区链接不表示候选已经生成，未成功时仍可返回对应页面查看真实状态。
- 取消表单保留登录、CSRF 和 owner 边界；排队/运行中的不同含义继续明确显示。任务 ID、`QUEUED` 等内部状态、动作/模型、版本、attempt、结果引用、提示词 SHA、Token 和耗时默认折叠，旧诊断信息与“尚无已发起调用”文案仍保留。
- 验证：任务 Web 原测试、安全元数据、错误字段隐私与一键流程组合曾达 **32 passed**；授权 Web 含重放和建任务失败回滚 **10 passed**；摘要异常页修复后授权/任务/闲置锁 **26 passed**；最后修正排队任务提前显示核对入口并增加断言后，授权 Web＋任务 Web **13 passed**。真实 Chromium 完成一键创建并看到“排队中，尚未调用模型”，技术详情默认关闭，未运行 Worker、未调用真实模型。
- 本轮没有改变任务状态机、Worker、重试、预算结算或 outbox，也没有新增“自动运行”能力。最终全量回归为 **659 passed，0 failed，1 skipped，1 deselected**（详见 `docs/progress.md`）；负责人 UX 验收仍待完成，测试通过不等于 T09 已由负责人验收。
