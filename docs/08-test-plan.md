# 测试计划与真实结果汇总

- 更新日期：2026-12-22（追加 T27 R3 测试、QA 返修与交付检查；v0.2/r19 为历史基线）
- 状态：离线自动化与合成验证汇总；**不是最终验收报告或发布批准**。R3 最新：QA 返修后全量 **1007 passed/0 failed/1 skipped/3 deselected**；真实知识评测完成但 K04 回退/K06 未解决；浏览器人工冒烟、IDE 诊断、本地 `.env` 冲突 2 条 CLI 测试、本地旧库迁移、性能基准、人工语义评审、Worker E2E 与飞书 G-B 未关闭。**R3 交付结论：不可发布（NO-GO）**；详见第 6 节与 [10-test-report.md](./10-test-report.md) 第 8 节。
- 详细任务证据：`docs/progress.md`、各 `docs/specs/T*-spec.md`、`docs/specs/T19-T23-implementation-spec.md`。

## 0. T17—T23 验收状态快照（2026-12-15）

| 范围 | 不能直接标记为“整体验收通过”的原因 |
|---|---|
| T17 | 仅确认合成开发里程碑。真实飞书已有一次保存/回复截图，但 E01 完整矩阵未关闭；E10 真实/脱敏迁移、E02/E04/E09 未完成部分、E06 真实模型质量/费用、生产部署与恢复演练仍待执行或由负责人明确风险接受。 |
| T18—T23 | 本轮缺陷整改 AC-1—AC-8 与 R3 独立审查 pass；第八阶段最终默认全量 708 passed。但原始人工逐页验收、完整 UX/多标签/真机、E06 真实 AI 质量和部分外部验收尚未关闭。 |

因此，“验收 T17—T23”在本轮仅形成**证据核对与未关闭清单**，不代替负责人签字，也不把未执行项改为通过。

## 1. 测试分层与边界

1. 单元/服务：枚举、版本/hash、证据偏移、授权、预算、任务状态、删除、备份、筛选和导出。
2. Web：登录会话、CSRF、form key、owner 隔离、303/4xx、页面渲染和幂等。
3. 工作流：FakeModelGateway、结构化输出、提示词指纹、无效输出、超时/未知和持久化元数据。
4. 集成/端到端：临时 SQLite、合成记录、假模型；R1a 现有 3 条（含超时后新授权重试并确认）、R1b 2 条服务级旅程，不是完整浏览器 E2E。
5. 迁移：临时数据库 upgrade/downgrade/reupgrade、Alembic ORM 一致性。
6. 安全：安全头/CSP、通知 payload、删除频率、导出秘密扫描和跨 owner。
7. 未覆盖：真实模型质量/费用、真实飞书完整验收、公网攻击、跨浏览器/读屏、真实数据迁移与恢复、机器/磁盘崩溃、多实例和生产调度。AC46 已覆盖限定的真实子进程退出、多进程领取/恢复和确定性数据库交错，但不等同于任意崩溃时点或生产级并发证明。用户截图已证明真实飞书“文字消息→保存→回复链接”至少成功一次，但不等于重复事件、非授权会话、断线恢复、移动链接与权限矩阵均通过。

## 2. 当前自动化结果

### 2.0 v0.2 真实模型闭环（2026-12-16，实现验证）

开发前基线：**720 passed、1 skipped、1 deselected、0 failed，194.20s**，见 设计基线 JUnit（原本地路径 `test-results/2026-12-16-v02-design-baseline-junit.xml` 未随公开发布副本提供）。

| 验证 | 真实结果 | 覆盖/限制 |
|---|---|---|
| 首轮全量 | **729 passed、24 failed、1 skipped、1 deselected，229.67s**；JUnit（原本地路径 `test-results/2026-12-16-v02-implementation-junit.xml` 未随公开发布副本提供） | 23 个备份/删除失败同源于备份 head 固定 0016；1 个冒烟复用视图缺 status。未掩盖或删除失败 |
| 失败组修复后组合 | **60 passed、1 failed**，随后剩余旧版本断言单测通过；相关授权/结算复跑 **16 passed** | 更新备份 CURRENT_REVISION 和清单 head 断言到 0018，修复冒烟视图 |
| 授权+任务定向 | **70 passed，0 failed，45.61s** | real 身份、无/错/重复审批、hash 变化、Worker 派发复核、CLI 隔离、实际/缺失/超额/重复/晚期 usage 结算、超额停止、恢复不重放、页面状态 |
| 评估器 | **25 passed** | 默认不保存 raw、显式保存、冻结 hash/五 ID 白名单、length/content_filter/refusal 分类；无真实请求 |
| 迁移 | 补充真实旧 `model_call`/job 外键链后，复现并修复 0017 重建父表被 RESTRICT 阻断的问题。早期“0016→0017→0018→0017→0018”记录后被 R2 发现低版本 upgrade 空操作，已作废；修正执行器后，真实 downgrade/reupgrade 与旧 call 保留由 `tests/db` **56 passed** 重新验证，全新库 `alembic check` 无漂移 | 仅临时 demo/测试库；未迁移正式数据库，未验证真实个人数据备份恢复。迁移连接临时关外键、提交前 `foreign_key_check`，运行时连接仍开外键；往返必须断言 `alembic_version` |

完整全量一轮实测 **756 passed、0 failed、1 skipped、1 deselected，568.84s**，见 实现全量 JUnit（原本地路径 `test-results/2026-12-16-v02-implementation-final-junit.xml` 未随公开发布副本提供）。该轮测试收集后新增的 UNKNOWN 未开始预留回归单独 **1 passed**；评估入口新增预算/real 模式保护后完整 `tests/evaluation` **30 passed**。这些后续变更尚需再跑一次最终全量，不能把 756 当作包含全部新增用例的最终数字。compileall 通过、33 个 Jinja 模板编译通过、IDE 诊断 0、alembic head 与 check 通过；隔离 demo CLI 的错误环境变量路径被 `DEMO_DB_REQUIRED` 拒绝，正确 `MEMORY_AGENT_DATABASE_PATH` 后创建 1 条固定记录和 1 个审批成功，未联网。

第二轮只读复核后又补了四类回归，均先看到预期失败、再做最小修复：

1. 租约恢复先按缺失 usage 估算，Sink 随后写入真实 output：原 Worker 失去租约后不再结算；修复后仅幂等补账，任务保持 UNKNOWN、处理器不重放。
2. 先结为 ESTIMATED、后拿到确定未发送证据：原逻辑直接返回而漏退；修复后允许 `ESTIMATED→UNSENT_REFUNDED`，但已有真实 usage 与未发送矛盾时拒绝全额退款。
3. 旧 Job 快照重复释放未开始预留：用同策略另一授权的 2 个预留作哨兵，复现第二次释放可挪用其余额；修复为按 `initial_released_calls + attempt_count` 条件认领，冲突回滚，任务定向 **29 passed**。该测试是分离会话的旧快照探针，不是多进程真实竞态复现。
4. 0017 对已有 job/旧 call 的父表迁移失败：补齐真实外键链测试并修复迁移；见上表。

此外，真实 Web 预览已验证显示外部模型、合成范围、1 次调用/1 次尝试和每次 2,000 output 预留；伪造 `external_approval_id=forged-approval`、`max_attempts=99`、额外 record IDs 被端点忽略，任务仍按审批为 1 次尝试。跨 owner 创建审批、重复记录 ID、旧 `bailian` grant 无新审批均有拒绝测试，审批模块 **8 passed**。

**最终 r5 默认全量：769 passed、0 failed、1 skipped、1 deselected，580.85s。** JUnit（原本地路径 `test-results/2026-12-16-v02-implementation-final-r5-junit.xml` 未随公开发布副本提供） 原始汇总为 770 tests、0 failures、0 errors、1 skipped，suite time 580.659s；收集于该轮全部新增用例之后，开跑后未再改业务或测试代码。Python `compileall`（app/migrations/tests/evaluation）通过，33 个 Jinja 模板经应用真实过滤器编译通过，Alembic head=`0018_call_settlement`、全新库 `check` 无漂移，`git diff --check` 通过，IDE 诊断最终另查。

**R1 Review 遗留修复（2026-12-16）：**

- F1 已按 TDD 修复：新增 `tests/grants/test_v02_budget_admission.py`，修复前 `consumed=2500/reserved=4000/max=6000` 的转换未抛 `BUDGET_BLOCKED`；修复后同一 UPDATE 同时要求 `consumed+reserved<=max`，且不重复计入本笔 E。恰好 2000+4000=6000 与低于上限允许，预留不足仍拒绝。预算/结算/恢复组合 **18 passed**。
- AC-5 经 R2 返工后补证：A=1000 低于上限、A=2000 使 consumed+reserved=4000 恰好等于上限，均执行两项；A=4000 使总额超限才停止第二项并保留首项。无成功项时整 job=BUDGET_BLOCKED；另一 grant 的 QUEUED Job 预留计数、grant 状态/预算关联和记录 hash 相对执行前不变。真实 FactRun/Candidate 经 `AttemptResult.finalize` 落库并保留。BudgetUsage 仍为 policy 级聚合，无 grant 级原子归属表；不夸大防护范围。恢复/预算+迁移矩阵组合 **12 passed**。
- AC-7 经 R2 发现并修正了一个测试有效性问题：原 `run_alembic` 只执行 upgrade，低版本 target 是空操作，因此 r6 及此前“已验证 downgrade/reupgrade”的表述作废。现已支持显式 downgrade 并读取 `alembic_version` 断言；真实执行 0018→0017→0016，确认 0016 无新列、旧 output=1686，再升级 0018。快照反射比较 0016 全部列并含 FactRun/Candidate；QUEUED、FAILED_RETRYABLE(attempt 2)、CONFIRMED 未派发可继续，过期 RUNNING→UNKNOWN 不重放，SUCCEEDED 不重跑，旧 real 无审批被 `EXTERNAL_APPROVAL_REQUIRED` 阻断且零新 call。`pytest tests/db -q` **56 passed in 29.26s**。该样本来自迁移往返，不是真实个人长期使用库；真实个人库升级/备份恢复仍未执行。

**AC-9 首次人工评分与 UI 整改（2026-12-16，r7 之后）：** 负责人对 QUEUED/FAILED_FINAL/BUDGET_BLOCKED/UNKNOWN_OUTCOME 均评 3 分，按每页≥4 与平均分≥4 均不通过；反馈为缺少原话预览、内容太多且复杂。已批准并实施“结果→下一步→一个主行动→当前原话”方案。新增测试在旧页面为 6 failed/4 passed（其中长文本夹具缺 policy，修正后进入页面断言），实现后任务页 10 passed、相关安全/授权组合 27 passed、`tests/jobs` **38 passed in 16.77s**。新增覆盖：当前原话直接显示、320 字截断、版本/hash 变化警告、删除/其他 owner 不显示正文、技术元数据移出默认区；未新增迁移。33 模板与 compileall 通过、IDE 0 diagnostics、`git diff --check` 通过。浏览器代理实测四页原话可见、技术详情默认折叠、UNKNOWN 无重发/新授权主入口、当前 618px 视口无横向溢出；390px 移动视口未能调整验证，明确未执行。**负责人复评结果：四页均为 5/5，明确“通过，不需要调整了”，AC-9 于 2026-12-16 通过；首次 3/3/3/3 与整改过程保留。该结论只覆盖本次四个合成演示页面，不覆盖 390px 真机、读屏或真实数据验收。包含本次 UI 变更的 r8 全量已实测：783 passed、0 failed、1 skipped、1 deselected，258.56s；JUnit 原始 784 tests/0 failures/0 errors/1 skipped，suite 258.083s，SHA-256 `8509390d25e447b2664ac19a865c6e375127b0021f5d410ab8432c3c5c1d24e2`，报告 `docs/test-results/2026-12-16-v02-ac9-ui-r8-junit.xml`。**

**独立 QA 后 C1/C3/C5 修复（2026-12-16，r9 之后）：** QA-r9 全量为 783 passed，但发现模型不匹配默认指引缺失、删除后审核死链、预算页技术详情入口及状态断言不足。按负责人点名范围先补失败测试：C1/C5 在旧页面失败，C3 四个“删除/跨 owner × candidate/unresolved”参数用例均捕获 `/reviews/` 死链；C3 初次夹具缺少 policy，修正准备后才进入页面断言。修复后 `tests/jobs/test_web_jobs.py` **17 passed**，jobs/授权页/隐私/安全组合 **62 passed in 41.83s**，compileall、33 模板和 `git diff --check` 通过。新增真实 Worker 身份不匹配零 handler 调用、全 HTML 无失效审核链接、CANCEL_REQUESTED、固定错误码、技术详情区、同源 JS/CSP/MIME 测试。浏览器初次发现新 JS 因 `text/plain` 未执行；`app/main.py` 注册 `.js=text/javascript` 后重启复测，预算页技术详情由 closed 变 open、元数据可见、控制台无 CSP/MIME 错误。**C2 结算边界、C4 审批负向矩阵和 AC-4/6 并发竞争不在本批，仍未关闭。r10 全量已实测：790 passed、0 failed、1 skipped、1 deselected，312.49s；JUnit 原始 791 tests/0 failures/0 errors/1 skipped，suite 312.294s，SHA-256 `bfab6e915c5892c66425d4e8f74df04fa6f4e4b697b76e90d8845bb5ca677b40`，报告 `docs/test-results/2026-12-16-v02-qa-c1-c3-c5-r10-junit.xml`。独立复核员对 C1/C3/C5 静态 PASS，未另行执行测试。**

**C2 新证据纠正（2026-12-16，r10 之后）：** 先复现租约恢复 UNKNOWN 后晚到 not_sent 退款但 call 仍 UNKNOWN；补 call=NOT_SENT、固定 error_class、settlement_version=2、Job/item 仍 UNKNOWN 和重复结算幂等。服务层原本已支持 ESTIMATED→UNSENT，未重写预算算法；新增 ACTUAL 后 not_sent 不退款、ESTIMATED 已有 output 与 not_sent 冲突时拒绝并回滚的测试。独立复核发现空异常结果可能覆盖 Sink 真实元数据，先复现 provider 被 fake 覆盖，再改为保留 Sink 值；随后 r11 全量 **794 passed、1 failed**：`test_record_changed_after_request_blocks_persistence_but_keeps_real_call` 暴露业务 SECURITY_BLOCKED 把已成功的网关 call 覆盖为 FAILED。修正为仅当 call 仍 RUNNING 时由 AttemptResult 写网关终态，Sink 已记录则保留；事实/风格/知识/Worker/恢复组合 **92 passed**，独立复核 PASS。C2 相关页面新增“业务 UNKNOWN 与费用纠正”说明；规格 5.4.6/AC-6 已统一。**r12 在执行中因主 Agent 试图追加非必要耗时字段修正而主动中止，未生成最终 JUnit、不作为验证证据；该额外修正随后已完整撤回并由 39 passed 确认回到复核通过状态。r13 最终全量已实测：**796 passed、0 failed、1 skipped、1 deselected，327.86s**；JUnit 原始 797 tests/0 failures/0 errors/1 skipped，suite 326.491s，SHA-256 `2fb3f5ea27bd3452c2e5967164ef58d7da99089084d54ab7241163eadc622220`，报告 `docs/test-results/2026-12-16-v02-c2-evidence-r13-junit.xml`。真实数据库条件 UPDATE 竞争仍未执行，AC-6 不完全关闭。**

**C4 完整负向审批矩阵（2026-12-16，r13 之后）：** 新增 `tests/grants/test_v02_approval_negative_matrix.py`，I-4 后最终 **63 passed**，覆盖预览、确认、建任务和 Worker 四阶段。预览覆盖未批准普通记录、混合未批准整批拒绝、STRICT/删除/kind/跨 owner、错误动作/provider/model、审批 hash/过期/撤销/策略/模型/动作/缺失、超额、重复审批、多 policy；确认覆盖预览后新增 policy/重复审批、策略错绑、超额原子回滚；建任务直接参数化 15 种 scope/approval/policy 变异，断言零 job/item/ModelCall；Worker 覆盖上述变异及 job action/provider/model/schema/options、item record ID/hash/version/position、max_attempts、grant 生命周期。混合选择中的 STRICT/删除/不支持 kind 仍按既有规则排除，不把旧 fake 行为误改成整批拒绝。

本批真实发现并修复：①确认前改审批 policy 或新增重复审批未重检；②Worker 只校验 grant 快照，未绑定实际工作流读取的 `AnalysisItem.source_record_id`，同 owner、同 hash 的另一条未批准记录可进入事实工作流并到达网关；③审批额度复核未计入当前 grant 自身，预览整批次数口径只看 `used>=max_calls`；④grant 生命周期和已绑定 policy 有效期未在每次派发前复核；⑤异常 `budget_usage_id` 可导致退错 policy 或收尾 `BUDGET_RELEASE_INVALID`。修复不新增表/迁移：确认/建任务/Worker 重检唯一精确审批和当前额度，Worker 在 ModelCall/handler 前逐项绑定 job/item 与 grant；释放只使用匹配的 usage/policy/owner，非空坏指针 fail closed，job 已释放标记与预算扣减由同一保存点保证原子回滚。安全阻断终局可提交；若退账失败，不谎称已释放，保留余额/计数并记录固定 warning。

证据有效性：Worker 用例断言 `run_once()` 领到目标 job、所有 item `attempt_count=0`、handler 列表为空、ModelCall=0、预算未转 consumed；real `BailianGateway.generate` 被禁止调用，另有真实事实/风格/知识工作流 + RecordingGateway 探针。预览/确认/建任务阶段在插入 job 前阻断，明确记为“未进入 Worker”，不冒充执行了 Worker。独立只读复核首轮 PASS WITH FINDINGS，三项低危加固后复查 PASS；复核员另用内存故障注入验证保存点回滚。过程中修正了审批明细关系名、外键不存在的直造 job、错误 policy 变异和错误码预期；建任务 hash 用例曾因工厂默认 hash 与变异值都为 `a×64` 而未真正改变数据，改为 `f×64` 后通过，未将该次 DID NOT RAISE 误报为产品缺陷。旧 real 迁移夹具同步 job provider/model，使该用例继续验证“旧 real 无审批”而非先撞身份篡改。r14 全量 **841 passed、0 failed、1 skipped、1 deselected、261.32s**，JUnit 842 tests/0 failures/0 errors/1 skipped，suite 261.207s，SHA-256 `822B9654EDAC5C39EE16C1C48D679DE9B3A1194042742117256C500C06CF03EF`；其后补建任务 15 项，r15 全量 **856 passed、0 failed、1 skipped、1 deselected、275.33s**；JUnit 857 tests/0 failures/0 errors/1 skipped，suite 274.579s，SHA-256 `131A989CED5FD470ABCBA50C244C3AD105009AFC5393233D69041CCB58FA6B5A`。再将风格/知识两个不匹配动作分别参数化，矩阵达到 61 项；r16 全量 **857 passed、0 failed、1 skipped、1 deselected、230.99s**，JUnit 858 tests/0 failures/0 errors/1 skipped、suite 230.862s，SHA-256 `81C8D77443D1640D0CD16127C545E32ADC873623F58666492AA2C6784760EFB4`。R6 全新 Reviewer 运行 76 项定向测试并发现预览输出额度未提前准入（F1），因此该全量不用于关闭 AC-2。I-4 新增 2 个输出额度测试后矩阵 **63 passed**，最小修复为 preview 只读预检 `consumed+reserved+record_count×E`；67 项相关回归通过。r17 全量真实结果为 **858 passed、1 failed、1 skipped**：Q07 整批确认测试同样在 preview 前耗尽预算；已改为先成功 preview 再收紧上限，保留 confirm 整批原子失败/零预留目标，Q07 全套 4 passed。r17 不记为通过。**r18 最终全量 859 passed、0 failed、1 skipped、1 deselected、228.94s**；JUnit 860 tests/0 failures/0 errors/1 skipped、suite 227.996s，SHA-256 `75822A4CAA1CC25D1ACC6E112A1926941FE0D773053B9D11F3756867BB3A96DD`，报告 `docs/test-results/2026-12-16-v02-i4-preview-budget-r18-junit.xml`。R7 fresh review PASS：reviewer 另跑 67 项矩阵+旧预算/Q07 节点、26 项 external/budget/recovery 和内存边界探针，确认 F1 闭环、无 actionable finding，AC-2 仅在离线合成范围 pass。`max_calls_per_batch/max_output_tokens_per_batch` 的 preview 同口径预检为非阻塞另案候选；真实多进程锁竞争、崩溃注入、真实模型/飞书、正式库迁移和备份恢复不在本批。

**R7 全量（UI 整改前的最终基线，包含修正后的真实 downgrade 与新增等值参数）：779 passed、0 failed、1 skipped、1 deselected，370.68s。** JUnit（原本地路径 `test-results/2026-12-16-v02-remediation-r7-junit.xml` 未随公开发布副本提供） 原始汇总 780 tests、0 failures、0 errors、1 skipped，suite time 370.547s，SHA-256 `ae2fda6ec6e5c7502881fdd5be46b394e0b1245a187042902249adb3407df7b5`。R3 全新 Reviewer 对 I-1/I-2/I-3 静态复核 PASS、无新发现，但未由 Reviewer 另行执行测试。

**R6 历史全量（数字有效，但其中无效的 downgrade 测试不能证明迁移往返；已由 r7 取代为最终证据）：778 passed、0 failed、1 skipped、1 deselected，555.38s。** JUnit（原本地路径 `test-results/2026-12-16-v02-remediation-r6-junit.xml` 未随公开发布副本提供） 原始汇总 779 tests、0 failures、0 errors、1 skipped，suite time 551.435s；较 r5 的 769 passed 净增 9 个通过项，未删除或放宽旧测试。compileall 通过，33 个 Jinja 模板经真实过滤器编译通过，全新临时库 `alembic check` 无漂移，head 仍为 0018。

**AC-4/6 多进程与崩溃恢复专项（r19，2026-12-16）：** 新增 `tests/jobs/test_v02_ac46_multiprocess_recovery.py` 15 项，覆盖真实 4 进程竞争领取/过期恢复、真实子进程 handler 内 `os._exit(23)`、候选扫描后 reload 抢租交错、过期租约禁止续租/派发、过期 `CANCEL_REQUESTED` 安全取消、已有成功明细保留、重复恢复不重复通知/释放、10 线程预算预留上限、双会话结算 CAS、恢复先估算后真实 A 迟到的重读重试，以及最后派发窗口后业务 UNKNOWN 不被迟到成功覆盖。真实压力曾复现两个 `claimed=True`，根因是候选 ID 扫描后重新读取到另一进程的 RUNNING，旧 CAS 错把新状态当可领取依据；修复为 WHERE 再次限定 QUEUED/FAILED_RETRYABLE 与 available_at，确定性测试在移除修复后失败、恢复后通过，修复后四进程连续 6 次通过。fresh reviewer 另发现陈旧 `settlement_version` 可让迟到真实 usage 结算冲突回滚；修复为先回滚旧快照、独立事务重读并最多重试 3 次，`range(1)` 反证失败、恢复后通过。AC46+Worker+预算恢复+结算+审批矩阵+旧迁移定向 **125 passed in 69.76s**。**r19 全量 874 passed、0 failed、1 skipped、1 deselected，340.75s**；JUnit 875 tests/0 failures/0 errors/1 skipped，suite 340.207s，SHA-256 `4AC120201E49A6EE5242BF8727823DCA6113B6791B373E8B34F9EFD03641DFF0`，r19 JUnit（原本地路径 `test-results/2026-12-16-v02-ac46-multiprocess-recovery-r19-junit.xml` 未随公开发布副本提供）。compileall、33 模板、diff check、IDE 0 diagnostics 通过，R8 复验无阻断项。预算竞争是线程+独立 sessions，不冒称多进程；未验证机器断电、磁盘损坏、NFS、任意时点 kill、持续 busy 或时钟漂移。没有网关幂等键/贯穿外发的 fencing token，不能承诺 send 后任意暂停绝对不重复或不迟到外发。

**2026-12-17 交付复核：** 主 Agent 独立解析 r19 JUnit，确认原始 tests=875、failures=0、errors=0、skipped=1、suite time=340.207s，与 874 passed + 1 skipped 的 pytest 汇总一致；重新计算四份双臂/event-key responses 与 scored JSON 的 SHA-256，均与 12.6/12.7 记录一致，并核对 executed/transport/valid/workflow/Token 汇总。r19 后没有业务代码、Prompt、schema、工作流或评分器变更，只有真实评估运行、评估 JSON 和文档，因此本轮**未重跑全量、未新增真实模型调用**，也不把文档复核当成新的 QA 轮次。`git diff --check`、Markdown 相对链接/锚点检查和 IDE 诊断 0 通过；本轮尝试 `uv lock --check` 时 uv 缓存 `F:\caches\uv` 返回 Access denied，故该项**未取得新的通过结果**，不记为已复核，依赖清单/锁文件本轮未改。新旧 AI Evals 严格配对的 214 个未改测试节点均为 213 passed + 1 skipped、状态变化 0，当前 `tests/evaluation` 30 passed；详见 12.6 前的工程对比记录。

仍需执行：完成重要事实/语义/严重度/接受率人工评审，以及执行前价格/Q15/API 地域复核后的真实 WEB-SMOKE-01。F01—F05 新旧双臂和 event-key 探针已经执行，结果见 AI 评估报告 12.6/12.7；这些真实运行不替代人工语义验收。AC-9 四页人工理解度已于 2026-12-16 复评 5/5 通过；390px 真机与读屏不在该结论内。r18 时“多进程/崩溃尚未验证”的限制已由上述 r19 专项更新为明确覆盖范围；这不等于生产级并发、机器故障或外发 exactly-once 证明。完整交付矩阵、兼容影响和回滚入口见 [v0.2 版本记录](specs/V02-real-model-loop-spec.md)。

### 2.1 2026-12-15 第八阶段最终（F8-1 修复、补测与知识矩阵完成后）

运行环境同 2.2：Windows 11、Python 3.12.10、项目 `.venv`、隔离临时 SQLite/合成数据，无真实模型或飞书调用。最终全量期间 E 盘剩余约 1.21—1.61 GB；未据此清理或删除用户文件。

| 命令 | 通过 | 失败/错误 | 跳过/未选 | 耗时与证据 |
|---|---:|---:|---:|---|
| `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest -q --tb=short --junitxml="$env:TEMP\memory-agent-phase8-final2-junit.xml"` | **708** | **0 failed / 0 error** | **1 skipped / 1 deselected** | **223.55s**；原始报告已保存 最终 JUnit（原本地路径 `test-results/2026-12-15-phase8-final-junit.xml` 未随公开发布副本提供）：709 tests、0 failures、0 errors、1 skipped、suite time 223.451 |
| `.\.venv\Scripts\python.exe -m pytest tests/knowledge/test_knowledge_web.py tests/workflows/test_fact.py tests/integrations/feishu/test_client.py tests/e2e/test_r1a_journey.py tests/deletion/test_deletion_service.py -q --tb=short` | **49** | **0** | **0** | 23.47s；这是补充矩阵前的相关模块结果；矩阵与重复提交 2 条随后分别单测通过，并包含在最终 708 中 |
| `.\.venv\Scripts\python.exe -m pytest -m sdk -q --tb=short` | **1** | **0** | **709 deselected** | **37.23s**；与最终 710 项收集一致，仅运行官方 SDK 事件对象离线契约，不联网 |

- 相比基线 694 passed，最终新增 **14 passed**：Prompt Injection 2、知识标签 1、事件/相似负向 1、来源/标签/事件完整矩阵 1、重复提交 1、飞书客户端 4（参数化 2 个传输异常）、超时 E2E 1、资源边界 2、知识长搜索 1。
- 过程全量：F8-1 修复及首批补测后曾达到 **706 passed / 252.55s**（`memory-agent-phase8-final-junit.xml`，707 tests）；再补 2 条矩阵后为最终 **708 passed / 223.55s**。两次均 0 failed，耗时差异不作为性能结论。
- F8-1 已按负责人批准最小修复；新增测试过程中出现的失败均已如实记录：一次 400≠404（真实缺陷，已修），其余为新测试自身状态名、层级字段、导入或错误前提，修正后通过；没有修改既有安全/权限断言。
- compileall（app/tests）通过，GetDiagnostics 0；未新增迁移。唯一 skip 仍是 Windows 符号链接权限；真实飞书、真实模型、真实迁移/恢复、完整 UI/性能验收未执行。

### 2.2 2026-12-15 第八阶段基线（过程证据）

运行环境：Windows 11（10.0.26300）、Python 3.12.10 64-bit、FastAPI 0.162.7、SQLAlchemy 2.0.59、Pydantic 2.14.4、pytest 9.2.0；项目 `.venv`，`APP_ENV=test`，pytest 全部使用临时 SQLite/合成数据，未调用真实模型/飞书。另有一次非 pytest 的误探针曾对默认库发起失败 `SELECT`，详见下方留痕，不能表述为“从未读取正式库”。E 盘当时剩余约 2.54 GB。

| 命令 | 通过 | 失败/错误 | 跳过/未选 | 耗时与证据 |
|---|---:|---:|---:|---|
| `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest -q --tb=short --junitxml="$env:TEMP\memory-agent-phase8-baseline-junit.xml"` | **694** | **0 failed / 0 error** | **1 skipped / 1 deselected** | **290.12s**；JUnit `F:\caches\temp\memory-agent-phase8-baseline-junit.xml`，695 tests、0 failures、0 errors、1 skipped、suite time 290.021 |
| `.\.venv\Scripts\python.exe -m pytest tests/model_gateway/test_bailian.py tests/jobs/test_worker.py tests/integrations/feishu/test_handler.py tests/test_errors.py tests/search/test_queries.py tests/capture/test_capture_service.py -q --tb=short` | **100** | **0** | **0** | 41.91s；覆盖模型 HTTP 异常、Worker 重试/未知/租约、飞书事件、错误页、搜索边界和原文保存 |
| `.\.venv\Scripts\python.exe -m pytest -m sdk -q --tb=short` | **1** | **0** | **695 deselected** | 47.20s；仅官方 SDK 事件对象离线反序列化，不联网 |

- 唯一 skipped：`tests/prompts/test_registry.py:287`，当前 Windows 无创建符号链接权限，真实符号链接逃逸未执行；已有路径越界与模拟解析测试不等价于该场景。
- deselected：默认全量未选择 `-m sdk` 组；已单独运行并记录，不是失败。
- warnings：全量 69 条，主要为 FastAPI/Starlette 弃用提示和 SQLite 日期适配器提示；无对应测试失败，未通过过滤 warning 掩盖错误。
- 本轮没有修改业务代码或测试断言，没有删除/跳过原测试来制造通过；没有新增迁移。
- **探针操作留痕**：为确认 F8-1，曾使用一次性 `python -c`，误将 `Settings.from_env({})` 与 Alembic 进程环境混用，导致迁移写入临时库、服务引擎指向默认路径并执行一次 `SELECT` 后因缺表失败。该命令不是有效测试，未计入通过/失败数；未执行 INSERT/UPDATE/DELETE，随后回滚。文件元数据核查：默认 `data/memory-agent.sqlite3` LastWriteTime 仍为 2026-12-14 03:59:40，临时探针库为 `F:\caches\temp\memory-agent-phase8-empty-probe.sqlite3`。此后停止手写迁移探针，只用 pytest 隔离夹具。该操作仍违反“不读取正式数据库”的自我约束，后续验收不得再用此方式。
- 本轮之前的 UX 简化全量为 694 passed/168.82s；本轮全量耗时更长但结果一致，不能把历史较快耗时当作性能结论。

### 2.3 历史结果（保留，不与本轮相加）

最终全量执行以 `docs/progress.md` 的“全量回归”记录为准：

- 第二轮全量：**600 passed，0 failed，1 skipped，1 deselected，42 warnings in 177.86s**。
- 随后新增知识页渲染测试（该文件 3 passed）。第三轮全量为 **587 passed、14 个 setup errors**，根因是 E 盘空间不足导致 SQLite `disk I/O error`/`database or disk is full`，不是断言失败；受影响的导出 Web、预算与授权服务组随后重跑 **21 passed**。第三轮不能记为完整零错误全量，也不把补跑数字相加冒充单次全量结果。负责人清理磁盘至约 19.35 GB 后，第四轮完整复测 **601 passed，0 failed，1 skipped，1 deselected，42 warnings in 194.38s**。
- 2026-12-14 Qwen 接线、模型一致性阻断、F 盘保留与 CLI 路径修复后的最新完整单轮：**653 passed，0 failed，1 skipped，1 deselected，61 warnings in 178.87s**。
- 2026-12-14 演示与第二备份增量单轮：**650 passed，0 failed，1 skipped，1 deselected，60 warnings in 416.51s**。此前两次全量曾在约 11% 无断言摘要地异常结束，单独及整目录复跑 `tests/db` 53 passed，随后完整后台运行通过；异常中断轮未计入通过数。
- 唯一 skipped：Windows 无创建符号链接权限，真实符号链接逃逸未执行；已有路径越界与模拟解析测试不等价于该场景。
- deselected：官方飞书 SDK 契约组；本轮未联网执行。T07 曾单独完成含 SDK 全量，不能替代当前 R1b 全量。

失败留痕：第一轮全量曾 **593 passed、4 failed**，原因是风格测试辅助签名变更影响其他模块；修复后相关定向 18 passed，再进入第二轮。未通过删除或弱化断言掩盖失败。

## 3. 第八阶段 PRD 场景覆盖与缺口（2026-12-15）

判定口径：**已覆盖**指有实际执行的自动化测试或已核对的真实证据；**部分**指服务层有覆盖但 Web/E2E 或外部条件不完整；**未执行**不得记为通过。下表是覆盖审计，不是 PRD 全部条目的签字验收。

| PRD/风险场景 | 当前证据 | 判定 | 待补或限制 |
|---|---|---|---|
| ACC-001/002 非授权用户、群聊、重复飞书事件、来源异常 | `test_handler.py` 覆盖非授权用户/群聊、重复 event_id、同文不同消息、仅附件/超长、保存失败与提交未知；全量通过 | 自动化已覆盖；真实飞书部分 | 真实平台签名/长连接重启、权限撤销和移动端仍需 E01 验收 |
| ACC-003/SEC-005 密钥、正文和令牌不进入普通日志/通知 | 通知 payload 白名单、任务页不含提示词/响应正文、日志敏感标记测试；导出秘密扫描 | 部分/已覆盖专项 | 未做全量日志与所有部署环境的人工秘密扫描；WAL/备份残留不等于普通日志 |
| CAP-006 严格私密不进入外部模型 | 授权范围、私密排除与预算测试由全量覆盖 | 已覆盖服务/Web 规则 | 真实模型请求拦截尚未做网络层验收；不能据此声称静态加密或应用锁之外的隐藏空间 |
| CAP-007/ORG-003/NFR-001 保存失败、模型超时、无效输出、原文保留 | 模型连接/读取超时、401/403/429/5xx、空内容、拒答、截断、坏 usage；Worker 重试/最终失败/UNKNOWN_OUTCOME；R1a 无效输出 E2E 无正式档案；新增超时失败→原文/无档案→第二次明确授权与任务成功→日审核初始化并确认 E2E | 服务/Web 规则与服务级旅程已覆盖 | 新增 E2E 不含浏览器按钮点击；真实进程 kill、磁盘满、Web 任务页人工重试和重启恢复未执行 |
| FACT-004 缺字段、错类型、未知来源、错 hash、伪造证据 | 事实 Workflow 多组负向测试；Pydantic `extra=forbid, strict`；错 hash/证据不生成候选；全量通过 | 已覆盖结构与映射 | 不证明事实语义真实；E06 质量仍未通过/未完成 |
| SEC-003 Prompt Injection（提示词注入） | 模型请求把原话放在 data，不进入 system instruction；注册表变量白名单；隐私页明确“没有语义注入识别”；新增注入文本+额外 action/export_all/recipient/webhook 被 INVALID_OUTPUT 拒绝且原文保留、零候选/零档案；注入文字作为合法原话时只产生待审核候选 | 固定 Workflow 负向已覆盖；不是语义识别能力 | 未覆盖未来自主工具、所有可能的编码/多模态注入或真实模型抗诱导率；若增加工具必须另做授权与副作用测试 |
| SEC-007 越权、CSRF、异常批量操作 | 登录/CSRF/跨 owner 广泛覆盖；删除频率限制、幂等重放；知识分类、标签新增/删除/审核、来源、事件关联创建/重确认/解除、相似忽略均补做错误 CSRF、他人/不存在对象和零副作用断言；重复提交不新增重复行 | 知识写操作矩阵已覆盖；全站仍属部分 | 未登录逐路由、并发重复请求、真实浏览器双击时序、公网攻击及所有后台/导出/备份操作未逐项组成同一矩阵；不能据此宣称全站安全审计完成 |
| LIB-002 空结果、错误输入、普通搜索边界 | 普通搜索 200 字、类型/隐私/日期/页码/页大小非法；档案库 100 字与 page<1；知识 q 已按负责人批准限制为去空白后 200 字，200 允许、201/5000 返回 400 且不执行查询；知识日期错误有恢复页和空结果模板 | 普通搜索与知识 q 边界已覆盖；知识列表性能部分 | 知识 source/tag 长度、列表分页和档案下拉全量加载仍未改；NFR-003/Q11 延迟目标未定，不能判性能合格 |
| 工具/处理器与外部回复失败 | 本项目模型请求不提供 tools，无自主 Agent 工具执行链；实际对应 Worker/Handler、飞书回复、通知、数据库、文件/备份操作。Handler 已测数据库失败/提交未知/回复失败，Outbox 有上限；新增飞书客户端成功请求、429 脱敏、超时和连接错误上抛 4 项 | 映射场景部分覆盖 | 未逐一模拟飞书 401/403/5xx/畸形响应，未显式固定 SDK 超时/重试；文件磁盘满、备份中断和真实网络失败未完整覆盖 |
| OPS-002/Q07 批次、重试、Token/预算 | 单批 10、2 次尝试、预留与预算不足整批阻断、重复授权/任务幂等；全量通过 | 已覆盖已批准规则 | 真实人民币费用上限、周期累计、供应商账单核对和 Q13 未完成 |
| 数据缺失、空结果、孤立/异常关联 | 无候选日审核出口、空知识/空建议/空相似、人物/档案/知识缺失、跨 owner/删除来源不渲染、旧 hash 失配 | 已覆盖多数局部 | 真实数据迁移中的缺失表、孤儿行、重复 ID 和版本跨度未做 E10 演练 |
| 资源限制 | 正文 20,000、单批 10、导出 50、删除 500、搜索 200、标签长度/数量、预算均有规则与测试 | 已覆盖已实现上限 | 知识列表/建议/档案选项全量加载、请求体大小、速率与并发上限需按 Q11/Q14 评估；不虚构 QPS、延迟或大规模数据结论 |
| NFR-002 幂等与并发 | 同一飞书事件并发、同文不同消息、任务租约、重复确认/幂等键、风格旧批次伪造与同键换内容均有测试 | 已覆盖局部 | 多进程/多实例、锁风暴、电脑休眠与真实 SQLite/文件系统崩溃未执行 |
| DAT-001—003 导出、删除、备份恢复 | 合成数据导出/撤销/删除隔离、备份 hash、损坏拒绝、隔离恢复、旧备份防复活、删除前备份；全量通过 | 合成范围已覆盖 | 真实 ZIP 下载、真实/脱敏 E10、WAL/空闲页残留、真实 RPO/RTO、异地副本、自动调度和跨平台恢复未验收 |
| T18—T23 新增整改 AC-1—AC-8 | R3 独立审查 pass，CP-R1—R8 pass、CP-U1=1.5/2；第八阶段最终 708 passed | 本轮整改已覆盖 | 不等于原始任务所有人工交互、真实 AI 质量、完整 UX、E10/E02/E04/E09 已验收 |

### 3.1 本轮发现的问题、已批准修复与剩余待决策项

#### F8-1：知识“新增/确认标签”对不存在或跨 owner 条目返回 400，而同类操作返回 404

- **证据**：`KnowledgeService.add_confirmed_tags()` 先 `get(owner_id, item_id)`，不存在时抛 `KNOWLEDGE_NOT_FOUND`；`app/web/knowledge.py::add_tags` 的异常映射把非成功响应统一为 400。来源修改、分类修正和标签删除对 `KNOWLEDGE_NOT_FOUND` 使用 404。
- **影响**：响应口径不一致，可能向已登录用户暴露“请求处理失败”而非统一的“不存在”；**没有证据表明可读取或修改他人标签，也未证实越权**。
- **已复现（2026-12-15）**：新增 `test_add_tags_rejects_bad_csrf_and_hides_missing_or_other_owner_item`，实测无效 CSRF 为 403、有效 CSRF + 不存在 item 为 **400**，测试按同类接口约定断言 **404** 而失败；数据库无“不应写入”标签。命令 `pytest tests/knowledge/test_knowledge_web.py::test_add_tags_rejects_bad_csrf_and_hides_missing_or_other_owner_item -q`：**1 failed**。未改实现、未放宽断言。
- **负责人已批准并修复（2026-12-15）**：仅将 `KNOWLEDGE_NOT_FOUND` 映射为 404，其余 `KnowledgeError` 保持 400；未改服务层和其他路由。修复后该回归与正常标签创建 **2 passed**，相关知识模块全量通过。

#### F8-2：Prompt Injection 缺少端到端副作用回归（测试缺口，不是已证实漏洞）

- **已补测试并执行**：`test_prompt_injection_action_fields_are_rejected_without_archive_side_effects` 与 `test_prompt_injection_text_with_valid_candidate_remains_data_not_an_instruction`。首轮第二例因测试误用 `PENDING`（实际枚举为 `PENDING_REVIEW`）失败，修正测试状态名后两例 **2 passed**；未改安全断言。实测额外 action/export_all/recipient/webhook 字段导致 `FAILED_FINAL / INVALID_OUTPUT`，原文保留、候选和 CurrentArchive 均为 0；含注入文字的合法输出只生成 `PENDING_REVIEW` 候选，不生成正式档案。尚未覆盖导出/删除/外发函数的全量间谍断言，但当前固定流程未调用这些能力。
- **不改提示词来“保证抗注入”**；安全边界仍由 schema、QueryPolicy/固定 Workflow、owner/CSRF 和授权程序承担。若以后扩展自主工具，必须另做工具授权与副作用测试。

#### F8-3：知识高风险操作缺少系统化 CSRF/owner 负向矩阵（测试缺口）

- **已补并执行**：①标签新增 CSRF 403 + 不存在对象 404 + 零写入；②事件关联解除与相似忽略的错误 CSRF 403、他人对象/随机 ID 404、原关联与 PENDING 状态不变；③来源更新、标签删除、事件关联创建/重确认的 4 类错误 CSRF 均 403，7 类他人/不存在 item/tag/link 均 404，他人 archive 关联按现有契约 409，来源备注、标签、关联及版本哈希零变化；④同一 CSRF 会话重复提交标签、关联和重确认，原始 POST 均 303，仍只有一个标签和一个关联。分类修正、AI 标签审核、建议决策另有既有负向测试。新增 4 条测试均通过（其中重复提交首轮误把自动跟随跳转后的 200 当原始响应，关闭 `follow_redirects` 后通过，不是业务缺陷）。未覆盖未登录逐路由矩阵、跨浏览器双击时序、并发重复请求和所有后台/导出/备份高风险操作，因此不宣称“全站权限矩阵完成”。

#### F8-4：飞书 SDK 回复客户端失败路径未直接测试（测试与配置缺口）

- **已补并执行**：新增 `tests/integrations/feishu/test_client.py`，成功 JSON 请求、429 平台失败脱敏、`TimeoutError` 与 `ConnectionError` 上抛共 **4 passed**；Outbox 既有测试已验证最多 2 次尝试、最终 `FAILED / NOTIFICATION_SEND_FAILED`。未逐一模拟 401/403/5xx/畸形响应，也未显式修改 SDK 超时或重试配置；当前离线读到默认 timeout=30s，不代表真实网络验收。真实飞书断网/重启仍需 E01 窗口。

#### F8-5：知识容量与关键词边界（q≤200 已批准；分页与性能待决策）

- **历史事实**：普通搜索限制 200 字、档案库 q 限制 100 字；知识 `q` 原先没有同等级长度限制，5000 字会执行查询并返回空结果；知识条目、建议、候选标签和档案下拉存在全量加载。NFR-003/Q11 延迟与数据规模目标仍待确认。
- **2026-12-15 负责人批准并实现**：知识 `q` 采用去首尾空白后最多 200 字，复用 `app/search/queries.py::MAX_QUERY_CHARS`；200 字允许，201/5000 字抛 `KNOWLEDGE_QUERY_TOO_LONG`，Web 返回 400 和可理解提示，校验先于 ORM 查询。旧实现在 201 字测试中实际继续访问数据库并失败；修复后通过。知识与搜索回归 **63 passed**。
- **已覆盖的其他边界**：31 个标签、51 字标签、空标签、501 字来源备注均拒绝且无部分写入；删除 501 个 ID 在查询前拒绝；`%/_` 和 SQL 样式字符串按转义/参数化查询处理，无 500、无写入。
- **仍未决定**：知识 source/tag 长度、大量条目、档案下拉、分页/懒加载、Q11 延迟与 Q14 请求体/速率；不擅自扩大本次 q 限制或承诺 QPS。

#### F8-6：超时失败到 Web 重试成功的 E2E 串联不足（测试缺口）

- **已补并执行**：`test_r1a_model_timeout_preserves_record_and_new_grant_can_retry_and_confirm` **1 passed**。`max_attempts=1` 的 TRANSIENT 超时最终为 job `FAILED_FINAL / ALL_ITEMS_FAILED`、item `MAX_ATTEMPTS_EXHAUSTED`；原文保留、候选和 CurrentArchive 为 0。第二次明确授权/新任务成功，初始化草稿并确认，CurrentArchive=1。没有 `UNKNOWN_OUTCOME` 自动重试；Web 任务页/按钮的浏览器点击未包含在该 E2E 中，因此是服务+审核旅程，不是完整 UI 自动化。

## 4. 关键专项证据

| 范围 | 已执行结果 | 限制 |
|---|---|---|
| T06 搜索/E03 | 1,000 条合成记录、18 查询、每查询 40 次；LIKE/FTS5 对照 | 微基准，不是真实查询分布或生产性能承诺；未启用 FTS5 |
| T08 授权/Q07 | 原专项 22 passed；Q07 新增专项 4 passed，Q07+预算 8 passed；覆盖 10/11 条边界、2,000 token 预留、2 次尝试上限、15 分钟 TTL、预算不足整批阻断且零预留 | 测试工厂的小额预留不是 Q07 正式值；人民币费用闸门和正式预算政策未启用 |
| T09 Worker | 专项 18 passed；租约、重试、未知、取消、部分成功 | 无多实例/后台调度/完整崩溃恢复 |
| T10 事实 | 相关四模块 115 passed、1 skipped；黄金合成 2 passed | 证据可定位不等于事实语义真实；E06 未做 |
| T11/T12/T19 审核日视图 | T11+T12 16 passed；`tests/days` 17 passed；2026-12-14 在 454×756 Chromium 实测“稍后并下一条”从 1/2 到 2/2、仅当前条变 LATER；“保存并处理下一条”在勾选保留未知项后确认第 2 条并进入完成提示，计数为已确认 1/稍后 1/待处理 0；漏勾未知项时按 409 阻断 | 桌面/真机/读屏/多标签未完整测；未自动确认其他记录；冲突覆盖交互待负责人复核 |
| T13 导出 | 专项 12 passed；T23 扩展后全量覆盖知识导出 | 非所有中断/磁盘满场景；15 分钟一次性下载已获负责人批准 |
| T14 删除 | 专项 13 passed；主库无秘密、WAL 仍可能检出 | 不保证 WAL、空闲页、旧备份或磁盘彻底擦除 |
| T15 备份/高影响删除前备份 | 原备份专项 9 passed；DAY/ALL 删除前强制备份、失败阻断删除与导出撤销、单条不备份、未提交写事务拒绝均覆盖；第二副本正常复制、DAILY 补复制、失败阻断与 F 盘 7 天清理已覆盖；2026-12-14 保留专项 **14 passed**，demo/删除/配置联合 **79 passed**；合成库真实 F 盘副本 SHA-256 一致，真实保留命令 `deleted=0 retained=4 errors=0 secondary={deleted:0,retained:1,errors:0}` | 每日自动备份/清理均未安装；非真实数据/生产切换/加密/异地/完整 RPO/RTO，备份后提交失败可能留下额外备份 |
| T16 安全/应用锁 | 原安全专项 5 passed；应用锁与 identity/security 定向曾 59 passed；最终锁+删除+提交故障联合 19 passed，相关受影响组合 91 passed；全量通过；真实浏览器完成 60 秒闲置→解锁→返回隐私页，控制台无错误 | 完整 E09、公网威胁、多标签竞争未关闭；POST 不续期，仅 GET/HEAD 页面访问续期 |
| T18 风格 | 早期 13 passed；统一分派后相关组合 36 passed | 未评价文学质量和“不新增事实”的语义可靠性 |
| T20 人物 | 专项 6 passed；同名不自动合并、STALE/删除 | 无别名、手动合并和关系推断 |
| T21/T22 知识 | 补建 Web 文件 3 passed，覆盖普通记忆不可补/跨 owner/CSRF/重复创建；建议与相似测试由全量覆盖 | 无真实分类/标签质量、语义相似或联网来源核实 |
| T23 关联/筛选/导出 | 关联重确认+导出+建议 Web 组合 9 passed；R1b E2E 2 passed；完成一次窄屏真实浏览器核心流程 | 桌面/真机/读屏/多标签未完整验收；不是生产验收 |

### 3.2 2026-12-15 T18—T23 验收整改新增风险

- 日审核：同一天混合有/无事实候选、已处理记录、回绕；无候选记录的“暂不可审核/原话页”出口；伪造 later/confirm 仍 409。
- 风格：独立页与日审核的替换确认、409 后文本/版本/候选回填；按 record+style 的最新批次服务端校验，旧候选伪造 adopt/select 不得执行；同键同请求重放与同键改文本/换候选冲突；授权预览旧候选提醒；历史保留但不进入当前选择。
- 分类：已有 KnowledgeItem 的 KNOWLEDGE 记录通过 Web 改 MEMORY/UNCLASSIFIED 必须整份元数据回滚；无条目的 KNOWLEDGE 仍可改 MEMORY。
- 人物：真实正文编辑后同事务 STALE；查询在“仍 CONFIRMED 但 hash 失配”的隔离状态下也必须排除；改名 owner/CSRF/空名与同名不合并。
- 知识：LATER 恢复；AI 标签独立确认/拒绝/重复审核；无建议无相似项时扫描可达；非法建议类型固定 400 且状态不变；类型/origin 修正不改正文/来源/关联；搜索主查询在异常关联下也必须复核 SourceRecord owner。
- 反向关联：owner+archive 限定；异常 SourceRecord 跨 owner 或 deleted 时不得渲染正文；正常档案有知识页与原话来源链接；archive 新版本只提示，不自动改关联。
- 独立审查 R1 曾以临时库实测发现旧批次可伪造采用、同键改文本不冲突、异常跨 owner 来源渲染、非法类型 500；R2 又发现知识搜索主查询同类来源 owner 缺口。以上均已补失败回归并修复；R2 两批定向测试 10 passed、9 passed，F6 修复后知识模块 36 passed，R3 复测 36 passed。I-6 后最终默认全量 **690 passed、0 failed、1 skipped、1 deselected、175.92s**；离线 SDK **1 passed、691 deselected**。R3 确认 F6 关闭、全量证据足够，初次 fail 仅剩 I-7/文档未登记；证据补齐后的最终独立结论以 review.md 为准。

## 4. 迁移与工具

- 当前 head：`0016_knowledge_input_hash`。
- 新临时库 `upgrade head` 成功；`alembic check` 最终为 `No new upgrade operations detected.`。
- `0016 → 0015 → 0016` downgrade/reupgrade 成功。
- 所有命令必须使用 `-x "db_path=<data/test-dbs/下的临时文件>"`，不得对真实数据库执行检查或降级。
- GetDiagnostics 此前为 0；本轮新增模板后 **32 个 Jinja 模板编译通过**。最终诊断与迁移复核以收尾记录为准。模板编译与 TestClient 渲染不等于真实浏览器视觉、键盘或读屏验收。

## 5. 发布前必须补齐或批准

1. 负责人逐任务复核 T08—T23，不能以本汇总代替验收。
2. E06 真实模型连通性、结构化能力、质量阈值、提示词回归、价格与预算；调用前单独批准。
3. E01 已有用户截图证明真实飞书文字消息至少完成一次“接收→保存→回复记录链接”，不再按“完全未接入”处理；仍需重复事件、非授权会话、断线/重启、权限失效、移动端可访问链接和 Q01/UX-Q02 的验收证据。截图中的 `127.0.0.1` 不能作为手机可访问地址；不得把单次成功写成 E01 全部通过。
4. E02/E04/E09/E10 的未完成部分，以及 Q10 新实现的完整安全验证、Q11/Q13/Q15 的参数或风险接受；Q07 单批参数已批准，累计 Token/调用与周期仍需显式配置。
5. ~~本轮改动后的单次全量回归~~ **已于 2026-12-14 完成：640 passed、0 failed、1 skipped、1 deselected、55 warnings in 184.06s**。前两轮 4 failed/2 failed 及修复证据保留在 progress/T16 规格；该数字不是发布验收。
6. 完整浏览器 UX/可访问性、真实数据迁移与恢复、生产 Worker/调度、备份加密和异地副本决策。

## 6. T27 R3 测试补充（2026-12-22）

- 新增测试：
  - `tests/web/test_r3_web.py`（9 例）：三记录入口、消息分类权限/CSRF/版本冲突、展示三页搜索/只读/筛选/长查询/非法日期、知识展示筛选、隐私隐藏/重置密码查看/解除确认、安全改密策略、手工人物与档案、传记年份时间线、导出 ZIP 关联与手工人物手机号。
  - `tests/db/test_r3_migration.py`：0023 合成旧数据 → upgrade 0024（memory_category 回填、旧四类/suggestion 映射、tag preset 种子、person 列、CHECK 拒绝 NULL 旧枚举）→ downgrade 恢复。
  - `tests/prompts/test_knowledge_v4_contract.py`：schema v2 合法与旧枚举/扩展来源字段拒绝、标签上限、来源仅 title/author；R3.1 后断言 v5 active、v4/v3 deprecated（切换后相关套件 `tests/prompts tests/knowledge tests/workflows tests/jobs` 实测 224 passed、1 skipped）。
  - `tests/deletion/test_deletion_sections.py`：section 范围隔离、跨 section 拒绝、ARCHIVE 限制、每日小记/全部过滤。
- 回归更新：旧测试按 R3 规格更新（知识三类枚举、schema v2、`/organize/knowledge/{id}/classify`、导出 POST+CSRF、删除 section、闲置锁 10800、页面标题与路由、展示搜索、记录默认每日小记、`/manage/privacy` 安全边界文案、people 图夹具补 `memory_category`）；未删除有效测试、未降低断言标准。
- 全量命令（排除 2 条受本地 `.env` 飞书开关影响会挂起的历史 CLI 用例；另有项目配置 1 条原有 deselect）：
  `python -m pytest -q --deselect tests/integrations/feishu/test_runner.py::test_cli_run_feishu_fails_closed_when_disabled --deselect tests/integrations/feishu/test_runner.py::test_cli_run_feishu_rejects_missing_secrets_before_database_or_network`
  **首发结果：1001 passed, 1 skipped（Windows 无符号链接权限）, 3 deselected, 104 warnings in 532.98s**，输出保存于 `backup/r3-baseline/pytest-r3-final2.txt`。
- `python -m compileall -q app migrations tests/web/test_r3_web.py` 通过；隔离临时库 `alembic upgrade head` 后 `alembic check` 输出 `No new upgrade operations detected.`（临时库已删除）。
- 未执行：真实模型 8 例 v4 评测（NOT_MEASURED）、性能规模基准实测、浏览器人工/移动端冒烟（仅有 TestClient/HTML 自动化）、Worker 真实 DB E2E、飞书真实 G-B。

### QA 独立回归（2026-12-22）

- 新增 `tests/web/test_r3_qa_regressions.py`（6 例）：15 个导航入口与移动 5 入口、记录空白/无效类型 400、知识整理页无搜索/非书籍来源拒绝与隐藏、展示页标识与传记详情链接、隐私 unstrict 拒绝普通记录及 `no-store`、重分类保留 `CANDIDATE` 事件时间状态；`tests/db/test_r3_migration.py` 新增待处理知识任务升级门禁测试。
- QA 返修后全量命令同上（排除 2 条受本地 `.env` 影响的历史 Feishu CLI 用例）：**1007 passed, 1 skipped, 3 deselected, 109 warnings in 581.69s**（`backup/r3-baseline/pytest-r3-qa-final.txt`）。
- 额外检查：43 个模板全部编译通过；`uv lock --check` 退出码 0；`compileall` 通过。
- 仍未完成/阻塞项：浏览器人工冒烟、IDE 诊断 0 错误、本地 `.env` 影响的 2 条历史 CLI 测试、当前本地数据库旧状态迁移前清理、性能规模基准。
- **交付检查补充（2026-12-22）**：真实模型 v4 8 例评测随后已完成，结果见 [09-evaluation-report.md](./09-evaluation-report.md) 第 15 节（结构/绑定 100%、CRITICAL=0，但 K04 回退、K06 未解决，有条件通过）。QA 自动化通过不等于版本可发布：**当前交付结论为不可发布（NO-GO）**，上述未执行/阻塞项未关闭前不得标记可发布。
