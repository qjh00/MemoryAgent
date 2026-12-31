# 项目进度

更新日期：2026-12-30
当前阶段：**T28 R3.2 实点交互整改进行中：A1/A2/B/C/D/E 已完成自动化实现与定向回归，F 导出扩展、G 全量回归/浏览器冒烟/迁移演练与发布门禁未完成；整体仍为不可发布（NO-GO）。** 工作区包含 A–E 未提交改动；Alembic head 已随开发分支推进到 `0026_r3_2_people_privacy_fields`，但原开发库迁移演练仍待 G 执行。以下保留 T27 R3 历史状态：**T27 R3 五板块迭代已实现，独立 QA 返修后全量 1007 passed/0 failed，知识 v3/v4 真实配对评测已完成；交付检查结论为不可发布（NO-GO）**。T27 基线 commit `8998a43`，R3 改动均未提交/未打 tag/未部署；T27 当时 Alembic head 为 `0024_r3_ia_foundation`。最新 T28 详情见下方“T28 R3.2”各批次记录与“交付检查与复盘（2026-12-22）”。

> 以下 2026-12-20 及更早记录为历史基线（R2-D、544 passed、0023），保留作为过程证据。

**2026-12-20 pre-existing 回归清理（commit 9a54654）：**
修复 4 个 pre-existing 回归失败，全量回归从 540 passed/4 failed → **544 passed/0 failed**。
- F1 app/cli.py `_demo_init`: APP_ENV=prod 早拒绝（fail-fast）提到 `Settings.from_env()` 之前，修复 prod 环境缺少 MODEL_API_KEY 时 FORBIDDEN 检查永远不被执行的问题
- F2 tests/db/conftest.py + test_v02_legacy_job_matrix.py: 新增 `get_alembic_head()` 动态获取当前最高 revision，2 处硬编码 `"0022_r2_a_more_styles"` 改为 `get_alembic_head()`，修复 Alembic 升到 0023 后 legacy 测试断言失效
- F3/F4 tests/days/test_day_web.py: R2-A 开放深沉+简洁新风格后模板文案（`compare.html` 第 20/36 行）更新，但测试断言停在旧两风格文案（`"暂停幽默/诗意，改用白描/细腻"` 和 `"收起幽默和诗意候选"`），改用部分匹配断言（`"暂停幽默"` + `"改用白描"` / `"已按你的选择"` + `"收起幽默"`）。模板代码无需修改（R2-A 升级正确）。

**2026-12-20 R2-D 传记长文完整交付（已提交 + QA 修复 + Prompt v2）：**
已提交 2 个 commit 共 18 文件 / +2240 行：① `235b82b` ORM（Biography 独立表）+ Alembic 0023 + Service + Workflow + Web 路由 + 49 TDD；② `d5d934f` 侧边栏导航 + DRAFT 编辑保存 + ZIP 导出（传记功能闭环）。本轮 QA 修复 6 文件 / +110/-15（未提交）：③ workflow 层新增 min=2 / max=50 档案数量校验，分别返回 BIOGRAPHY_MIN_TWO_ARCHIVES / BIOGRAPHY_MAX_FIFTY_ARCHIVES；④ service 层 WorkflowResult 失败分流——SECURITY_BLOCKED → BIOGRAPHY_SECURITY_BLOCKED / BUDGET_BLOCKED → BIOGRAPHY_BUDGET_BLOCKED / 其余 → BIOGRAPHY_GENERATE_FAILED；⑤ web/biography.py 前置校验 len<2→422 / len>50→422 + 错误分流（SECURITY→403 / BUDGET→402 / 其余→502）；⑥ schema biography_candidate.py markdown min_length=1→300（对齐 Spec AC-1）。Prompt 迭代：⑦ memory.biography.stage.v1→v2（核心改动：删除"不硬性凑字数"的懒许可 → 明确"最低不少于 400 字"；新增长度展开策略小节：场景化细节 / 衔接过渡句 / 心理外推；新增段落结构引导"至少 3 段"；三层 schema 契约完全不变）；⑧ registry.yaml 新增 v2 active（sha256=22fecd7f…）+ v1 deprecated（sha256=d7880744…）。

QA 阶段（2026-12-20）：独立 QA 发现 2 BLOCKER（AC-3 单档案未拒绝、BR-1 max=50 校验缺失）、3 HIGH（AC-7 跨 owner 返回 502、AC-1 markdown 最低 300 未强制、AC-5 规格偏离）、3 MEDIUM。执行修复后 R2-D 测试从 54→56 passed（新增 2 条边界 TDD）。全量关键模块回归 416 passed（无新回归）。

AI Evals（2026-12-20，qwen3.8-flash）：Prompt v1 10 条结构有效 7/10（70%），3 条 FAIL 全是 markdown 不足 300 字——暴露"懒许可"效应（基线 8/8 全过是因为旧评估脚本只卡 50 字阈值）。Prompt v2 迭代后 10/10 全过，三个 FAIL case 全部救回。output tokens 从 14.5K→34.2K（+136%，预期内），成本从 0.039→0.092 元。关键对比：BIO02（童年-松散）output_tokens 从 464→5067，BIO09（碎片密集-短期）从 1426→1471（过线即过）。三层 schema 契约零事故：10/10 调用都返回正确 schema_version、无额外字段、JSON 可解析。素材覆盖 100%、零元叙述 100%、不确定项保留 ✅（BIO10 通过）。

决策偏离记录：D-2 阶段决策 Biography 独立表方案（方案 A），不修改 CurrentArchive 结构——避免破坏其 source_record_id NOT NULL FK 约束。AC-5/BR-4 原始 Spec 要求"确认后写回 CurrentArchive kind=STAGE_SUMMARY"，实现为独立表方案，属于合理规格偏离（已在 decision-log 记录）。

评估脚本 run_r2d_biography_eval.py 同步更新：markdown 阈值 50→300 对齐 schema；新增 BIO09（碎片密集-短期）+ BIO10（真实 uncertainty_items）两个边界 case；uncertainty_items 从 archives 里取值而非硬编码 []。

遗留问题（非阻断）：① export 路由 GET 无 CSRF 保护（后续迭代改 POST + CSRF）；② service 层 IntegrityError 处理路径隐式（catch 后 raise 明确错误码）；③ BIO08/BIO09 单独重跑验证 markdown 实际阅读质量（不是"够长就行"）。

成本：本轮 AI Evals 约 0.13 元（v1 基线 0.039 + v2 实测 0.092），均在 22:00 后执行。

更新日期：2026-12-19
当前阶段：**v0.3-beta Git tag（25e6c13）已落地；本轮提交 97c3fc3 为纯前端 UI/UX 优化（零 AI/后端改动）。三条 AI Prompt 模块 FACT v5/STYLE v2×4/KNOWLEDGE v3 保持不变，FACT 100%/STYLE 100%/KNOWLEDGE 100% 结构有效率。QA 回归 853 passed / 0 failed / 1 skipped（tests/integrations 飞书 WebSocket hang 为既有环境问题，非本轮引入）。浏览器实测 4 核心页面 + 响应式侧边导航全绿。** 整体仍 NO-GO：GitHub push、KNOWLEDGE v3 盲评（K01/K02/K05）、Worker 真实 DB E2E、飞书完整 G-B、生产部署仍未关闭。

**2026-12-19 UI/UX 优化（DataPilot 风格参考 + inbox 嵌套 form BUG 修复）：** commit `97c3fc3`，6 文件 / +98/-62，零后端/AI/Prompt/依赖/迁移变更。范围：① `app/static/app.css` 升级 CSS 变量（accent 蓝从 #3b6f9f→#2e69f5、阴影拆分 shadow/shadow-lg、新增 `.nav-group-label`/`.card-actions-top` 类、卡片圆角/内边距微调）；② `templates/shell.html` 侧边导航分三组（记录/整理/数据），纯文字无图标（底部移动导航保持 5 平铺链接）；③ `templates/inbox.html` 筛选折叠为 `<details>`（默认关闭）、"下一步：核对已选内容"主按钮置顶、**修复嵌套 form HTML 规范违规 BUG**（filter GET form 和 grant POST form 从父子改为同级兄弟，避免浏览器自动修复导致的 CSRF/提交边界丢失）；④ `templates/library/index.html` 筛选拆分（基础展开/高级折叠）；⑤ `templates/today.html` 压缩说明文字、新增飞书入口引导卡片；⑥ `templates/reviews/detail.html` "确认当前版" 放大加粗、"拒绝草稿"靠右。Dev server 必须停止后 pytest 才能全量跑完（SQLite WAL 锁冲突，是既有约束）。**本轮未新增功能、未改 Prompt/模型/Worker/配置/依赖/迁移、未调用真实模型/飞书、未 commit/tag/push 到 GitHub**。浏览器实测在 1440px 宽视口下侧边导航分组可见、移动端（<672px）自动切换底部导航；收件箱筛选默认折叠、主按钮在列表上方；知识库筛选部分展开部分折叠。详细 QA 结果见下方交付检查报告。

**2026-12-18 STYLE/KNOWLEDGE Prompt v2 契约修复 + 评测脚本硬编码修复：** 新建 5 个 v2 Prompt（4× STYLE + 1× KNOWLEDGE），核心变更：① STYLE 补 `schema_version: "style-candidate-v1"` 字段声明（S01-S08 旧版 8/8 SCHEMA_MISMATCH）；② KNOWLEDGE 补 source 嵌套 JSON 精确结构（title/author/reference/version/location/note）+ tags 字段名约束 + 枚举值前置，禁止平铺顶层或自由发挥（K01-K08 旧版 8/8 FIELD_INVALID）。registry.yaml 从 8 条扩展到 13 条（5 条 v1→deprecated + 5 条 v2→active），SHA-256 精确填入。评测脚本 run_real_evaluation.py 第 147 行 `else "v1"` 硬编码导致 S/K 评测永远用 v1——修复为 `else registry.load_active(prompt_id).version`，这是本轮发现的评测脚本设计缺陷。phase9-full32 32 案两轮评测：旧版（脚本硬锁 S/K v1）STYLE 0%/KNOWLEDGE 0%/FACT 81.25% = ALL 40.625%；新版（修复后读 registry v2）STYLE 100%/KNOWLEDGE 100%/FACT 81.25% = **ALL 90.625%**。FACT 失败类型完全一致（UNKNOWN_OUTCOME 3），**零回归**。指令注入 S07/K07/F14 全部通过。延迟 p50 STYLE 7.0s、KNOWLEDGE 9.3s（旧版 32.0s 全 FIELD_INVALID 是垃圾输出快速拒绝，不是真实推理）。离线测试 880 passed / 0 failed / 1 skipped。SHA-256 审计 13/13 精确匹配。敏感信息扫描 0 命中。额外修复：tests/prompts/test_registry.py 条目数 8→13 + 5 条 v2 SHA 精确断言。评测脚本改动 1 行 + 测试断言同步。总 API 成本约 3 元（旧版被硬锁那次无效，新版有效）。详见本轮 Eval 报告 evaluation/runs/phase9-full32-s2k2-v3-r02.*。



**2026-12-17 代理初评、真实 WEB-SMOKE 与发布文件修复：** ① 按负责人选择生成 `02b-agent-initial-review.csv`：17 候选中建议 15 SUPPORTED、2 PARTIAL（F03 old/new），14 修改后接受、time v3 3 个直接接受；6 个时间语义 NO。**均为代理建议，owner 标签/严重度/真实审核耗时仍待确认，Q13 未批准。** ② 获新批准后执行一次真实网页冒烟：登录→勾选 1 条合成记录→预览确认 bailian/qwen3.8-flash 与精确审批→创建 Job `4dfcfd4c-b96c-47de-b75b-de5d762f5918`→Worker 1 次调用。最终 `FAILED_FINAL/INVALID_OUTPUT`、候选 0；509/3618 tokens、33.875s、2000 预留按 ACTUAL 结算、consumed calls=1。失败页和技术详情正确、无虚假审核链接。**真实链路/结算/失败展示 PASS；成功候选进入 PENDING_REVIEW 的网页路径 NOT_OBSERVED，Task 8 不能记完整成功。** ③ `.gitignore` 改为只忽略根 `/exports/` 并放行 `/app/exports/**`，缓存继续忽略；`app/exports/models.py`、`service.py` 已可见，**未 git add/commit**。④ 固定目录 0016→0018 旧列逐值比较、1 条 LEGACY 保留、备份隔离恢复、完整性/外键检查通过；全新 0018 删除清单重放演练此前通过。均非真实个人库或生产 RPO/RTO。

**2026-12-17 人工评审准备与合成交付演练：** ① `evaluation/annotation/20261217-v02-human-review/` 生成 5 份 UTF-8 BOM CSV：8 条建议重要事实、17 个真实候选、1 个 UNKNOWN、11 项 Q13 待批参数；所有候选 `review_status=NOT_REVIEWED`，代理建议不是金标。既有 10 行双臂 CSV 未覆盖。② 迁移/备份/旧任务相关 pytest **22 passed in 47.06s**。③ 全新合成 0018 库经 CLI 等价服务完成 3 条记录、1 条删除、备份、验证、隔离恢复和删除清单重放：integrity=ok、FK=0、恢复后 2 条可见/目标删除生效、未切换生产；小样本 wall-clock 约 0.166s/0.470s，不是生产 RPO/RTO。证据在 `backup/delivery-drills/20261217-synthetic-restore/drill-summary.json`。④ 候选工件 r2 含 421 个文件，逐文件 SHA-256 复核 0 错误、无原始数据库/.env/缓存；副本导入通过，迁移+旧任务+备份 **21 passed in 56.68s**。**发布阻断仍在：`.gitignore` 的 `exports/` 误忽略 `app/exports/models.py`、`service.py`，直接 Git clone 不完整；v0.2 未提交/tag。真实 WEB-SMOKE 未执行，正式/真实目标库未读取、未升级。** 工件只是本地白名单候选，不是 release commit。

**2026-12-17 time 最小契约探针完成：** 经负责人批准 INFERRED 语义、最多 6 次/6 元及失败停止整批，在隔离 backup 中保持 event_key-only v2 不变，仅给 v3 追加 time 枚举/date/uncertainty/示例。离线先红后绿，c01 实际 v2/v3 各 3 次、共 6 次，全部传输成功、无重试/UNKNOWN/NOT_RUN；正式评分器 v2 结构/绑定有效 **1/3**、v3 **3/3**，v3 三案 time 另核对均符合批准语义，event_key 未回归。已知 usage 参考费用合计约 0.0449932 元。独立只读复核 PASS、AC-4 4/5；指出的跨臂停止、run_id 查重和末案状态缺口已修复，离线测试 **9 passed**，未再联网。**限制：每案一次、F01/F03/F04 已参与示例调优，不是 held-out，也不是 statement/证据支持/接受率的人工语义通过；正式 Prompt/注册表/schema/评分器未改。** 详见 `docs/09-evaluation-report.md` 12.8。

**2026-12-17 v0.2 交付复核：** 已按增量 SpecDD/13 项 AC、Task 8/9/10、r19 JUnit、新旧双臂与 event-key JSON、R7/R8 和迁移证据重新核对。工程基线 r19 为 **874 passed/0 failed/1 skipped/1 deselected**，独立解析 JUnit 为 875 tests/0 failures/0 errors/1 skipped；八个真实 run/scored 文件 SHA-256 与汇总一致。AC-1—AC-11 仅在各自注明的自动化、合成迁移、人工页面或故障注入范围内关闭；AC-12 仅执行留证 pass，AC-13 人工语义/严重度/接受率仍 pending，Task 8 blocked。**版本结论：NO-GO、未发布；建议先返回 AI 契约 SpecDD/开发与评估阶段，而非开始 R2 新功能。** 已同步 README、PRD R1c 需求池、开发计划、架构、用户/部署说明、测试/Evals、版本矩阵和复盘；未改业务代码、Prompt、schema、评分阈值，未重跑全量或调用模型。当前 `pyproject.toml` 仍 0.1.0，v0.2 代码未 commit/tag/push；旧 `b8271c1` 缺少被忽略的 `app/exports/`，不是完整回滚工件。正式库迁移、真实恢复、公开 LICENSE/SBOM/隐私清单和生产部署仍未批准/未验证。详见 `docs/specs/V02-real-model-loop-spec.md` 与 `docs/deployment.md` 6.4。

**2026-12-17 event_key 受控探针：** 用户批准 v1/v2 各最多 5 次、合计 10 元；实际 v1 5 次（F05 UNKNOWN）、v2 4 次（F04 UNKNOWN，F05 NOT_RUN），共 9 次。隔离 v2 仅在 v1 末尾追加 event_key 必填/唯一规则，SHA-256 `382117EF…C9E20`，正式 prompts/schema/workflow/评分器均未改。v1 已返回候选 4/4 缺 event_key；v2 3/3 补齐且无重复。v2 F02 通过完整 schema、record/hash 和证据偏移，可进入 PENDING_REVIEW；F01/F03 仍有 time precision/uncertainty 错误。评分：v1 0/5 valid，v2 1/4 executed（transport 内 1/3）；分母不同且 n=1，不能宣称整体准确率提升 25 个百分点或成本下降。已知 usage 参考费用 v1 0.0368498 元、v2 0.0214330 元，两个 UNKNOWN 均无 usage。证据见 `evaluation/runs/20261217-eventkey-probe-*` 和 `docs/09-evaluation-report.md` 12.7。

**2026-12-17 F01—F05 新旧双臂真实运行：** 用户批准共 10 次、两臂人工费用上限 10 元、保存合成原始返回。旧 `dualarm-old-b8271c1-c01`：4 次传输成功、F05 60.750s UNKNOWN；新 `dualarm-new-r19-c01`：5 次传输成功。两版结构/绑定有效和可进入审核任务均 **0/5**；旧传输成功内 0/4、新 0/5。主要错误为缺少必填 `event_key`、time 枚举非法及新版一个额外 `candidate_id`；Prompt v1 未描述 event_key/完整枚举，是待受控验证的契约线索，未擅自改 Prompt 或放宽 schema。所有已返回证据的 record_id/偏移/逐字 quote 独立核对匹配；新版 F05 拆出三个事件，但不等于语义通过。旧已知 usage 1,870 input/12,223 output，估算 0.0344981 元；新 2,338/14,595，估算 0.0412769 元；旧 F05 usage/账单未知。n=1/案，不宣称延迟、稳定性、成本或质量显著改善/退化。run/scored JSON、10 行评审 CSV 和 SHA-256 已保存，报告见 `docs/09-evaluation-report.md` 12.6；密钥扫描未发现泄露。AC-12 pass 仅指按批准执行留证，AC-13 人工语义部分 pending，Q13/整体仍 NO-GO。

**2026-12-17 新旧 AI Evals 实测：** 核对 `b8271c1` 与当前工作区，六个 Prompt 正文/注册表、冻结 32 集和 `run_evaluation.py` 均未改变；名义模型均为 qwen3.8-flash，但没有两版真实模型输出可比较。开发前基线 JUnit 721 tests/0 failures/0 errors/1 skipped；当前 r19 875 tests/0 failures/0 errors/1 skipped。从旧 JUnit 提取 219 个 AI 核心同名节点，当前复跑 218 passed+1 skipped；逐节点比较后，将 5 个测试源码已改的 real-eval 节点剔出严格配对，剩余 214 节点两版均 213 passed+1 skipped、状态变化 0。旧 12 个评估器测试在 `backup/ai-evals-20261217/old-b8271c1` 独立复跑 12 passed；旧 Git 树缺少被忽略的 `app/exports/`，未伪造完整旧版运行。旧 worktree 的换行转换导致 Prompt/数据集 hash 失败，仅在该隔离副本恢复 Git blob 原始字节后通过；主工作区未改。当前评估器全套 30 passed。两版对同一 NOT_RUN 清单的 summary/scope/Q13 文案完全一致，均为 executed=0、rate=null。本轮未改业务代码/Prompt/数据集/评分阈值，未读取 `.env`/真实库/私人备份，真实模型调用和新增费用均为 0。详见 `docs/09-evaluation-report.md` 第 12 节及 `docs/test-results/2026-12-17-ai-evals-*.xml`。
历史 R1b 状态：T08—T15 已按各自范围通过；T15 为负责人确认的**限定范围通过**（合成备份/隔离恢复/旧备份防复活，当时全量 668 passed），每日调度、持续第二位置、真实 RPO/RTO、生产切换与 E04 整体仍未完成。**负责人当时明确“T16 通过，先不进行后续任务”**；后续 T17—T23、第八/九/十阶段按新指令推进，详见各顶部记录。本轮负责人选择暂不写 F 盘、暂不安装每日计划任务。其余 T08—T23 接受/批准项和待确认项见 `docs/decision-log.md` 三之二；T19/T21/T23、Q07、Q10、T15 和 UX-Q08 的整改已完成。**T16 最终全量：668 passed，0 failed，1 skipped，1 deselected，69 warnings in 206.24s（2026-12-15，含 T16 隐私页断言；与 T15 用例总数相同）**；此前 T08—T23 基线为 640 passed。此前第一次 636 passed/4 failed（POST 预提交干扰提交故障注入、隐私页旧断言、表单过期与闲置锁冲突），第二次 638 passed/2 failed（POST 的 `last_seen_at` 待提交修改阻断删除前备份）；最终改为仅 GET/HEAD 页面访问续期、POST 不写活跃时间，删除备份/锁/提交故障联合 19 passed 后第三次全量通过。并行写入期间还出现过日审核 `_notice_text` 漏参导致 9 个 500，已修复并复跑 days 17 passed。已验证 T21 补建 Web 3 passed、T23 建议 Web 4 passed/相关组合 9 passed、Q07 专项 4 passed/Q07+预算 8 passed，并完成一次约 454×756 窄屏 Chromium 核心流程。最终静态复核：Python compileall（app/migrations/tests）通过；使用 `app.web.templates.create_templates` 注册真实过滤器后 **32 个 Jinja 模板全部编译通过**；`uv lock --check` 通过；临时新库 head=`0016_knowledge_input_hash`，`alembic check` 无新操作；GetDiagnostics 为 0。桌面/真机/读屏、连续下一条的真实浏览器点击、真实模型/飞书/恢复和生产发布仍未完成；独立审查无结论。真实模型/飞书/部署/发布仍须单独授权。

**2026-12-16 AC-4/AC-6 多进程与崩溃恢复专项完成（r19）：** 产品代码只修改 `app/jobs/worker.py`；新增 `tests/jobs/test_v02_ac46_multiprocess_recovery.py`。SHA-256 核对确认 `app/budget/service.py`、`app/jobs/service.py` 与 `backup/ac46-recovery-20261216-231706/` 中专项前副本完全一致，无净修改、无新增迁移或依赖。修复两类真实竞态：①候选 ID 扫描后 reload 到他人 RUNNING，旧领取 CAS 误把新状态当旧值并抢租；现将领取条件再次限定 QUEUED/FAILED_RETRYABLE 和 available_at。②恢复先把 call 结为 ESTIMATED，旧 worker 持 PENDING/v0 晚到真实 usage 时 CAS 冲突回滚；现先回滚旧快照，再由独立事务重读并最多重试 3 次。另完成过期租约禁止续租、CANCEL_REQUESTED 过期恢复、恢复权精确 CAS、重复恢复零重复通知/释放、handler 前失租退款及业务 UNKNOWN 不被晚到成功覆盖。真实证据包括 4 进程、子进程 `os._exit(23)`、确定性线程交错和 10 线程预算竞争；旧实现均保留失败/反证记录，未删除或弱化断言。运行方式：设置 `PYTHONUTF8=1`、`APP_ENV=test`、`MEMORY_AGENT_MODEL_RUNTIME=fake`，使用 `.\.venv\Scripts\python.exe -m pytest tests/jobs/test_v02_ac46_multiprocess_recovery.py -q --tb=short`；定向组合 125 passed，r19 全量 874 passed/0 failed/1 skipped/1 deselected，340.75s。JUnit 与 SHA-256 见 `docs/test-results/2026-12-16-v02-ac46-multiprocess-recovery-r19-junit.xml` 和顶部测试计划。R8 fresh review 首轮发现上述结算版本问题，修复后复验无阻断项；reviewer 未运行 pytest。未调用真实模型、未读取 `.env`/真实库/备份，未 commit/push。限制：不承诺 send 后任意暂停绝对 exactly-once，机器/磁盘故障、持续 SQLite busy、3 次后仍冲突和多实例时钟漂移未覆盖；整体仍 NO-GO。

**2026-12-16 R2 返工更正：** 全新 Reviewer 指出 `run_alembic` 只支持 upgrade，此前“0018→0016 往返”实际为空操作；同时 A=4000/reserved=2000/max=4000 是超额而非等值，other grant 的聚合余额不能证明归属。已增加真实 downgrade action 与 `alembic_version` 持久化断言，修正 `test_migrations.py` 同样漏传 action 的调用；旧任务快照改为 0016 全列并纳入 FactRun/Candidate。AC-5 新增 A=2000 且 consumed+reserved=4000 的真正等值用例、other Job 自身计数快照及真实候选 finalize。定向组合 12 passed、`tests/db` 56 passed。BudgetUsage 仍是 policy 级聚合，无 grant 级原子归属约束；未为此新增迁移。r6 全量 778 passed 保留为历史结果，但不作为有效 downgrade 证据；r7 已重跑为 779 passed/0 failed/1 skipped/1 deselected、370.68s，R3 静态复核 PASS，详见 review.md。

**2026-12-16 R1 遗留修复完成（后被 R2 部分纠正）：** 修改前工作区补丁、15 个未跟踪文件和规格/Review 已保存至 `backup/v02-pre-remediation-20261216-124111/`，r5 JUnit SHA-256 记录在该目录 manifest；未创建 commit。I-1 已把 consumed+reserved 总占用条件加入预留转换的同一 UPDATE，修复前失败用例为 `DID NOT RAISE BudgetError`，修复后相关 18 passed；I-2 补齐 AC-5 恰好/低于上限、无成功项和其他 grant 预留哨兵，恢复模块 10 passed；I-3 新增 0016 旧任务矩阵并验证快照、续跑、过期恢复、终局不重放和旧 real 零调用，`tests/db` 56 passed。未新增迁移、依赖、Prompt 或模型参数；r6 全量 **778 passed、0 failed、1 skipped、1 deselected，555.38s**（JUnit 779 tests/0 failures/0 errors/1 skipped），33 模板与全新库 `alembic check` 通过。

**2026-12-16 正式独立 Review：** 快照 `review-4386f02a-f40c-46c8-90af-4f8559a90864`，原生报告 46 files/1 finding，详见 `.trae/specs/v0.2-real-model-loop/review.md`。F1 为 minor、1/2 分歧：服务层 `consume_reserved` 未直接检查 consumed+reserved，隔离探针可复现，但另一名验证者认为当前 Worker 租约写事务下不可达；未证明当前标准路径发生超额外发。AC-5/AC-7 的严格场景证据需继续映射，AC-9 人工评分、AC-12/13 真实执行与诊断仍阻塞。

**2026-12-16 v0.2 实现切片与实测（最终 r5 全量 769 passed）：** 已新增 `MODEL_RUNTIME_MODE=fake|real`（默认 fake、test 强制 fake、real 仅 dev 且必须显式开关/key/base URL/model）、Web/Worker 身份一致性检查、0017 精确外发审批表与 CLI、0018 调用 output 预留/实际结算字段；预览/确认/建任务/Worker 派发复核审批 owner、policy、provider/model/action、记录集合、content hash、期限和次数。新调用先冻结 E，usage 缺失保留 E 且 input/output 未知，只有确定未发送才退款；重复结算与“估算后补 actual”按版本 CAS 幂等，UNKNOWN 不退款不重放。Worker 在每次新调用前复核总 consumed+reserved，超额保留成功候选并停止后续 item；过期恢复补结算已有 usage 但不重放。任务页覆盖 QUEUED/RUNNING/RETRYABLE/FINAL/PARTIAL/BUDGET/SECURITY/UNKNOWN/CANCELLED/SUCCEEDED 文案、原话/候选出口及 input/output/结算详情。评估器已完成默认不保存 raw、显式 `--store-raw-response` 才保存、冻结 SHA256 和五案例白名单、length→OUTPUT_TRUNCATED；评估定向 **25 passed**。

真实过程与偏差保留：首轮全量 **729 passed、24 failed、1 skipped、1 deselected**；23 个失败来自备份 CURRENT_REVISION 仍固定 0016，另 1 个是冒烟审批复用视图缺 status。已更新备份 head 至 0018、修正视图，并把唯一旧备份版本断言从 0016 更新为 0018（该断言验证清单记录当前 head，不是放宽业务安全预期）。随后备份/删除/E2E/结算组合 **60 passed、1 failed**，剩余同源旧断言修正后，相关 **16 passed**；授权+任务定向最终 **70 passed**，迁移旧预算保留测试 **1 passed**。还修正了确认时自身审批次数、PREVIEW 不占审批额度、Worker 消耗转换 SQL 总额条件、历史 grant 固定原 policy、NOT_SENT 不计 input 缺失等复核问题。测试夹具的外键、预算批量上限和时序错误均与功能红灯分开处理，未记为功能复现。真实模型、真实费用、浏览器人工评分、独立 Review 和正式库迁移均未执行；不能把 fake 测试通过解释为真实供应商契约或质量达标。

**2026-12-16 第二轮只读复核后的加固：** 含首轮 Review 修复的一轮全量实测 **765 passed、0 failed、1 skipped、1 deselected，357.33s**，JUnit 为 `2026-12-16-v02-implementation-final-r3-junit.xml`。随后补 Web 外发范围/Token 明示与伪造字段、跨 owner/重复 ID/旧 real grant 拒绝、真实旧 ModelCall 迁移链，并修复四个真实缺口：①失去租约后晚到 actual usage 不补结算；②ESTIMATED 后确定未发送漏退款；③旧 Job 快照可重复释放并挪用其他预留，现按 released+attempt 条件原子认领；④0017 在已有 job 引用 model_grant 时因 RESTRICT 无法 DROP 父表，现迁移连接临时关外键并在提交前 `foreign_key_check`，运行时仍开启。相关定向：审批 8 passed、`tests/jobs` 29 passed、迁移 5 passed、结算/恢复/迁移组合 18 passed；全新库 `alembic check` 无漂移。最终 r5 全量 **769 passed、0 failed、1 skipped、1 deselected，580.85s**（JUnit 770 tests/0 failures/0 errors/1 skipped，suite 580.659s），报告 `2026-12-16-v02-implementation-final-r5-junit.xml`；compileall、33 模板、head 0018、全新库 check 和 diff whitespace 通过。多进程真实竞态和崩溃注入仍未验证。

**2026-12-16 v0.2 增量 SpecDD、技术方案与开发前基线已完成，等待方案确认：** 负责人已批准 Q-V02-1（WEB-SMOKE-01 最多 1 次/1 尝试、人工上限 1 元）、Q-V02-2（F01—F05 最多 5 次、5 元）、Q-V02-3（保存这 5 条合成 raw response）、Q-V02-4（负责人完成人工盲评）和 Q-V02-5（本地 Git 基线）。完整需求、13 项 AC、任务测试要求、最小技术方案、影响/回滚见 `.trae/specs/v0.2-real-model-loop/`。本轮只读核查架构与代码，未改业务实现、未调用真实模型。开发前实测默认全量 **720 passed、1 skipped、1 deselected、0 failed，194.20s**，JUnit `docs/test-results/2026-12-16-v02-design-baseline-junit.xml`（721 tests/0 failures/0 errors/1 skipped，suite time 190.873s）；Alembic head=0016。已建立本地 Git：规划基线 `d7f2af9`、安全元数据补充 `b8271c1`、技术方案 `bbffb54`，未 push；`.env`、data/backup、ZIP、PDF、虚拟环境和真实运行数据未纳入。AI 独立集仍未执行，无新增模型费用；HTTP/AI 性能与质量无新基线。

**2026-12-15 第十阶段交付文档、干净环境复现与发布前检查已完成；公开结论 NO-GO，等待负责人审核：** 重写 README，新增 `docs/USER-GUIDE.md`、`10-architecture-delivery.md`、`10-test-report.md`、`10-project-retrospective.md`、`10-release-checklist.md`，扩充 `docs/deployment.md`。全新 `data/phase10-cleanroom/venv` 按 uv.lock 安装 44 包，全新 SQLite 迁移到 0016/33 表，8899 端口健康检查和登录页通过；干净环境核心 44 passed，完整 **720 passed、1 skipped、1 deselected、248.36s**，JUnit 已脱敏主机名保存。发布检查发现根目录 1 个导出 ZIP 待确认、2 份外部 PDF 授权未知、LICENSE 缺失、SBOM 未做、本机绝对路径/内部过程文档需决定公开边界；`.env`/data/backup 等不得公开。已在 `.gitignore` 增加导出 ZIP、两份 PDF、.screenshots 和 .trae 排除规则，但未删除或移动原件。**未执行 git init/add/commit、GitHub 上传、云部署或公开发布。**

**2026-12-15 第九阶段 AI 效果评估体系已建立，真实独立集成绩与 Q13 达标判定仍未完成：** 新建 `evaluation/datasets/phase9_independent_v1.json`（32 条虚构独立候选金标：事实 16、风格 8、知识 8，SHA-256 `63ecde70…c78e78`）、离线结构/证据/版本评分器、获批后真实模型执行器、全量盲评表生成器和人工标注 schema；评估工具最终 **12 passed**（含精确案例白名单），NOT_RUN 明确为 null 而非 0 分。`docs/09-evaluation-report.md` 已补目标、来源/独立性、标注规范、AI-01—19 口径、B0/B1/C/C+/P2/Judge 基线、Prompt/模型参数、执行命令、历史 E06 3 次真实调用与费用/失败复盘、错误分类、Judge 校准条件和限制。本轮真实模型调用与新增费用均为 0；独立集 0 次执行、语义指标未测量，不能宣称达到质量目标。Q13 阈值/样本量、Q15 政策、下一轮模型/数据 hash/调用上限/预算和原始正文保存仍需负责人批准。另按负责人决定实现知识 q 去空白后最多 200 字：200 通过、201 在旧实现复现未拦截后改为 `KNOWLEDGE_QUERY_TOO_LONG`/400，知识+搜索 **63 passed**；分页和 source/tag 长度未擅自改。最终默认全量 **720 passed、0 failed、1 skipped、1 deselected、179.95s**，JUnit 已保存 `docs/test-results/2026-12-15-phase9-final-junit.xml`；compileall、6 个 Prompt hash 校验和 IDE 诊断通过。随后负责人批准 F01—F05 最多 5 次、5 元人工上限、仅保存这 5 条 raw response，Q13 数值阈值基线后再定；但当前无 `MODEL_API_KEY` 且调用开关关闭，实验仍未执行，完整 32 条也未批准外发。

**2026-12-15 第八阶段质量与安全验收基线、批准修复与补测已完成（外部/人工验收仍未关闭）：** PRD 覆盖矩阵、T17—T23 状态、实际命令/环境/数字、未执行原因和 F8-1—F8-6 方案已写入 `docs/08-test-plan.md`。基线默认全量 **694 passed、290.12s**，模型/Worker/飞书/错误/搜索/原文专项 **100 passed**。负责人批准 F8-1 后，仅将知识标签 `KNOWLEDGE_NOT_FOUND` 从 400 改为 404，并完成安全负向、飞书客户端、超时恢复 E2E 与资源边界补测。**最终默认全量 708 passed、0 failed、1 skipped、1 deselected、223.55s**；受影响 5 模块首批 49 passed，随后来源/标签/事件完整矩阵与重复提交 2 条单测通过并纳入全量；离线 SDK **1 passed、709 deselected、37.23s**。较基线新增 14 项均通过，未放宽既有断言。知识 q 当时仍待决策（同日稍后已批准并实现 200 字，见顶部第九阶段记录）；分页/Q11、并发/全站权限矩阵、真实飞书/模型/迁移恢复仍未关闭。最终 JUnit 已保存 `docs/test-results/2026-12-15-phase8-final-junit.xml`。T17/T18—T23 未因“验收”指令自动变成整体通过。另如实记录一次隔离探针配置失误：服务 SELECT 曾指向默认库但未写入，默认库修改时间未变，详见测试计划“探针操作留痕”。

**2026-12-15 局部体验简化（因 T17—T23 尚未全部达到最终验收条件，执行 UX 优化分支；不是系统质量与安全专项验收）：** 问题定位为信息层级与状态反馈，而非配色：知识库高级筛选/新建/来源编辑全部展开，AI 空待办和标签各占大卡，技术状态与长说明挤占正文；日审核统计、版本哈希和重复导航说明噪音较多；两页 `page_title` 缺失；错误页把筛选日期问题误写成“知识条目未保存”并直接暴露代码；另发现 `list_knowledge()` 的 `tag` 查询参数被后续循环覆盖，导致输入框显示模型对象、高级筛选误展开。实际仅改 `templates/knowledge/list.html`、`templates/days/compare.html`、`templates/error.html`、`app/static/app.css`、`templates/base.html`、`app/web/knowledge.py`、`app/web/day_review.py` 及对应 Web 测试：常用筛选保留，高级筛选/新建/来源/事件关联/技术信息默认收起，高级条件生效或关联失效时展开；AI 建议来源值可选展开，空待办缩为一行，扫描常驻；保留全部 POST 字段、CSRF、owner、状态码、风险确认和业务规则；两页补标题，错误页提供简短原因与返回入口，错误码/请求 ID 收进技术详情。新增回归先在旧实现复现空标题、折叠缺失、空状态冗长和错误页误导；筛选作用域回归在完整建议/标签/相似数据路径下验证。定向知识+日审核+外壳最终 **42 passed**，错误页补充后知识+外壳 **27 passed**，模板 33 编译、compileall 与 IDE 诊断 0。真实 Chromium（630px 窄窗口、合成库）实测：筛选卡约 801→399px、页面约 4133→3146px（前后卡片结构不同，未做严格同布局性能对照，仅作体积参考）；Enter 可展开/收起，标签筛选值正确回填且空结果正常；空库 AI 卡约 166px、扫描可用；错误页无代码外露、可返回；日审核关键确认可见，空日期/错误页无横向溢出、重复 ID、未标注输入或空按钮，控制台无错误。**未实测**：桌面宽屏、真机/读屏、完整键盘全流程、慢速加载/提交中状态、跨浏览器视觉；传统整页提交未新增加载组件。最终默认全量 **694 passed、0 failed、1 skipped、1 deselected、69 warnings in 168.82s**；JUnit `F:\caches\temp\memory-agent-ux-simplify-junit.xml`：695 tests、0 failures、0 errors、1 skipped、suite time 168.700。唯一 skip 为 Windows 无创建符号链接权限；未运行真实飞书/模型。未改迁移、提示词、依赖或正式库，未提交/推送。

**2026-12-15 睡前批准的 T18—T23 整改已完成实现与自测，等待负责人最终人工验收：** 按 `.trae/specs/T18-T23-acceptance-remediation/` 的 AC-1—AC-8 执行，七项功能均先补 Web/服务回归再改实现（部分测试首次失败为缺少导入/路由等测试设置问题，修正后得到真实旧功能失败证据，未把设置错误算作功能复现）。**首轮**默认全量 **683 passed，0 failed，1 skipped，1 deselected，69 warnings in 232.72s**；独立 R1/R2 后又修复旧批次伪造采用、风格/日审核幂等绑定、非法建议类型、档案与知识搜索异常来源 owner 防御，**I-6 后最终代码全量：690 passed、0 failed、1 skipped、1 deselected、69 warnings in 175.92s**（JUnit 691 tests/0 failure/0 error/1 skipped，开跑后未改业务或测试代码）；离线 `-m sdk` 最终 **1 passed, 691 deselected**；Python compileall 与 33 个 Jinja 模板编译通过，IDE 诊断无错误。新增覆盖：T19 混合有无候选队列/原话出口/伪造 POST；T18 两个采用入口替换确认、失败文本回填、最新批次与旧候选提醒；已有知识条目锁 kind；人物正文编辑同事务 STALE、知识 hash 筛选与改名；LATER 建议、AI 标签独立审核、常驻扫描；档案反向关联与过期提醒；知识类型/origin 修正及 CSRF/owner 负向。浏览器使用全新临时合成库和 127.0.0.1:8876 实测：T19 计数与下一条、无候选出口，T18 风格区，T22 建议/标签/扫描/类型表单，T20 改名，T23 档案反向知识/备注/跳转聚焦均 PASS；未做真实模型/飞书/ZIP 下载/删除/备份、跨浏览器/读屏/真机验收。无新增迁移，未修改正式数据库，未调用真实外部模型，未提交/推送。独立 R1/R2 的 F1—F7 均已关闭，R3 最终 **pass**：CP-R1—R8 全部通过，CP-U1 为 1.5/2；详见 `.trae/specs/T18-T23-acceptance-remediation/review.md`。该结论不替代负责人逐页验收，也不关闭真实外部服务和生产验收边界。

**2026-12-15 T17—T23 再次验收复核（只检测，未改业务代码、未读取真实数据库、未调用真实模型/飞书）：** 当前代码单次默认全量 **668 passed，0 failed，1 skipped，1 deselected，69 warnings in 286.08s**；随后显式运行 `-m sdk` **1 passed，669 deselected**（离线官方 SDK 事件对象契约，未连接飞书）。分组 JUnit 统计：R1a E2E 2、R1b E2E 2、风格 13、日审核 17、人物 6、知识 24、导出 14、删除 26、备份 16、安全相关映射 20，均 0 failed；跳过仍为 Windows 符号链接权限。除既有待人工验收/外部实验边界外，本轮隔离 Web/服务探针新确认以下未覆盖缺口，**T18—T23 不能据此直接判为全部验收通过**：① T18 已有不同审核草稿时，`POST /styles/{id}/adopt` 无 `acknowledge_replace` 的正常网页表单实测 409、候选仍 PENDING；手动补 `acknowledge_replace=yes` 才 303/ADOPTED，而 `templates/styles/list.html` 无该确认字段。② T19 同天一条有事实候选、一条无候选时，确认第一条后“下一条”到第二条，但页面无确认/稍后/丢弃表单，`later` POST 实测 409，待处理仍为 1，队列不能继续；既有连续下一条测试两条均有候选，未覆盖此混合情况。③ T20 经 `RecordUpdateService.update_text` 真实修改原话后，PersonMention 仍为 CONFIRMED；`PersonService.filter_records` 因 content_hash 不匹配返回 0，显式 `refresh_stale()` 后才 STALE，说明筛选未误收但状态自动维护缺失。④ T22 建议 decide 为 LATER 后，`list_for_owner()` 默认只查 PENDING，实测待处理列表为 0、库内 LATER 为 1，Web 无再次处理入口。⑤ T22 无建议且无相似提示时，“重新扫描完全相同的规范化正文”表单被 `{% if suggestions or similarities %}` 整体隐藏，真实 GET `/knowledge` 不含 scan action；首次扫描入口不可达。⑥ T23 知识搜索的 person_id 条件只检查 `PersonMention.status=CONFIRMED`，未像记忆库/人物服务一样校验 content_hash；同一编辑后探针中知识人物筛选仍返回 1，而人物服务和档案库均返回 0。⑦ T23 知识页可显示关联并跳档案，但档案详情模板/路由没有反向知识关联列表，尚未满足 PRD“打开任一对象可看到关联并跳转双方来源”的完整双向查看。⑧ T18 规格要求重新生成前提示“旧候选仍未采用，继续将保留历史但只展示最新批次”，模板和授权预览未找到该提示；日审核实际展示全部 PENDING/EDITED 候选，与“只展示最新批次”措辞也需产品确认。⑨ T21/T19 联动：通过正式 `CaptureService.update_metadata` 将已有 KnowledgeItem 的来源记录由 KNOWLEDGE 改为 MEMORY 后，实测 KnowledgeItem 仍为 1、知识搜索仍返回 1，同时该记录进入 `DaySelectionService.record_ids_for_day`，同一内容同时留在知识区和人生记忆审核队列；分类变更与知识/档案边界未联动。⑩ 静态核对另发现：KnowledgeItem 的类型/origin 无独立人工修正路由，只能在 AI 建议接受/编辑时改变；接受建议后未勾选的 AI 标签虽按规格保持 CANDIDATE，但建议从 PENDING 列表消失后，页面没有再次确认/拒绝这些标签的入口（已有删除标签 POST 路由但模板未使用）。⑪ 已确认人物在页面上只有“撤回为稍后”，没有再次改名入口；首次确认时可改名，解除单条来源关联可用。⑩⑪是否属于首版必须补齐的纠错闭环，待负责人确认，不直接认定为越权或数据错误。以上应先补失败回归再修复；本轮未修改实现，未替负责人作出通过/豁免决定。T17 的真实 E01/E02/E04/E09/E10、完整 UX、真实模型质量/费用、生产迁移/调度/公网发布仍未关闭。

**2026-12-15 T16 复核完成：负责人明确“T16 通过，先不进行后续任务”；最终全量 668 passed，0 failed。** 隐私页现从真实配置显示约多少分钟锁定、7 天绝对期限不延长，并明确当前只有控制台日志、日志文件 90 天清理未启用。安全＋闲置锁定 18 passed；以 60 秒阈值启动 T10 演示库，浏览器 65 秒无操作后访问 `/search?q=T10` 实际到 `/unlock?next=%2Fsearch`，搜索词未泄漏；密码解锁后只回 `/search`，不重放查询/POST。未做错误密码锁定、多标签、键盘/读屏、真实外部通知、公网威胁或完整 E09；最终全量 668 passed，0 failed。

**2026-12-15 T15 旧备份防复活补强：负责人已确认限定范围通过；最终全量 668 passed。** 发现原有“先删除再备份”用例不足以证明旧备份正文不复活，新增“删除前备份（直接确认含正文）→RECORD/ARCHIVE 删除→恢复旧备份→重放后发清单”用例并通过。全新 `t15-restore-demo.sqlite3` 的真实 CLI 备份 `36213fbb-4038-40da-9c85-6ab099a2f96f` 已恢复到 `backup/drills/t15-20261215/isolated`，records=2/visible=1/production_switched=false；独立查询确认删除正文未复活、仅删档案的原话保留、档案为 0、integrity=ok、外键违规 0，报告无正文。修正 T15 文档：当前 head 为 0016；无 allow_missing_manifest 旁路；报告不做与当前生产库逐记录 hash 对比。本轮不写 F 盘、不安装调度，E04 整体/真实 RPO/RTO/生产切换仍未验收。

**2026-12-15 T14 再次删除/备份路径修复：负责人已明确“T14 通过”；最终全量 667 passed。** 固定预览键导致同日新增后第二次删除重放旧操作，新测试先红灯；现两个 Web 删除预览入口均使用随机隐藏键，同表单重放仍幂等。另修复 `data/demo` 数据库默认备份误落 `data/demo/backup/`，现未显式配置时统一项目根 `backup/`，隔离测试仍可覆盖目录。独立 `t14-deletion-demo.sqlite3` 含 ARCHIVE/RECORD/DAY 三条合成记录和 READY 旧导出 `3786a620-1a47-4137-9c93-33a4d355e90a`；Chromium 仅打开 ARCHIVE 确认页，显示 1 记录/1 档案、仅删档案且无溢出，未替用户确认删除。恢复重放/真实 E04 留 T15；不承诺 WAL/旧备份/外部平台/本机 ZIP 彻底擦除。

**2026-12-15 T13 再次导出修复：负责人已明确“T13 通过”；最终全量 665 passed，0 failed，1 skipped，1 deselected，64 warnings in 200.62s。** 原预览固定 `export-<scope hash>`，服务层永久幂等导致同范围下载后再次导出只返回旧 DOWNLOADED 任务。新测试先复现相同 key，再改为每次预览随机 `web-export-...` 并隐藏；同表单重放仍同任务，新预览创建新任务，同键异范围仍拒绝。“我的”增加数据导出入口，导出三页补标题。32 模板、compileall、uv lock 通过；Chromium 已预览 2026-12-14：5 条、1 正式版/4 仅原话、知识 0，内部键不可见、无横向溢出。未替用户生成或下载 ZIP；未做 E10 真实迁移/跨平台恢复。

**2026-12-14 T12 导航补齐：负责人已于 2026-12-15 明确“T12 通过”；最终全量 664 passed，0 failed，1 skipped，1 deselected，63 warnings in 195.69s。** `/calendar` 从“尚未接入”占位改为最近未删除记录日的 303 入口，空库按 UTC+8 跳今天；日视图增加前后日期（保留 status）、最近记录日和档案库链接，“我的”增加档案库入口。首次把字符串 `record_date` 当 date 调用 `.isoformat()` 造成 500，已定位修复并移除临时调试；最终导航/shell/days 27 passed。演示库只读确认原有两候选仍 DRAFT、0 archive，未替用户改状态；另增 T12 专用 CONFIRMED/LATER/REJECTED 三条。Chromium 验证当天 5 条及计数一致，默认档案库仅 1 条已确认，`q=合成公园` 命中、仅存在于稍后草稿的“合成书店”为 0，无横向溢出。未做月历、语义检索或性能容量测试。

**2026-12-14 T11 复核前幂等/文案修复：负责人已明确“T11 通过”；最终全量 663 passed，0 failed，1 skipped，1 deselected，61 warnings in 218.67s。** 完整网页表单首次确认 303 后，同 version=1、同 confirm_key、同正文重放曾实际 409；根因是 archive.draft_version=2 与表单确认前 version=1 直接比较。现按 owner+record+key 查重放，同键同正文仅接受相邻的确认前/后两个版本并返回原档案；改正文或 version=99 均 409。旧服务层测试先失败一次，因 ORM 已刷新为确认后版本，补兼容后审核＋日视图 32 passed。日审核“保留历史版本”错误文案改为“旧确认正文不可回查”。32 模板、compileall、uv lock 通过；演示库新增第二条候选记录 `9d8ec91a-2b8d-49a2-b4a5-9f5ffb560669` 供稍后/拒绝，第一条 `bf69d390-0ad3-46bd-9938-59760ce2bc5c` 保持未确认供编辑/建档。未替用户点击首次确认。

**2026-12-14 T10 复核前无候选页修复：负责人已明确“T10 通过”；最终全量 662 passed，0 failed，1 skipped，1 deselected，61 warnings in 265.48s。** 新增零候选仅 unresolved、无任何 run 两个 Web 用例，修复前均实际返回 500；负责人批准最小修复后，无草稿/无可初始化候选改为只读空状态，展示原话和当前原文 hash 对应 unresolved，不建空草稿、不渲染确认表单，无草稿直接 POST 非空正文也 409，不能绕过候选创建 CurrentArchive。任务页区分 `UNRESOLVED_ONLY`，不再显示“核对已生成的候选”。审核 Web 5 passed、审核/日视图/事实/任务/授权组合 54 passed、任务＋审核 9 passed；32 模板、compileall、`uv lock --check`、GetDiagnostics 0 通过。独立演示 `data/demo/t10-review-demo.sqlite3` 已经 `--fake` 生成一条真实本地候选（record `bf69d390-0ad3-46bd-9938-59760ce2bc5c`）和一条 unresolved-only（record `431a1e19-aeba-4eea-8f8a-96cee5ae9460`），Chromium 两页 200、无横向溢出/控制台错误；未确认正式档案、未调用真实 Qwen。T10 人工证据核对与 T11 编辑/档案验收仍分开。

**2026-12-14 授权流程简化与云白雾蓝 UX 整改：最终全量 659 passed，0 failed，1 skipped，1 deselected，61 warnings in 248.01s；自动化与窄屏冒烟通过，视觉/交互验收待负责人。** 主路径改为“收件箱勾选 → 24 字本机摘要核对 → 一键确认并创建任务 → 中文任务页”，内部幂等键自动生成，旧确认/建任务接口保留；技术信息默认折叠，任务页只对已成功生成候选的 item 显示核对入口，排队/失败/未知状态先提供原话入口。新增同事务组合流程、重复提交、建任务失败回滚、CSRF、摘要不入快照、闲置锁返回路径和排队入口断言。追加安全自查发现：范围变化后的错误页一度展示变化后的新摘要，新增断言先失败，随后改为失败页不读取/展示当前正文；修复后授权/任务/闲置锁 26 passed，最终排队入口修正后授权 Web＋任务 Web 13 passed。真实 Chromium 在独立 `feishu-gb-demo.sqlite3` 约 454×756 完成一键排队，技术详情默认关闭、无横向溢出、控制台无错误；另冒烟今日/收件箱/日历/我的/新建整理均无横向溢出。32 模板编译、compileall、`uv lock --check`、临时新库 upgrade/`alembic check`、GetDiagnostics 0 通过；主要颜色计算对比度为 5.17—6.8（非完整无障碍验收）。未运行 Worker、未调用真实 Qwen、未发送外部模型数据。独立复核演示库为 `data/demo/ux-review-d34-demo.sqlite3`，桌面/真机/读屏/多标签及负责人视觉交互仍待验收。

**2026-12-14 演示/第二备份增量回归：650 passed，0 failed，1 skipped，1 deselected，60 warnings in 416.51s。** 新增 `demo-init` 独立文件名保护、重复执行/日期/类型/密码测试、真实 dispatcher+DemoFactGateway 端到端测试、第二副本 DAILY 补复制/失败测试、DAY/ALL 第二位置失败阻断和配置测试；受影响专项 79 passed。真实浏览器在 454×756 完成两条候选的稍后/确认并下一条，漏勾未知项时 409 阻断；合成库 F 盘真实备份及主/副 SHA-256 独立核对一致。32 个模板编译、compileall、`uv lock --check`、临时新库 upgrade/`alembic check` 均通过。此前两次全量进程曾在约 11% 无声退出且无失败摘要，后续 `tests/db` 53 passed、完整后台全量越过该位置并最终通过；未把中断轮计为通过。

**2026-12-14 Qwen 接线/F 盘保留增量全量：653 passed，0 failed，1 skipped，1 deselected，61 warnings in 178.87s。** 受影响专项 94 passed，另补 CLI 备份字符串路径回归 1 passed；32 模板编译、compileall、`uv lock --check`、GetDiagnostics 0 通过。E06 一次性命令和真实调用结果不等同于测试通过，真实外部结果单独记为未通过。

**2026-12-14 首批真实 Qwen E06：未通过。** 经负责人两次明确批准，仅对 `data/demo/e06-qwen-demo.sqlite3` 的三条固定虚构文本执行 3 次 `qwen3.8-flash` 请求（每记录 1 次尝试、2,000 输出上限）；job=`573348d4-9009-4f97-a1b0-07cbe4b07fe2` 为 `UNKNOWN_OUTCOME`：1 条 `NEEDS_REVIEW`（0 候选/1 unresolved）、1 条 `INVALID_OUTPUT`、1 次 60 秒超时。两次有 usage 的调用为输入 1,002、输出 6,106 tokens，按北京公开价约 0.0172878 元；第三次无 usage、实际费用未知。真实 CLI Bailian 接线、E06 一次性范围保护和授权/网关模型一致性检查已完成。F 盘 7 天保留已实现，专项备份 14 passed；当前真实 F 盘保留 1 个有效副本、0 删除/0 错误，未安装计划任务。`backup-now/retention` 的数据库路径字符串 `.parent` 缺陷已修复。详见 `09-evaluation-report.md` 第 5 节。

## 一、当前状态

| 项目 | 状态 |
|---|---|
| T06 方案、SpecDD 与范围批准 | **已批准（2026-12-13）**；仅原话闭环，E03 做离线基线，草稿/档案状态与 STALE 端到端验收延期 |
| T06 正文编辑与基础搜索 | **负责人已验收通过（2026-12-13）** |
| T06 定向测试 | 最终相关服务/Web 测试 **37 passed**；E03 与版本控制早期专项 **9 passed**（最终全量已覆盖） |
| T06 默认全量回归 | **293 passed，1 deselected，0 failed；2 warnings in 40.83s** |
| T06 含 SDK 最终全量 | **294 passed，0 failed，0 skipped；4 warnings in 70.51s**（重放提示修正后重新全量） |
| T06 锁文件、诊断与迁移 | `uv lock --check` 通过；编辑器诊断 0；临时新库升级 head=`0004_feishu`，`alembic check` 无新操作；无生产迁移 |
| T06 E03 | 1,000 条合成记录、18 查询、每查询 40 次重复；LIKE/FTS5 trigram/混合对照和增删改重建通过；生产继续 LIKE，不启用 FTS5 |
| T06 浏览器实测 | Chromium 登录、搜索、取消、风险确认保存、新旧词搜索通过；390px 移动导航可见且无横向溢出；未覆盖 Firefox/WebKit、读屏、真实数据和并发多标签 |
| T06 负责人验收 | **已通过（2026-12-13）**；不表示草稿/档案、统一搜索等延期项已完成 |
| T07 方案与范围批准 | **已批准（2026-12-13）**；D31 记录不提前建表、REQUEST_REJECTED、active 指针和离线适配器边界 |
| T07 实现与定向自测 | **负责人已批准验收（2026-12-14）**；最后一版定向 **176 passed，1 skipped**，跳过为 Windows 无创建符号链接权限 |
| T07 含 SDK 最终全量 | **433 passed，1 skipped，0 failed，4 warnings in 368.96s**；唯一跳过为 Windows 符号链接权限，未将其冒充已实测 |
| T07 默认全量 | **432 passed，1 skipped，1 deselected，0 failed，2 warnings in 114.05s**；deselected 为官方 SDK 契约组，已由含 SDK 全量单独覆盖 |
| T07 依赖、诊断与迁移 | PyYAML 6.0.4 已锁定，HTTPX 提升为运行时依赖；锁文件检查、模块编译和诊断通过；head 仍为 `0004_feishu`，无 ORM 漂移、无新迁移 |
| T07 真实模型与 E06 | **0 次真实模型请求、0 元 API 费用**；真实模型 ID、连通性、结构化能力、价格、Q15 和质量均未验证，E06 未通过 |
| T08 范围与授权 | 当时 Q07 正式额度未批准，仅使用显式合成测试策略；**2026-12-14 后续已批准 Q07 单批参数并完成专项 4 passed/Q07+预算 8 passed**，正式预算政策和真实外发仍未启用；ARCH-Q01 采用单条或明确事件组；T15 仅合成数据未加密基线 |
| T08 实现与定向自测 | **22 passed**；授权快照、原文/分类/隐私/删除/版本复核、幂等重放、同一 grant 原子状态抢占、消费单次性、收件箱勾选、Web CSRF/跨 owner 和并发预算已覆盖；同 grant 竞争修复后连续 5 次通过；待负责人复核 |
| T08 迁移与诊断 | 新增 `0005_grant_budget`；UTC 类型和唯一索引漂移已修复；upgrade/check 与 downgrade/reupgrade 通过；诊断 0 |
| T08 最终全量回归 | 原子确认及 consume 保护后，排除尚未交付的 `tests/jobs`：**454 passed，1 skipped，1 deselected，0 failed in 126.53s**（含新增同 grant 竞争测试）。跨午夜暴露的 2 个旧测试真实日期依赖已用固定时钟修正；含 T09 的全量待 T09 完成后运行 |
| T08 遗留 | E05 的“授权清单与真实假模型请求一致”和派发拦截端到端证据由 T10 接入真实 Workflow 后补齐；Q07 单批/重试参数已于 2026-12-14 后续批准，累计额度、人民币费用闸门和正式政策仍待真实执行审批；T08 不等于 E05 全部通过 |
| T09 实现与定向自测 | **18 passed in 6.14s**；覆盖 job/item/attempt、预算结算、重试、未知、租约、取消、部分成功、范围复核、Web 安全、并发领取和 outbox 上限；待负责人复核 |
| T09 迁移 | `0006_analysis_jobs` 新库 check 无漂移，downgrade 到 `0005_grant_budget` 后 reupgrade 成功；诊断 0 |
| T09 最终全量与边界 | **472 passed，1 skipped，1 deselected，0 failed in 99.90s**。无后台调度/多实例保证；outbox 仅本地端口、未接真实渠道；测试 handler 不是事实 Workflow，E02 完整故障演练未通过 |
| T10 实现与测试 | 新增 `0007_fact_candidates`、事实提示词 v1/SHA、严格输出、Unicode 证据校验、候选/运行持久化和正式 Worker 处理器；相关四模块 **115 passed，1 skipped**，黄金合成 **2 passed**；E05 离线请求范围证据通过；最终全量曾达 **491 passed，1 skipped，0 failed**，T11 后旧“无档案表”断言已按新范围修正 |
| T10 边界 | LOCATABLE 只表示引用可定位，不代表语义真实；未验证真实模型质量/E06；无自动后台调度；未发送配置错误会退技术消耗，调用后版本变化保留真实调用记录 |
| T11 实现与测试 | 新增 `0008_review_archive`、单记录草稿/当前档案/来源关联、保存/稍后/拒绝、未知保留、覆盖确认、乐观锁、幂等和 owner/CSRF；`tests/review` **12 passed**；迁移 check/downgrade/reupgrade 通过；待负责人复核 |
| T11 浏览器实测 | 约 454×756 视口下审核/档案等页面无横向溢出；真实保存 POST 303、版本 2→3；修复确认必填项阻止保存的问题；390px/桌面/键盘/视觉完整验收未做 |
| T12 实现与测试 | 日视图状态计数、记录日/事件时间分离、默认只显示已确认档案库、日期/状态/普通关键词筛选和分页；T11+T12 **16 passed**；未做性能容量、人物/知识筛选、全文或语义搜索 |
| T13 实现与测试 | 新增 `0009_exports`、预览/幂等生成/UTF-8 ZIP/一次性下载；`tests/exports` 最终 **12 passed**；迁移 check 无漂移、downgrade 0008/reupgrade 成功；GetDiagnostics 0；待负责人复核 |
| T13 最终全量回归 | **519 passed，1 skipped，1 deselected，0 failed，18 warnings in 82.96s**；跳过仍为 Windows 符号链接权限。Q12 的 15 分钟/一次性清理是待批准默认；E10 真实数据迁移、真实浏览器视觉/键盘和跨平台恢复未执行 |
| T14 删除与防复活 | 新增 `0010_deletion`、删除中心、关联内容清除、旧导出撤销、数据库墓碑与 JSONL 清单；`tests/deletion` **13 passed**；迁移 check/downgrade/reupgrade 通过；旧备份状态模拟重放幂等；待复核 |
| T14 物理残留实测 | 合成秘密删除并提交后，主 SQLite 文件未检出、`-wal` 检出；不承诺磁盘/WAL/旧备份彻底擦除；完整旧备份恢复由 T15 演练 |
| T14 最终全量回归 | **532 passed，1 skipped，1 deselected，0 failed in 94.69s** |
| T15 备份与隔离恢复 | `tests/backup` **9 passed**（含 100 条记录计时演练）；Online Backup、并发写、校验、7 天轮换、CLI、版本/清单拒绝、隔离恢复和删除重放；`docs/deployment.md` 已形成；无新迁移 |
| T15 实测与边界 | 491,520 字节合成库：备份 0.057s、隔离恢复+重放 0.1212s；非 SLA/RPO/RTO。未做真实数据、生产切换、磁盘满/中断、加密、异地副本；每日计划任务未安装 |
| T15 最终全量回归 | **541 passed，1 skipped，1 deselected，0 failed in 185.11s** |
| T16 安全与可观测性 | `tests/security` **5 passed**；CSP/安全头、隐私真实状态页、通知白名单/秘密模式、任务元数据、10 次/60 秒删除阈值；安全+删除回归 18 passed；待最终全量 |
| T16 未关闭项 | 无日志文件 90 天自动清理、无模型失败率/预算/注入自动停机；完整 E09、公网威胁验收、移动/键盘、真实外部通知未做；不得宣称满足发布安全条件 |
| T18 四种风格 | 四风格独立授权/提示词/候选、ARCHIVE 快照、编辑/采用/丢弃与 Web 完成；早期专项 13 passed，统一分派后相关组合 36 passed；待复核 |
| T19 逐日选择 | `/days/{record_day}/compare` 与 `/select` 完成；单条处理、事实阻断、版本/覆盖/幂等、未保存提示；相关定向回归通过，待复核 |
| T20 人物候选 | 证据偏移派生、同名不自动合并、确认/改名/忽略/稍后/解除、STALE 和筛选完成；专项 6 passed，待复核 |
| T21 知识库 | 独立 KnowledgeItem、四类知识、origin/来源状态、手工/确认标签、关键词与组合筛选、Web 新建完成；服务/Web 测试通过，待复核 |
| T22 知识 AI 建议 | 独立提示词/契约、建议与候选标签、接受/编辑/拒绝/稍后、NFKC 精确相似提示、Web 审核/CSRF/owner、删除清理完成；建议 Web/页面渲染测试 3 passed（含 CSRF、跨 owner、来源保留、相似与关联区域），待复核；未做真实浏览器视觉/读屏验收 |
| T23 关联导出与 R1b | 用户明确关联已确认档案、知识随所选来源记录导出、记忆/知识组合筛选、双向删除清理完成；`test_links_export.py` 5 passed，R1b E2E 2 passed，导出 commit 异常清理与提示词配置阻断各 1 passed；待复核 |
| 统一 Worker 入口 | 新增 `ActionDispatcher` 按持久化 job.action 分派 FACT/STYLE/KNOWLEDGE；CLI `run-worker --once --fake` 仅 dev/test 合成执行；真实模型 CLI 未接线、无后台调度 |
| T18—T23 迁移 | head=`0016_knowledge_input_hash`；新库 upgrade head 与 `alembic check` 通过；0016→0015→0016 成功；备份版本与旧版本负向测试已同步 |
| 全量回归第一轮 | **593 passed，4 failed，1 skipped，1 deselected in 177.35s**；4 个失败均为风格测试辅助签名适配遗漏，已修正；该轮不是全量通过，失败记录保留 |
| 全量回归第二轮 | **600 passed，0 failed，1 skipped，1 deselected，42 warnings in 177.86s**；跳过为 Windows 无创建符号链接权限，deselected 为官方 SDK 契约组（未在本轮联网/运行）；包含新增导出范围隔离、prompt 故障阻断和 commit 清理测试。随后新增知识页渲染测试；第三轮全量为 **587 passed，1 skipped，1 deselected，14 setup errors in 402.10s**，错误均为 E 盘空间不足导致 SQLite `disk I/O error`/`database or disk is full`，无断言失败。受影响的导出 Web、预算与授权服务组随后单独重跑 **21 passed**。第三轮不是完整零错误全量；E 盘当时仅剩约 1 GB，未清空回收站或删除不明文件。**负责人清理至约 19.35 GB 后，第四轮于 2026-12-14 通过：601 passed，0 failed，1 skipped，1 deselected，42 warnings in 194.38s**，关闭待复跑全量项 |
| 导出范围纠正 | 自查发现知识最初被全量附加到每次导出，已改为只随本次选中来源记录导出，并补“未选知识不夹带”测试与预览数量；这是隐私范围修复 |
| T19—T23 SpecDD | 已补 `docs/specs/T19-T23-implementation-spec.md`；明确为实现后回填，**无严格测试先行证据**；T18 规格已回填真实结果 |
| R1b 未关闭项 | 真实模型质量/E06、真实飞书、浏览器 UX/可访问性、完整 E02/E04/E09/E10、真实备份恢复、生产 Worker/调度、人物别名合并、已有知识记录补建页面均未完成或未验证 |
| T05 G-B 真实飞书 E01/Q01/UX-Q02 | **未执行、未关闭；按负责人决定暂缓，等待以后单独授权** |
| T01 工程骨架、配置与安全启动基线 | **负责人已验收通过（2026-12-12）** |
| T02 数据库、迁移、审计、幂等和版本工具 | **负责人已验收通过（2026-12-13）** |
| T03 身份、会话、CSRF、限速、CLI 与 Web 外壳 | **负责人已验收通过（2026-12-13）** |
| T04 文字捕获、收件箱、元数据/时间与隐私 | **负责人已验收通过（2026-12-13）** |
| T05 方案、SpecDD 与负责人批准 | 已完成；D29 记录两阶段验收和 message_id 去重修订 |
| T05 G-A 飞书适配、双白名单、幂等与回复 | 实现和合成事件/假客户端测试完成 |
| T05 默认离线回归 | **235 passed，1 deselected，0 failed；2 warnings** |
| T05 官方 SDK 契约专项 | **1 passed**；无真实网络连接 |
| T05 最终隔离锁定全量（含 SDK） | **236 passed，0 failed，0 skipped；4 warnings in 42.17s** |
| 锁文件、真实迁移和 ORM 漂移检查 | 已通过；head 为 `0004_feishu`，`alembic check` 无新操作 |
| T05 负责人 G-A 验收 | **已通过（2026-12-13）** |
| T05 G-B 真实飞书 E01/Q01/UX-Q02 | **未执行、未关闭；按负责人决定暂缓，等待以后单独授权**；届时仍需专用测试应用和安全配置 |
| T28 R3.2 实点交互整改 | **进行中：A–F 与 G 自动门禁已完成（主套件 1025 passed / 1 skipped，副本迁移 0020→0026 通过，合成性能基线已留存）；浏览器人工/移动端冒烟仍待执行，整体仍不可发布** |

ACC-001/002/003/004 的真实平台部分仍需 G-B；T05 离线测试不代表飞书账号、权限、移动通知、断线恢复已经可用。

## 二、T08 本轮交付与文件

| 类别 | 文件与原因 |
|---|---|
| 授权 | `app/grants/models.py`、`app/grants/service.py`：保存无正文快照、指纹、有效期、状态和预算关联；确认/派发前重查当前记录，原子抢占 PREVIEW→CONFIRMED |
| 预算 | `app/budget/models.py`、`app/budget/service.py`：仅测试策略，调用次数/输出 Token 的原子预留与释放，不含价格或人民币额度 |
| 数据库 | `migrations/versions/0005_grant_budget.py`、`migrations/env.py`、`app/db/models.py`：新增 grant、policy、usage；使用 UTC 时间和唯一索引 |
| Web | `app/web/grants.py`、`app/main.py`、`templates/grants/`、`templates/inbox.html`：本页勾选、手工 ID、预览、确认、详情、CSRF 和 owner 隔离；不展示正文 |
| 测试 | `tests/grants/`：正常/异常/安全/版本变化/并发/迁移相关服务与 HTTP 测试；另修正 `tests/records/test_text_edit.py`、`tests/web/test_records.py` 的真实日期依赖 |
| 文档 | `docs/specs/T08-grant-budget-spec.md`、`docs/07-development-plan.md`、`docs/decision-log.md`、`docs/progress.md` |

运行定向测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/grants -q --tb=short
```

迁移检查使用临时数据库（将 `<temp>.sqlite3` 替换为 `data/test-dbs/` 下不存在的合成文件名），不要对真实数据库执行：

```powershell
.\.venv\Scripts\python.exe -m alembic -x db_path=<temp>.sqlite3 upgrade head
.\.venv\Scripts\python.exe -m alembic -x db_path=<temp>.sqlite3 check
```

未新增第三方依赖，未读取 `.env` 或真实记忆，未调用模型/飞书，未提交或发布。工作区不是 Git 仓库，无法提供 Git diff/status。

## 三、T07 本轮交付与文件

### 2.1 已实现

- `prompts/registry.yaml` 保持空注册表，`prompts/README.md` 写明版本、原始字节哈希、active 指针、变量和发布规则；没有创建正式事实/风格/知识提示词；
- PromptRegistry 校验 YAML 重复键/未知字段/危险标签、版本连续性、唯一 active、文件命名、路径边界、UTF-8、SHA-256、日期和变量白名单；加载后的对象不可变；
- 模板只允许简单变量（包括空白控制写法），拒绝条件、循环、过滤器、属性/下标、调用、include/extends 和注释；指令值只接受短受控标记，用户正文只能进入独立 data；
- 结构化输出契约强制精确 `schema_version`、Pydantic 严格模式和禁止额外字段；JSON 重复键、NaN、无效字段等均归为固定 `INVALID_OUTPUT`，不回显原文；
- FakeModelGateway 可脚本化成功、无效输出、超时、拒答和未知结果；ModelCallService 负责调用前检查、一次调用、输出解析和元数据记录，不自动重试或切换模型；
- BailianGateway 提供一次性百炼兼容 Chat Completions HTTP 适配：固定 endpoint、Bearer 认证、不跟随重定向、不信任环境代理、非流式、无 tools、不发送 `response_format`，异常和响应正文不外泄；只通过 MockTransport 测试；
- 调用元数据只含追踪/版本/模型/状态/错误类别/Token/时间/耗时，不含正文、key 或原始响应；内存 Sink 追加不可变记录，费用/币种因无价格表而为 None；
- `Settings` 新增 SecretStr API key、base URL、超时和输出 Token 上限；保留 D23 模型映射和默认关闭，test 环境强制 Fake。

### 2.2 文件

| 类别 | 文件 |
|---|---|
| 提示词 | `prompts/registry.yaml`、`prompts/README.md`、`app/prompts/__init__.py`、`app/prompts/registry.py`、`app/prompts/loader.py`、`app/prompts/contracts.py` |
| 模型网关 | `app/model_gateway/__init__.py`、`app/model_gateway/base.py`、`app/model_gateway/fake.py`、`app/model_gateway/bailian.py`、`app/model_gateway/calls.py` |
| 配置/依赖 | `app/config.py`、`tests/test_config.py`、`.env.example`、`pyproject.toml`、`uv.lock` |
| 测试 | `tests/prompts/`（注册表、加载器、输出契约、合成工厂）、`tests/model_gateway/`（Fake、调用服务、百炼 MockTransport） |
| 文档 | `docs/specs/T07-prompt-model-gateway-spec.md`、`.trae/documents/T07-prompt-model-gateway_plan.md`、`docs/05-architecture.md`、`docs/06-tech-selection.md`、`docs/07-development-plan.md`、`docs/decision-log.md`、`README.md`、`docs/progress.md` |

未修改记录、搜索、飞书、身份、页面模板或 Alembic 迁移。工作区不是 Git 仓库，无法提供 Git diff/status；未提交、推送或发布。

### 2.3 失败与限制

- TDD 首次运行为 5 个模块收集错误；实现后修正 Jinja `TemplateData`/不存在的 `nodes.Text` 判断，以及 3 处测试对象取值错误；最终定向通过。详细过程见 T07 SpecDD 第 6 节。
- Windows 无符号链接创建权限，真实链接逃逸用例明确 skipped；已有文件名越界拒绝和模拟解析后越界测试，但不能宣称真实 symlink 攻击已验证。
- 没有 `model_call` 数据库表、job/item/attempt 关联、预算聚合或跨进程溯源；T09 必须实现数据库 Sink 和迁移，T08 必须实现授权/STRICT/预算。
- 没有真实模型连通性、模型 ID、价格、Q15、结构化供应商能力或质量结论；E06 未执行。结构合法不代表事实真实。
- 最终验证：默认全量 **432 passed、1 skipped、1 deselected**；含 SDK 全量 **433 passed、1 skipped、0 failed**。详见本页顶部表格和 T07 SpecDD 第 6 节。

## 三、T06 本轮交付与文件

### 2.1 已实现范围

- 记录详情新增正文编辑入口，流程为“编辑 → 风险预览 → 明确勾选确认 → 303 回详情”；取消不保存，非法/空白/超长输入返回 422 并保留输入；
- 实际正文变化更新 `current_text/content_hash/content_version/version/updated_at`，保持接收时间、UTC+8 记录日、来源和平台消息标识不变；相同正文不递增；
- 原子 UPDATE 同时校验 owner、整行 `version`、`content_version` 和 `deleted_at IS NULL`；过期版本/跨 owner/删除记录不覆盖；
- 正文确认使用 HMAC 签名表单键、CSRF、数据库幂等和绑定记录/版本/正文的请求哈希；同键同请求成功重放不二次递增，同键异请求 409，冲突回滚后可用同键按正确版本重试；
- 新增 `RECORD_TEXT_CHANGED` 审计，只记录预期/当前版本等整数；不记录旧/新正文、diff、哈希或搜索词；
- `/search` 只查当前 owner 未删除的原话，关键词按转义 LIKE 字面连续子串匹配，支持类型、隐私、记录日闭区间和稳定分页；本人可见 STRICT，跨 owner/删除不可见；
- 空关键词引导、仅筛选、无结果、非法条件 422、深页空结果、安全摘要和 XSS 转义均已实现；查询不进入审计、应用 JSON 日志或 Uvicorn 访问日志；
- E03 完成合成对照和临时 FTS 同步验证；没有把实验 FTS 表、触发器或搜索索引加入生产迁移；
- T04 元数据、分类、隐私和事件时间编辑保持原行为；本轮未做删除、人物/标签、草稿、证据、任务、档案、语义搜索或导出。

### 2.2 修改与新增文件

| 类别 | 文件 |
|---|---|
| 正文服务 | `app/records/__init__.py`、`app/records/update.py` |
| 搜索服务与 Web | `app/search/__init__.py`、`app/search/queries.py`、`app/web/search.py` |
| 复用与安全 | `app/capture/service.py`、`app/db/versioning.py`、`app/audit/service.py`、`app/web/records.py`、`app/web/access_logging.py`、`app/main.py` |
| 页面样式 | `templates/records/edit.html`、`templates/records/edit_confirm.html`、`templates/records/detail.html`、`templates/search.html`、`templates/error.html`、`templates/shell.html`、`app/static/app.css` |
| 正文/搜索测试 | `tests/records/`、`tests/search/`、`tests/web/test_record_edit.py`、`tests/web/test_search.py`、`tests/web/test_access_logging.py`、`tests/web/conftest` 复用；`tests/db/test_versioning.py` |
| E03 | `tests/search/e03_experiment.py`、`tests/search/test_e03.py`、`docs/specs/T06-e03-results.json` |
| 文档 | `docs/specs/T06-record-edit-search-spec.md`、`.trae/documents/T06-record-edit-search_plan.md`、`docs/07-development-plan.md`、`docs/06-tech-selection.md`、`docs/decision-log.md`、`README.md`、`docs/progress.md` |

未新增第三方依赖，`pyproject.toml` 和 `uv.lock` 未因 T06 改变；未修改任何生产 Alembic 迁移。

### 2.3 真实失败、根因与纠正

1. 新服务测试初次缺少 owner 前置数据，出现外键失败；改为测试显式初始化 owner，未放宽外键。
2. 非法正文测试在创建未提交后回滚，连前置记录一起撤销；先提交创建再测回滚，保留原断言。
3. 两个跨 owner Web 测试新增用户后未 `flush`，导致幂等表外键失败；补 `flush`。
4. 通用版本条件测试漏建合成表；补建表。
5. 批量给 `_edit_context` 增加 `request` 参数时漏改调用，出现 500；按全部调用逐项修正并重跑，最终通过。
6. 真实 Chromium 验证发现 Uvicorn 默认访问日志会输出 `/search?q=...`，而应用 JSON 日志不输出；新增 `PathOnlyAccessFormatter`，保留路径/方法/状态、去除 query，并补日志契约测试。随后用独立临时服务运行时请求确认 Uvicorn 实际输出 `GET /search HTTP/1.1`、无 query。此前本地临时验证服务的访问日志出现过合成查询词；没有证据表明读取了真实数据或外发日志，但该风险已修复，历史临时日志已随测试进程和清理流程处理。
7. 审查补充超长页码/版本、无变化提示和提交 UNKNOWN 场景；超长数字安全 422，相同正文不虚报版本更新，commit 异常提示先核对而非武断重试。

### 2.4 遗留与下一步

1. **T06 已由负责人于 2026-12-13 验收通过**；以下第 2—8 项是对应后续模块或未验证能力的遗留，不随 T06 验收自动关闭。
2. AC-CAP-008-2 的“旧草稿不能直接确认、正式档案不变”未端到端实现：当前没有草稿/证据/档案表。T10/T11 必须使用本轮 `content_version/content_hash` 并重新校验偏移与原文，不能仅相信来源 ID。
3. 草稿/正式/失败任务状态、人物、知识来源/标签和跨内容统一搜索未做，因为对应实体尚不存在；当前搜索范围明确只有“原话”。
4. 没有删除 API/回收站/导出；`deleted_at` 只通过测试模拟，SQLite 空闲页、WAL、备份和文件中的旧正文物理残留未擦除。
5. 没有旧正文历史或 diff；这不等于备份、文件系统或磁盘层不存在旧副本。
6. E03 是小合成语料和固定查询的微基准；真实查询分布、Q11 规模、索引空间、端到端延迟和语义质量均未验证。FTS5 未进入生产，未来启用须另批迁移、同步、删除、备份恢复和短词兜底方案。
7. 浏览器只实测 Chromium 与 390px 移动布局；未覆盖 Firefox/WebKit、读屏、完整键盘流程、多标签真实并发和大数据量性能。
8. 当前工作区不是 Git 仓库，无法提供 Git diff/status；未执行 commit、push 或发布。

---

## 三、T05 已交付与文件

### 3.1 已实现范围

- 官方 `lark-oapi==1.9.0` 长连接适配和独立 `python -m app.cli run-feishu` 进程；Web 不自动连接；
- 唯一 app、发送者 open_id、会话 chat_id 校验，并额外强制 `chat_type=p2p` 和 `sender_type=user`；非授权事件在正文 JSON 解析/Capture 前拒绝；
- 只接受文字，复用 T04 CaptureService，默认未分类/普通/未知事件时间，原文逐字保存到同一 Web 收件箱；
- `message_id` 的 SHA-256 幂等键 + 0004 平台消息部分唯一索引；同一消息不同 `event_id` 不重复，不同消息同正文分别保存；
- 成功、重复、不支持、空白/超长、失败、提交未知和删除后重放均有固定无正文反馈；工作台链接只含记录 ID；
- 普通 DB 异常回滚可重试；commit 异常按 UNKNOWN；回复失败不回滚记录；软删除后旧消息不得复活；
- 审计和自有日志仅记录固定结果/原因码，不记录正文、秘密、open_id/chat_id/message_id/event_id 原值；设置页不显示秘密或虚假“已连接”。

### 2.2 修改与新增文件

| 类别 | 文件 |
|---|---|
| 飞书模块 | `app/integrations/feishu/{models,policy,adapter,message_renderer,client,handler,runner}.py` |
| 数据与复用 | `migrations/versions/0004_feishu_capture.py`、`app/capture/{models,service}.py`、`app/audit/service.py` |
| 配置与入口 | `app/config.py`、`app/cli.py`、`.env.example`、`pyproject.toml`、`uv.lock` |
| Web 状态 | `app/web/routes.py`、`templates/placeholder.html` |
| 测试 | `tests/integrations/feishu/`、`tests/test_config.py`、`tests/db/test_migrations.py`、`tests/capture/test_capture_service.py` |
| 文档 | `docs/specs/T05-feishu-capture-spec.md`、`.trae/documents/T05-feishu-capture_plan.md`、`docs/07-development-plan.md`、`docs/decision-log.md`、`README.md`、`docs/progress.md` |

### 2.3 T05 遗留与下一步

1. **G-B 未执行**：真实应用创建、权限/发布、测试账号、私聊、回复和移动链接均待实测；
2. 未验证平台真实重推、断线、休眠、重启、权限失效和网络超时；不承诺离线补消息；
3. 没有 outbox/回复补偿、多实例协调、群聊、卡片/指令、媒体、历史拉取和公网回调；
4. 一次 4 线程 SQLite 并发探针通过，但不是完整性能/崩溃恢复实验；
5. 手机访问默认 `127.0.0.1` 不可用，需要后续安全的局域网/HTTPS 部署方案；
6. 若 G-B 因账号/权限阻塞，应提交 Web 优先或其他官方入口决策，不使用非官方个人号协议绕过。

完整失败根因和测试证据见 [T05 SpecDD 第 6—7 节](specs/T05-feishu-capture-spec.md)。

## 三、T04 已交付与文件

### 3.1 已实现范围

- 今日页创建 Web 文字记录，原文不 trim、不截断；空白和超长返回 422 并保留输入；
- `source_record` 保存来源、正文 SHA-256、内容/元数据版本、接收时间、UTC+8 记录日、事件时间、隐私和删除预留字段；
- 事件精度支持 `UNKNOWN/YEAR/MONTH/DATE/AGE_RANGE/FUZZY`；真实日期校验，模糊时间必须有最多 200 字描述，不用记录日冒充事件日；
- 默认未分类收件箱，支持类型、隐私、记录日筛选和基础分页；列表只显示 120 字摘要，空状态区分“无记录”和“筛选无结果”；
- 详情查看完整原文，编辑分类、隐私和事件时间；owner + expected version 原子更新，旧版本冲突不覆盖；**T04 验收时不支持正文编辑，该能力由 T06 增加**；
- 创建使用 30 分钟自包含 HMAC 签名 `form_key` 隐藏字段，数据库幂等记录支持成功响应丢失后的同请求重放；同键不同请求哈希冲突；CSRF 独立校验；
- STRICT 在本人列表和详情持续提示，并通过候选查询排除；未分类同样不进入未来模型候选；
- 审计只记录白名单枚举、版本和动作元数据，不记录正文、事件时间文字、form_key、CSRF 或其他令牌；访问日志不记录 query/请求体；
- 新增正文上限和收件箱页大小配置，完成 `0002_identity → 0003_capture` 迁移、downgrade 和模型一致性验证。

### 3.2 修改与新增文件

| 类别 | 文件 |
|---|---|
| 捕获与查询 | `app/capture/{__init__,models,time,service}.py`、`app/inbox/{__init__,query}.py` |
| Web 与界面 | `app/web/records.py`、`templates/today.html`、`templates/inbox.html`、`templates/records/detail.html`、`app/static/app.css` |
| 数据与配置 | `migrations/versions/0003_capture_records.py`、`migrations/env.py`、`app/config.py`、`app/audit/service.py`、`app/main.py`、`.env.example` |
| 测试 | `tests/capture/` 4 个文件、`tests/web/` 4 个文件、`tests/db/test_migrations.py`、`tests/test_config.py`、`tests/identity/test_web_shell.py` |
| 文档 | `docs/specs/T04-capture-inbox-spec.md`、`docs/07-development-plan.md`、`docs/decision-log.md`、`README.md`、`docs/progress.md` |

未修改飞书、模型、Worker、导出、删除、搜索、正文编辑或正式时间轴模块；未调用外部模型/飞书，未创建 `.env`，未初始化真实 owner，未迁移默认真实数据库。

### 3.3 T04 遗留

1. 正文修改、内容版本递增和旧证据失效属于 T06；本轮元数据修改不增加 `content_version`；
2. 关键词搜索、深页性能、中文搜索 FTS5 评估、正式时间轴和知识库尚未实现；
3. STRICT 不是本地加密、应用锁或飞书侧不可见，也不是禁止本人查看；
4. 未验证 Safari/Firefox/真机/完整读屏、大数据量性能、多进程和崩溃恢复；
5. 负责人实际使用已有数据库前仍需显式备份并执行 `uv run alembic upgrade head`；
6. 20,000 字原是临时技术上限；**2026-12-14 已由 Q07 批准为正式首版单条上限，不自动截断**。

详细红灯、失败根因和真实命令结果见 [T04 SpecDD 第 7 节](specs/T04-capture-inbox-spec.md)。批准方案见 T04 实施方案（原本地路径 `../.trae/documents/T04-capture-inbox_plan.md` 未随公开发布副本提供）。

## 三、T03 已交付与文件

### 3.1 已实现范围

- 唯一 Web owner 绑定、Argon2id 密码哈希校验、虚拟哈希计时兜底和显式 CLI 初始化/轮换；
- 数据库持久化会话，只保存 token 的 SHA-256 哈希；7 天绝对过期，访问不续期；
- 登录前 HMAC 签名 CSRF Cookie，登录后随机会话 CSRF 同时绑定 Cookie 与数据库哈希；
- 全局连续失败锁定：默认 5 次失败后锁定 900 秒，成功清零，重启仍有效，不保存 IP；
- 禁用 owner/绑定不一致时拒绝访问并撤销会话；注销撤销当前会话；
- `/login`、`/logout`、五个受保护页面、`/api/auth/check` 和 `/static/*`；
- 移动优先原生 HTML/CSS、四个底部导航、知识库入口、跳过链接、焦点样式和诚实占位说明；
- 浏览器安全 404/500 HTML 与 API 统一 JSON 错误；健康检查保持公开；
- `0002_identity` 四张表、约束、索引、外键和完整 downgrade。

### 3.2 修改与新增文件

| 类别 | 文件 |
|---|---|
| 配置与依赖 | `pyproject.toml`、`uv.lock`、`app/config.py`、`.env.example` |
| 身份领域 | `app/identity/models.py`、`passwords.py`、`service.py`、`dependencies.py` |
| CLI 与迁移 | `app/cli.py`、`migrations/env.py`、`migrations/versions/0002_identity_security.py` |
| Web 应用 | `app/main.py`、`app/errors.py`、`app/web/__init__.py`、`forms.py`、`routes.py`、`templates.py`、`app/static/app.css` |
| 模板 | `templates/base.html`、`login.html`、`shell.html`、`placeholder.html`、`error.html` |
| 测试 | `tests/identity/` 下 9 个测试文件及夹具；`tests/test_config.py`、`tests/test_errors.py`、`tests/db/test_migrations.py` |
| 文档 | `README.md`、`docs/specs/T03-identity-web-shell-spec.md`、`docs/07-development-plan.md`、`docs/decision-log.md`、`docs/progress.md` |

未修改记忆业务、飞书、模型、Worker、导出、删除或备份模块；未调用外部模型/飞书，未创建 `.env`，未初始化真实 owner，未迁移默认真实数据库。

### 3.3 验证与遗留

详细红灯、失败根因、真实命令结果和浏览器步骤见 [T03 SpecDD 第 9 节](specs/T03-identity-web-shell-spec.md)。批准方案见 T03 实施方案（原本地路径 `../.trae/documents/T03-identity-web-shell_plan.md` 未随公开发布副本提供）。

遗留：

1. 负责人实际使用前需显式迁移默认数据库并通过 CLI 创建 owner；
2. 飞书允许列表、密码修改/找回 UI、多用户不在本轮；
3. 应用锁、数据库静态加密、通知内容隐藏仍未提供；
4. HTTPS、完整安全响应头、E09 和公网部署暴露面未验收；
5. 过期会话清理任务、并发登录竞争实验、多实例/IP 风控未完成；
6. `last_seen_at` 暂不更新，也不参与滑动续期。

## 四、T02 已交付范围（已验收）

按负责人批准的 D26，本轮只建立三张基础表：

- `app_user`：合成 owner 标识、显示名、状态和 UTC 时间；
- `audit_log`：owner、操作者类型、动作、实体、请求/追踪 ID、白名单元数据和创建时间；
- `idempotency_record`：owner 范围内的幂等键、请求哈希、状态、响应状态/引用、过期时间字段和时间。

通用能力：

- SQLite + SQLAlchemy 2 + Alembic 初始迁移 `0001_initial`；
- 每连接 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`；
- 随机 UUID、UTC 时间类型、owner 外键 `RESTRICT`；
- 审计固定元数据白名单，只允许一层标量，拒绝正文/秘密/未知键；
- 幂等原子预留、完成、同请求重放、异请求冲突、处理中冲突和跨 owner 隔离；
- 原子条件 UPDATE 的乐观锁工具，保护 owner、版本、创建和更新时间；
- 迁移、约束、事务、隐私扫描、版本竞争和小型并发测试。

明确未建立 `source_record`、`analysis_job`、`archive_document` 等业务表，也未提供任何数据库 HTTP API。

详细规则和证据见 [T02 SpecDD](specs/T02-database-foundation-spec.md)。批准的实施计划见 T02 实施方案（原本地路径 `../.trae/documents/T02-database-foundation_plan.md` 未随公开发布副本提供）。

## 五、T02 修改与新增文件

### 5.1 配置、依赖和文档

| 文件 | 变更 |
|---|---|
| `pyproject.toml` | 新增 `sqlalchemy>=2.0.36,<2.1`、`alembic>=1.14,<2` |
| `uv.lock` | 锁定 31 个解析包；新增 5 个实际依赖包 |
| `app/config.py` | 新增 `database_path`，默认 `data/memory-agent.sqlite3`，拒绝空值和 URL |
| `.env.example` | 新增无秘密数据库路径示例和显式迁移提示 |
| `README.md` | 更新当前能力、迁移命令、配置与隐私边界 |
| `docs/specs/T02-database-foundation-spec.md` | 新增规格、验收映射、异常边界和真实验证记录 |
| `docs/07-development-plan.md` | 更新计划版本、T01 已验收和 T02 当前状态 |
| `docs/decision-log.md` | 追加 D26；更新 E02 为“小探针已执行、完整实验未完成” |
| `docs/progress.md` | 更新为当前进度 |
| `.trae/documents/T02-database-foundation_plan.md` | 负责人批准的实施计划，不作为业务代码 |

### 5.2 应用代码

| 文件 | 用途 |
|---|---|
| `app/db/base.py` | Declarative Base、UUID/时间 Mixin、UTC 当前时间 |
| `app/db/types.py` | SQLite 时区转换，写入转 UTC、读取补 UTC |
| `app/db/session.py` | 文件路径校验、引擎、连接 PRAGMA、session 工厂 |
| `app/db/models.py` | `AppUser` |
| `app/db/versioning.py` | 原子版本更新、保护字段和 `VersionConflictError` |
| `app/audit/models.py` | `AuditLog`、约束和索引 |
| `app/audit/service.py` | 审计输入校验、固定元数据白名单和写入 |
| `app/idempotency/models.py` | 幂等表、owner+key 唯一约束、状态和响应码约束 |
| `app/idempotency/service.py` | 请求哈希、原子插入、重放/冲突/完成和 owner 条件 |

### 5.3 迁移

| 文件 | 用途 |
|---|---|
| `alembic.ini` | 非秘密迁移配置；注释使用 ASCII 以兼容 Windows 本地编码 |
| `migrations/env.py` | 从显式路径/环境配置生成 SQLite 连接，导入全部模型 |
| `migrations/script.py.mako` | 后续迁移模板 |
| `migrations/versions/0001_initial_foundation.py` | 三张基础表、索引、外键、CHECK 和唯一约束；支持 downgrade |

### 5.4 测试

| 文件 | 覆盖 |
|---|---|
| `tests/test_config.py` | 新增 5 项数据库路径配置测试，总计 17 项 |
| `tests/db/conftest.py` | 工作区独立临时库、Alembic 执行、engine/session 清理和合成 owner |
| `tests/db/test_migrations.py` | 空库升级、重复升级、current、downgrade |
| `tests/db/test_sqlite_session.py` | PRAGMA、UTC、回滚、owner 外键、路径校验 |
| `tests/db/test_audit.py` | 审计查询、危险元数据、非法字段、owner 规则、数据库约束 |
| `tests/db/test_idempotency.py` | 重放、键冲突、处理中、owner 隔离、回滚、约束和正文扫描 |
| `tests/db/test_versioning.py` | 过期版本、跨 owner、不存在资源、保护字段 |
| `tests/db/test_sqlite_concurrency.py` | 首次插入竞争、处理中竞争、审计并发、版本竞争 |
| `tests/db/test_versioning.py` 中合成模型 | 仅测试用版本表，不是生产业务表 |

`.venv/`、`data/`、`__pycache__/`、`.pytest_cache/` 为本地产物，已忽略。未修改 T03—T23 的实现或无关前端/模型/飞书模块。

## 六、T02 历史真实验证结果

| 检查 | 实际结果 |
|---|---|
| 配置 TDD 红灯 | 5 failed、12 passed；均为 `database_path` 缺失或非法 URL 未拒绝 |
| 数据库 TDD 红灯 | 退出码 4；`ModuleNotFoundError: No module named 'app.db'`，0 项执行 |
| 首次数据库实现测试 | 2 failed、1 passed、37 errors；根因为 GBK 无法读取 `alembic.ini` 中文注释 |
| 编码修复后 | 迁移 3 passed；会话/审计 16 passed；幂等 14 passed；版本 6 passed |
| `uv lock --check` | 通过，解析 31 个包 |
| `uv sync --locked --group dev` | 通过，检查 30 个安装包 |
| 最终普通环境全量测试 | **77 passed、2 warnings in 9.39s**，0 failed、0 skipped |
| 最终隔离环境全量测试 | 安装 30 个包后 **77 passed、2 warnings in 10.63s** |
| `GetDiagnostics` | 0 files、0 diagnostics |
| 空临时库真实迁移 | `upgrade head` 成功，`current` 为 `0001_initial (head)` |
| `alembic check` | `No new upgrade operations detected.` |
| 离线 SQL 生成 | `upgrade head --sql` 成功，未连接真实数据库 |

测试构成：T01 25 项 + 配置新增 5 项 + 数据库 47 项 = 77 项。

### 并发探针摘要

- 6 个线程面对已提交的 `IN_PROGRESS` 预留：全部得到 `in_progress`，没有第二次执行，锁错误 0；
- 6 个线程同时首次插入同一幂等键：1 个获得执行权、5 个 `in_progress`，最终只有 1 条记录；
- 6 个线程各写 10 条审计：全部提交，共 60 条；
- 2 个线程以同一 expected version 更新：1 个成功、1 个版本冲突，最终版本为 2；
- 并发测试连续运行两次均通过，第二次 4 passed。

这些是小规模合成探针，不是 1000/10000 条数据、多进程、崩溃恢复或性能达标结论。

### 过程偏差

- SQLAlchemy 首次下载因 uv 默认 30 秒超时而失败；提高本次命令超时并限制单下载并发后成功，未改依赖版本；
- 第一次冒烟/测试中的测试数据问题、PowerShell 引号问题属于 T01 历史，已记录在 T01 规格；
- T02 首轮大面积错误是 Alembic 配置编码问题，已修复并保留记录；
- 复核时补强了并发真实性、owner 规则、保护字段和独立约束测试，最终结果以第 7 节 T02 规格为准。

## 七、当前能做与不能做

### 已实现并经本地自测

- 将 SQLite 数据库迁移到 `0004_feishu`，并验证基础表、身份表、原文记录和飞书幂等索引；
- 使用带外键、WAL 和 busy timeout 的连接；
- 完成唯一 Web owner 登录、服务端会话、CSRF、登录限速和移动外壳；
- 创建、重放、读取、筛选和搜索本人文字记录，编辑元数据与当前正文，并使用 owner、整行版本和正文版本防止越权及静默覆盖；
- 通过候选查询排除 UNCLASSIFIED 和 STRICT；审计、应用日志和 Uvicorn 访问日志不保存正文、搜索词或表单令牌；
- 完成飞书 G-A 官方 SDK 适配、双白名单、p2p 限制、消息幂等和合成事件测试；
- 建立 PromptRegistry、原始字节 SHA-256、简单变量契约、严格 JSON/Pydantic 输出校验、Fake/百炼一次性网关和内存调用元数据；
- 在小型多线程竞争下验证唯一约束、审计写入和版本冲突；通过锁定依赖和 uv 隔离环境重复运行全量测试。

### 尚未实现，不能视为完成

- T07 的负责人验收、正式提示词和真实模型 E06；内存元数据不是数据库长期审计，真实符号链接逃逸未在本机实测；
- 批次授权、STRICT 二次过滤、预算闸门、任务 Worker、自动重试/退避、崩溃恢复和数据库 model_call 持久化（T08—T09）；
- 事实整理、证据核对、档案、日视图和知识库（T10—T12、T21—T23）；
- 导出、删除清单、备份恢复、完整安全加固、E09 和上线验收（T13—T17）；
- 完整 E02、备份恢复 E04、飞书真实 G-B/E01 和模型 E06；中文搜索 E03 已完成合成基线，但不等于真实规模搜索验收；
- 幂等 TTL 清理、崩溃后 `IN_PROGRESS` 恢复、完整响应缓存和通用 HTTP 幂等中间件；
- 静态加密、应用锁、HTTPS、云部署、PostgreSQL 和生产级性能/可靠性验证。

`/health/live` 仍只表示 Web 进程可以响应，不代表数据库、Worker、飞书或模型可用。当前 Web 认证和 owner 隔离已实现，但不等于完成公网部署安全评审或多实例身份体系。

## 八、遗留问题与风险

1. **完整 E02 未关闭**：5000ms busy timeout 是初始值；长事务、多进程、锁风暴、进程崩溃、Worker 租约和规模数据仍需实验。如果出现无法通过缩短事务解决的 SQLite 写入瓶颈，应按 TS-03 提出 PostgreSQL 变更，而不是无限重试。
2. **崩溃恢复规则待设计**：进程在“预留后、完成前”退出会留下 `IN_PROGRESS`。T02 只负责状态记录和拒绝重复执行，尚未实现超时租约、恢复或人工处理；T09 必须覆盖。
3. **幂等保留期待 SpecDD**：`expires_at` 字段已预留，但没有批准 TTL、清理任务或过期后复用规则；当前不会自动删除或覆盖旧键。
4. **审计白名单需治理**：新增元数据键必须同步规格、测试和决策；调用方仍不得把用户自由文本传入 `model`、`error_code` 等标量字段。审计表本身也需要备份、保留期和访问控制，不能视为天然安全。
5. **上游弃用警告仍在**：OpenTelemetry 日志模块和 Starlette TestClient/HTTPX 的弃用提示未消失；后续升级依赖时复核。
6. **验证环境有限**：已验证当前 Windows 工作区、锁文件同步和 uv 隔离环境；尚未在另一台机器或全新克隆目录验证。
7. **模型和飞书仍未验证/调用**：`qwen3.8-flash` 的 ID、价格、权限、数据政策和效果未核实；飞书测试应用与 Q01/E01 未关闭。本轮无 API 费用。
8. **依赖精简候选仍存在**：`pydantic-settings` 尚未使用，留待后续评审；本轮没有擅自移除已批准技术基线中的候选依赖。
9. **无真实数据验证**：T02—T04 验证均使用合成 ID、文本和临时数据库；没有读取、迁移或导入真实记忆，也未迁移默认真实数据库。
10. **当前没有 Git 元数据**：工作区没有可用 Git 仓库，因此无法通过 `git diff` 独立核对改动范围或回滚；本轮未擅自初始化 Git。文件清单依据实际编辑记录整理，后续是否初始化仓库由负责人决定。

## 九、下一步建议

T06 已由负责人验收通过；T07 当前为**实现与自测完成、等待负责人验收**。请负责人按 SpecDD 和测试结果验收 T07，尤其确认“不提前建 model_call 表、生产注册表为空、真实模型不调用、元数据仅内存”的边界。只有 T07 验收通过并收到明确的 T08 启动指令后，才先提交 T08 的范围、方案和验收标准，等待批准后开发。T05 G-B 真实飞书联调仍按负责人决定暂缓，不连接真实飞书、不读取真实会话。

---

## T27 R3 增量迭代（2026-12-22，实现完成待验收）

- 范围：按已确认 T27 R3 Spec / 技术方案执行 T0—T15，保留原技术栈（FastAPI + Jinja2 + SQLAlchemy + Alembic + SQLite），不引入新依赖、不做全局重构。
- 已完成：
  - T0 基线：确认基线 commit `8998a43`、Alembic head `0023_r2_d_biography`；数据库副本保存到 `backup/r3-baseline/`；记录知识 active Prompt v3 hash 与 `evaluation/runs/phase9-v03-knowledge-v3-r01.scored.json` 基线（8/8 结构有效、p50 8875ms/p95 18390ms、语义待人工盲评）。未擅自 commit/tag/切分支。
  - T1—T6 数据与领域：Alembic 0024（`memory_category` + CHECK + 组合索引、知识四类→三类、person 档案列、`knowledge_tag_preset` 种子）；`CaptureService` 子类型校验/默认/`classify_record`；`KnowledgeService` 三类 origin 映射、预设标签查询、来源仅 title/author 生效；`PersonService` 手工创建与档案更新；闲置锁默认 10800 秒与 `IdentityService.change_password`；知识 Prompt v4 + schema v2 + Workflow 按任务固定版本加载 + grants schema v2。
  - T7—T14 页面与安全边界：五板块导航；记录三入口；消息分类页；每日小记/回忆拾取整理页与各自风格页、删除入口（严格私密不展示模型授权按钮）；知识目录整理页整合回填与固定/手工标签；展示三只读页各自搜索；隐私管理（清单隐藏正文、每次揭示需密码、解除需确认）；安全管理（改密、3 小时闲置锁说明、飞书状态边界）；人物档案字段与手工创建；传记年份时间线与日期筛选；导出 v2 含人物资料、下载 POST+CSRF；删除中心 section 限定；移除 `/knowledge/backfill` 并保留旧路由 303 兼容。
  - T15 文档与测试：同步 T26 AC-5 偏离说明、README、USER-GUIDE、决策记录与本进度；新增 R3 Web/删除范围/迁移/Prompt 契约测试。
- 实现偏差/已知未完成：
  1. `memory_category` CHECK 增加了显式 `IS NOT NULL`，避免 SQLite CHECK 对 NULL 表达式放行；属于对规格约束的加固。
  2. 知识 v4 设为 active、v3 deprecated，但**真实 8 例小样本评测未执行**（无预算批准）；离线契约/黄金结构契约通过不等于语义效果通过。
  3. 旧路由重定向要求已登录；`GET /exports/{id}/download` 显式返回 405。
  4. 本地 `.env` 含飞书启用配置，会使两条依赖“.env 不覆盖已删除环境变量”的既有 Feishu CLI 测试尝试启动真实连接；本轮未修改 `.env` 与这两条历史测试，属于本地环境冲突，需单独清理环境后复验。
  5. T26 遗留知识 v3 盲评、Worker 真实 DB E2E、飞书真实 G-B、性能基线实测（本轮未构造 1000 记录合成基准）未在本轮执行；不编造数值。
- 验证：新增 Web/删除/迁移/Prompt 定向测试通过；全量 `pytest -q`（排除 2 条受本地 `.env` 飞书开关影响挂起的历史 CLI 用例）结果 **1001 passed, 1 skipped, 3 deselected**（`backup/r3-baseline/pytest-r3-final2.txt`）；`compileall` 通过；临时库 `alembic upgrade head` + `alembic check` 无待生成迁移。未运行项：真实模型 v4 8 例评测、性能规模基准、浏览器人工冒烟、Worker 真实 DB E2E、飞书真实 G-B。

### QA 独立回归补充与修复（2026-12-22）

- QA 审查发现并返修：知识整理页残留全局搜索框与旧新建表单、非书籍摘抄接受/展示来源字段、展示页缺少“未整理原话/当前确认版”标识、传记时间线缺少只读详情链接、隐私 unstrict 未拒绝普通记录、敏感页面缺少 `Cache-Control: no-store`、重分类误改候选事件时间状态、迁移缺少待处理知识任务门禁、空白/超长记录返回 422 而非 400、无效记录类型被静默降级为每日小记、展示分页参数未 URL 编码。均已修复并补充 `tests/web/test_r3_qa_regressions.py` 及迁移门禁测试。
- QA 复测全量：**1007 passed, 1 skipped, 3 deselected, 109 warnings in 581.69s**（`backup/r3-baseline/pytest-r3-qa-final.txt`）；`compileall` 与 43 个模板编译通过；`uv lock --check` 通过。
- QA 未解决/环境限制：本地 `.env` 导致 2 条 Feishu CLI 测试仍被排除；本地 `data/memory-agent.sqlite3` 停留在 0020 且含既有 `_alembic_tmp_person` 残留，需备份后单独处理，不能直接升级；性能规模基准未执行；浏览器人工/移动端冒烟未执行。

### AI Evals：知识 v3/v4 真实配对评测（2026-12-22）

- 冻结集 8 条 K01–K08，同模型 `bailian/qwen3.8-flash`、同参数（timeout 90s、max_tokens 2000、无温度/工具/重试），v3 与 v4 各 3 轮交错，共 48 次真实调用全部成功；估算成本 0.138177 元（公开参考单价估算，非账单）。
- 结果：结构/绑定两版均 100%；v4 来源规则 24/24（v3 19/24）改善，CRITICAL 两版均 0；但类型/origin 正确率 v4 19/24（79.2%）低于 v3 21/24（87.5%），K04 出现 2/3 回退、K06 两版均未解决；tags_any 两版均 11/12；延迟 p50/p95 v4 7445/13453.8ms、v3 7609/19063.8ms（样本小，不作稳定性能结论）。
- 结论：满足 AC-EVL-01 硬门槛但存在准确性回归，属于有条件通过；不得宣称整体效果提升。证据与详细评分口径写入 `docs/09-evaluation-report.md` 第 15 节及 `backup/r3-eval/`。

### 交付检查与复盘（2026-12-22）

- **目标与需求核对**：R3/T27 五板块信息架构、记录子类型、知识三类/来源限制、人物与传记、展示只读搜索、隐私/安全、导出 v2、删除 section 范围、Prompt v4/schema v2、迁移 0024 均已实现；T0–T15 完成。AC-EVL-01 硬指标（结构/枚举 100%、CRITICAL=0）形式达标；AC-REG-02 浏览器人工/移动端冒烟等未关闭；无新增业务功能超范围。
- **QA / AI Evals 汇总**：自动化全量 **1007 passed/0 failed/1 skipped/3 deselected**（`backup/r3-baseline/pytest-r3-qa-final.txt`）；静态/模板/迁移/锁文件检查通过；AI 评测 v4 来源规则改善但类型/origin 正确率 87.5%→79.2%，K04 回退、K06 两版未解决，CRITICAL=0，非人工盲评。
- **交付结论（交付检查时点记录；后续 v5 复评与最终决定见 R3.1）**：**不可发布（NO-GO）**。自动化 QA 通过，AI 硬门槛形式通过但存在回归；未关闭项：AI K04/K06 与人工盲评、浏览器/移动端人工冒烟、IDE 诊断 0 错误、本地 `.env` 冲突 2 条 Feishu CLI 测试、本机旧库 0020 残留修复与迁移演练、性能规模基准、Worker 真实 DB E2E、飞书真实 G-B。建议返回 **AI Prompt 评估/优化阶段（T6）** 修复并复评后再决定是否发布；是否保留 v4 active 或回退 v3 后续由负责人决定。
- **版本与发布**：保留工作区改动，未执行 commit、push、tag、部署或生产变更；`pyproject.toml` 版本保持 0.1.0；发布前验证与回滚预案见 `docs/deployment.md` 第 11–12 节；无上线数据，实际用户价值待验证。
- **本轮同步文档**：`README.md`、`docs/03-PRD.md`（新增第十八节需求池）、`docs/04-UX-design.md`、`docs/05-architecture.md`、`docs/07-development-plan.md`、`docs/08-test-plan.md`、`docs/09-evaluation-report.md`、`docs/10-architecture-delivery.md`、`docs/10-test-report.md`、`docs/10-release-checklist.md`、`docs/10-project-retrospective.md`、`docs/deployment.md`、`docs/USER-GUIDE.md`、`docs/decision-log.md`、`docs/specs/T27-*`。未新建冲突文档，未重复改写未变化章节。

### R3.1 知识 Prompt v5 候选、边界回归集与真实复评预算（2026-12-22）

- 评测阶段按负责人要求**保留 v4 active**；不修改 v3/v4 文件、不改数据库或业务代码。最终负责人决定见下方结论：接受 v5、切换 v5 active、不继续优化。
- Prompt：新增 `prompts/memory.knowledge.organize.v5.md`（sha256 `6eaa53ff…`），创建时为非启用候选（后按最终决定切为 active、v4 deprecated）；补三类判定优先级、外部经验/转述归 COPYWRITING、读书笔记/译本归 BOOK_EXCERPT、非书籍来源为空、冲突/不详作者 null、保留反注入与标签否定规则。
- 回归集：新增 `evaluation/datasets/knowledge_boundary_v1.json`（sha256 `273e5a28…`），14 条独立合成边界例 B01–B14（BOOK 6 / LIFE 4 / COPY 4）；旧 `phase9_independent_v1.json` 未改。
- 测试：先写测试确认 v5/数据集未实现时失败，再实现；新增 `tests/prompts/test_knowledge_v5_contract.py`、`tests/evaluation/test_knowledge_boundary_dataset.py`，更新 `tests/prompts/test_registry.py`；定向套件 `tests/prompts tests/evaluation tests/knowledge tests/workflows` 实测 **191 passed、1 skipped（Windows 符号链接权限）**；未重跑全量 1007 项。
- 真实复评（已执行）：负责人批准 132 次调用、上限 5 元；v4/v5 在旧 8 例 + 新 14 例上各 3 轮，**132/132 次全部成功**，input 152,832 / output 83,315 tokens，估算成本 **0.347216 元**（公开参考价，非账单）。v4 类型/origin 55/66（83.3%）、单次全规则通过 55/66（83.3%）；v5 类型/origin 66/66（100%）、来源 66/66、新边界 42/42、CRITICAL=0、单次全规则通过 63/66（95.5%）；v5 修复 K04 与 K06 类型，但旧 K06 tags_any 0/3（输出“读书笔记/译本对比”未命中冻结集“翻译/阅读”子串），旧 8 例 tags_any 9/12 低于 v4 10/12。评分规则未事后放宽；证据 `backup/r4-eval/`。
- 结论（负责人最终决定，2026-12-22）：**1）接受旧 K06 tags_any 词表差异；2）切换 v5 为 active；3）不继续优化 Prompt**。仅修改 `prompts/registry.yaml` 指针（v5 active、v4 deprecated 保留回滚，同为 schema v2）与对应契约测试，未改 Prompt 文件/数据库/业务代码；切换后 `tests/prompts tests/knowledge tests/workflows tests/jobs` 实测 **224 passed、1 skipped**；仍为不可发布（NO-GO），未 commit/push。

## T28 R3.2 实点交互整改（2026-12-29，A1/A2/B/C 已完成）

- 已批准规格与测试清单：`docs/specs/T28-r3-2-realpoint-interaction-overhaul-spec.md`、`docs/specs/T28-r3-2-tdd-checklist.md`；本轮按批次实施，当前完成 A1/A2/B/C，不提前声明 D–G 已完成。
- A1 范围：新增统一日期解析器与“年/月/日”下拉宏，替换展示板块 `/display/daily`、`/display/recall` 的浏览器原生日期输入；同步动态标题、固定高度滚动列表和分页参数保留。知识展示页、整理页、人物生日、传记、导出和删除/旧搜索页的日期控件仍在后续批次处理。
- 修改/新增文件：`app/web/date_controls.py`（旧 ISO 与年月日分段参数解析、冲突/不完整/倒置校验、分页 query 构造）、`templates/_macros/date_inputs.html`（可复用下拉宏）、`app/web/display.py`（每日/回忆路由接入统一解析与 422 页内回显）、`templates/display/daily.html`、`templates/display/recall.html`、`app/static/app.css`、`tests/web/test_t28_date_controls.py`。
- TDD 证据：先运行新测试，收集阶段按预期红灯：`ModuleNotFoundError: No module named 'app.web.date_controls'`；实现后首次运行 **19 passed / 1 failed**，失败根因是测试错误要求中文关键词以未编码原文出现在分页 `href`，与“URL 编码正确”的规格冲突；已将测试修正为断言 `quote(keyword)` 编码值并同时断言输入框保留原文，复跑 `tests/web/test_t28_date_controls.py` 为 **20 passed in 14.15s**。
- 关联回归：首次运行 `tests/web/test_r3_web.py tests/web/test_r3_ux_clarifications.py tests/web/test_r3_qa_regressions.py tests/web/test_search.py tests/identity/test_web_shell.py tests/library/test_day_library.py` 为 **38 passed / 1 failed**；失败为旧测试要求 422 页面保留“筛选条件无效”标题，已在两个展示页错误区域补回统一标题与具体原因；修复后复跑同一组 **39 passed in 39.92s**。`GetDiagnostics` 返回 **0 files / 0 diagnostics**。
- 边界与下一步：A1 尚未做浏览器人工/移动端视觉冒烟，未跑全量回归，未提交代码；日期宏的闰年/大小月前端联动与生日星座联动留给人物批次，由服务端最终校验。下一步建议进入 A2（消息分类横排、卡片内 AI 工具行、知识/展示布局与动态标题）。
- A2 范围：消息分类三按钮改为 `.classify-target-bar` 横排；每日/回忆卡片内“提取人物/事实 + 风格选择 + 生成风格候选”收敛为 `.ai-toolbar` 响应式工具行；AI 候选确认主信息压缩在卡片内，授权/预算/模型/指纹等审计信息收入 `<details>`；知识新建表单改为类型/标签、作者/书名双列布局，已保存知识列表与展示知识列表使用固定高度滚动；展示知识页补齐“全部内容/筛选内容”动态标题和保留筛选的分页；传记新页改为大白话说明“2～50 条已确认档案”，并新增外部 `biography-select.js` 在浏览器端拦截 1 条或超过 50 条选择（服务端仍是最终门禁）。
- A2 修改/新增文件：`templates/organize/classify.html`、`templates/organize/_inline_record.html`、`templates/knowledge/list.html`、`templates/display/knowledge.html`、`app/web/display.py`、`templates/biography/new.html`、`app/static/biography-select.js`、`app/static/app.css`、`tests/web/test_t28_a2_interaction_layout.py`。本批未删除知识事件关联、AI 建议、相似内容或任何后端路由/表，相关删除仍在 C 批次并受备份/迁移门禁约束。
- A2 TDD 证据：先运行 `tests/web/test_t28_a2_interaction_layout.py`，实现前 **7 failed**，均因目标 class、紧凑审计区、双列表单、滚动容器、动态标题和传记文案不存在；实现后首轮 **4 passed / 3 failed**，失败为属性顺序、滚动容器附加 `knowledge-scroll` 语义类和传记文案精确措辞不一致，已统一模板/测试契约，未删除断言；复跑该文件 **7 passed in 7.94s**。
- A2 关联回归：运行 `tests/web/test_t28_date_controls.py tests/web/test_t28_a2_interaction_layout.py tests/web/test_r3_web.py tests/web/test_r3_ux_clarifications.py tests/web/test_r3_qa_regressions.py tests/web/test_search.py tests/web/test_records.py tests/knowledge tests/biography`，实测 **174 passed in 120.54s**；`node --check app/static/biography-select.js` 通过，`GetDiagnostics` 返回 **0 files / 0 diagnostics**。
- A2 边界与下一步：尚未做浏览器视觉/移动端冒烟，未跑全量回归，未提交代码；外部 JS 只做前置提示，绕过 JS 的非法请求仍由 FastAPI 服务端校验。下一步建议进入 B（任务状态端点、前端轮询与 Worker 未启动诊断），真实模型最小调用仍需单独报预算并经负责人批准。
- B 范围：新增 owner 隔离的 `GET /organize/jobs/{job_id}/status` 安全状态 JSON（中文状态标签、终态标识、子项状态/错误码、任务与结果入口、Worker 开关和启动提示），不返回 API Key、完整 Prompt 或 ORM 全量字段；每日/回忆整理页显示模型模式、Web 内 Worker 状态和默认 15 秒的后台轮询间隔；排队且 Web Worker 关闭时展示 `scripts/start-local.ps1 -Port 8989` 启动命令；新增外部 `app/static/job-poll.js`，每 4 秒请求状态端点，页面隐藏时暂停，终态后停止；fake 模式 E2E 用 `SingleWorker + ActionDispatcher + DemoFactGateway` 验证队列任务可推进到终态，不调用真实外部模型。
- B 修改/新增文件：`app/web/organize.py`、`templates/organize/daily.html`、`templates/organize/recall.html`、`templates/organize/_inline_record.html`、`app/static/job-poll.js`、`tests/web/test_t28_job_polling.py`、`tests/web/test_r3_ux_clarifications.py`（仅适配状态文字被 JS 钩子 `<span>` 分隔后的语义断言，未降低状态校验）。
- B TDD 证据：补齐测试夹具后先复跑 `tests/web/test_t28_job_polling.py`，实现前 **6 failed**：状态端点 404、页面缺少 `data-job-poll` 节点、`app/static/job-poll.js` 不存在等；实现并修正测试中“自己的任务也应 404”的自相矛盾构造后，复跑该文件 **6 passed in 6.68s**；`node --check app/static/job-poll.js` 退出码 0。
- B 关联回归：运行 A1/A2/B + `test_r3_web.py`、`test_r3_ux_clarifications.py`、`test_r3_qa_regressions.py`、`test_records.py`、`tests/jobs`，首轮 **138 passed / 1 failed in 158.70s**；唯一失败是旧测试用连续字符串匹配 `提取事实/人物候选：排队中`，而 B 为局部刷新把状态包入 `data-job-status-label`，已改为分别断言动作标签和状态标签；复跑 `test_r3_ux_clarifications.py + test_t28_job_polling.py + test_t28_a2_interaction_layout.py` 为 **19 passed in 21.13s**。`GetDiagnostics` 返回 **0 files / 0 diagnostics**。
- B 边界与下一步：尚未进行真实浏览器轮询/切换标签页/移动端冒烟，未跑全量回归，未提交代码；状态 JSON 只暴露安全错误码和内部相对路径，不展示原始异常堆栈。下一步建议进入 C（知识标签沉淀，以及经备份/迁移门禁后删除知识-事件关联、知识 AI 建议和相似内容入口）；C 涉及表结构和删除前备份，需继续严格按规格与测试清单执行。
- C 范围：完成手工标签自动沉淀为 owner 隔离的 `knowledge_tag_preset`，并彻底删除知识-人生事件关联、知识 AI 建议、相似内容三块废弃功能及其 Web 路由、服务、模型、导出字段、模板区块、CSS 死样式和专属测试；保留手工知识、知识标签、类型/来源维护、搜索、导出和 Prompt v3/v4/v5 历史文件。负责人确认两项实施决策：C 批次删表迁移使用 `0025`，D/E 人物与隐私字段迁移顺延为 `0026`；标签预设与知识、知识标签使用同一数据库事务，任一失败整体回滚。
- C 新增文件：`tests/knowledge/test_t28_tag_preset.py`、`tests/knowledge/test_t28_knowledge_removal.py`、`tests/db/test_t28_migrations.py`、`migrations/versions/0025_r3_2_remove_knowledge_ai_links.py`。
- C 修改文件：`app/knowledge/service.py`（`create_from_record`、`add_confirmed_tags` 同事务调用 `_upsert_presets`）、`app/web/knowledge.py`、`templates/knowledge/list.html`、`app/db/models.py`、`app/jobs/dispatcher.py`、`app/exports/service.py`、`app/library/query.py`、`app/web/archives.py`、`templates/archives/detail.html`、`app/deletion/service.py`、`app/static/app.css`、`migrations/versions/0021_r2_b_person_merge.py`、`tests/db/test_r3_migration.py`、`tests/knowledge/test_knowledge_web.py`、`tests/grants/test_v02_approval_negative_matrix.py`、`tests/people/test_people_web.py`、T28 规格与测试清单。
- C 删除文件：`app/knowledge/link_models.py`、`app/knowledge/suggestion_models.py`、`app/knowledge/link_service.py`、`app/knowledge/review.py`、`app/knowledge/similarity.py`、`app/knowledge/workflow.py`、`app/knowledge/handler.py`，以及 `tests/knowledge/test_suggestions.py`、`tests/knowledge/test_suggestion_web.py`、`tests/knowledge/test_links_export.py`、`tests/e2e/test_r1b_journeys.py`；未从回收站恢复这些废弃模块。
- C TDD 与回归证据：标签预设定向 `tests/knowledge/test_t28_tag_preset.py` 为 **5 passed in 8.86s**；C 定向 `tests/knowledge tests/db/test_t28_migrations.py` 为 **28 passed in 27.53s**。受影响回归 `tests/knowledge tests/db tests/web/test_r3_web.py tests/web/test_r3_ux_clarifications.py tests/web/test_r3_qa_regressions.py tests/web/test_search.py tests/exports tests/people tests/grants` 首轮 **275 passed / 1 failed in 272.67s**；唯一失败是 `test_0024_upgrade_migrates_old_enums_memory_category_and_presets` 仍升级到 head，而 head 已到删除 `knowledge_suggestion` 的 `0025`，属于测试目标版本漂移。已将该测试固定到 `0024_r3_ia_foundation`，未删除旧迁移断言；随后 `tests/db` 全目录为 **63 passed in 58.91s**，最终 C/DB 组合 `tests/knowledge tests/db/test_t28_migrations.py tests/db/test_r3_migration.py` 为 **32 passed in 44.27s**。`GetDiagnostics` 为 **0 files / 0 diagnostics**。
- C 迁移门禁与真实旧库演练：开发库路径 `data/memory-agent.sqlite3`，当前版本 `0020_r2_a_new_styles`，活动 `KNOWLEDGE_ORGANIZE` 任务数为 0，源库 `PRAGMA integrity_check=ok`。已使用 SQLite backup API 生成工作区备份 `backup/memory-agent-before-0025-20261229-233852.sqlite3`（688128 字节，备份完整性 `ok`）；未向 C 盘写备份。检测到本机 `127.0.0.1:8989` 由 PID 32816 的 `python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8989` 占用，为避免打断页面验证，未停止进程、未升级原开发库，改为在备份副本演练。
- 演练偏差与纠正：首次复制真实旧库到 `backup/migration-drill-0025-20261229-233852.sqlite3` 后升级，在 `0021_r2_b_person_merge` 失败：`table _alembic_tmp_person already exists`。检查 pristine 备份确认 `_alembic_tmp_person` 是历史失败的 SQLite batch alter table 残留：表为空、无外键、与正式 `person` 表同源，`person` 正式表仍有 `ck_person_no_auto_merge` 且完整性正常。负责人批准“写入迁移自愈”后，先在 `tests/db/test_t28_migrations.py` 新增 `test_db_0021_leftover_batch_temp_person_is_cleaned_and_data_remains`，未修改实现前复现同一失败；随后在 `0021` 升级开始处通过 SQLAlchemy inspector 检测并删除已知临时表，复跑 `tests/db/test_t28_migrations.py tests/db/test_r3_migration.py` 为 **7 passed**。再次从 pristine 备份复制全新演练库 `backup/migration-drill-0025-selfheal-20261229-234731.sqlite3`，不做手工清理，Alembic 从 `0020` 升级到 `0025_r3_2_remove_knowledge_ai_links` 成功；验证版本为 `0025`、`_alembic_tmp_person` 不存在、三张废弃表不存在、三张手工知识表存在、人物新增列存在、`integrity_check=ok`、`foreign_key_check` 为 0 条违规。
- C 残留扫描：`app/` 下已无 `KnowledgeEventLink`、`KnowledgeSuggestion`、`KnowledgeSimilarity`、`EventLinkService`、`KnowledgeSuggestionService`、`SimilarityService`、`KnowledgeOrganizeWorkflow`、`KnowledgeAttemptHandler` 引用；`templates/` 与 `app/static/` 无旧功能表单、链接或专属样式；仅 `tests/knowledge/test_t28_knowledge_removal.py` 保留旧 URL 字符串，用于证明带 CSRF 的旧 POST 全部返回 404。
- C 边界与下一步：原开发库仍停留在 `0020`，8989 上的 Uvicorn 仍运行旧进程；C 代码尚未做浏览器人工/移动端冒烟，未跑全量主套件，未 commit/push。要在本机看到 C 的新界面和新路由，需要在合适时间停止旧 Uvicorn 后用 `scripts/start-local.ps1 -Port 8989` 重启；启动/迁移前仍应确认备份有效。下一步建议进入 D（人物三页、`0026` 字段迁移与关系分类），D 完成后再做 E/F，最后统一执行 G 全量回归和发布门禁。

## T28 R3.2 D 批次：人物三页、关系分类与合并下拉（2026-12-30，自动化完成，浏览器冒烟待 G）

- D 范围：将旧人物混合页拆为 `GET /life/people` 列表页、`GET /life/people/new` 新建页、`GET /life/people/{id}` 详情页；列表只保留搜索（姓名/昵称/电话）、关系大类、状态、分页和新建入口；详情页承载资料编辑、候选确认、相关记录、来源提及、UUID、合并下拉、合并历史与撤销。`0026_r3_2_people_privacy_fields` 已提前落地 `person.nickname`、`person.relationship_category`、`auth_session.privacy_unlocked_at`，并按关键词优先级回填旧 `relationship` 文本；E 批次只消费隐私解锁字段，不再另开迁移。
- D 修改/新增文件：`app/web/people.py`、`app/people/service.py`、`app/people/models.py`、`app/identity/models.py`、`templates/people/list.html`、`templates/people/new.html`、`templates/people/detail.html`、`migrations/versions/0026_r3_2_people_privacy_fields.py`、`tests/people/test_t28_people_ia.py`、`tests/people/test_people_web.py`、`tests/web/test_r3_web.py`、`tests/db/test_t28_migrations.py`、T28 规格与测试清单。
- TDD 证据：恢复任务时先跑 `tests/people tests/db/test_t28_migrations.py`，基线为 **26 passed / 2 failed**，失败均为旧测试仍访问尚未创建的 `people/detail.html`（`TemplateNotFound`）。新增 `tests/people/test_t28_people_ia.py` 后先得到 **8 failed / 1 passed**，失败覆盖缺失新建/详情模板、旧链接契约、资料更新、候选确认、合并下拉等；实现模板与路由后逐步修正测试夹具中的中文 UUID 重定向编码、分页 HTML 转义、非法输入用例缺字段等测试构造问题（未降低业务断言），新文件最终 **9 passed in 8.23s**。
- 实现中发现并修复的真实边界：同一 HTTP 请求重复提交 `source_ids=id,id` 时，原 `PersonService.merge()` 移动提及虽去重，但幂等指纹仍基于原始重复列表，导致写入两条合并历史。已改为先 trim、去空、去重得到 `normalized_source_ids`，校验、指纹、历史快照和来源加载统一使用归一化列表；空 `source_ids` 的 Web 表单参数改为 `Form(default="")`，确保进入服务层并返回 `PERSON_MERGE_NO_SOURCE` 的 409 业务错误，而不是 FastAPI 422 参数错误。
- 路由兼容：新增/收敛页面主路由为 `/life/people...`，详情页表单提交到 `/life/people/{id}/decide` 与 `/life/people/{id}/merge`；同时保留旧 `/people/{id}/decide`、`/people/{id}/merge` 路由装饰器别名，避免已有书签、测试或未迁移表单立即 404。旧 `/life/people?person_id={id}` 继续 303 到 `/life/people/{id}`。
- 定向与受影响回归：人物目录 `tests/people` 为 **32 passed in 15.05s**；人物 + DB + 指定 Web/授权回归组合 `tests/people tests/db tests/web/test_r3_web.py tests/web/test_r3_ux_clarifications.py tests/web/test_r3_qa_regressions.py tests/grants` 为 **240 passed in 186.56s**；完整 `tests/web` 目录为 **94 passed in 66.81s**。`tests/db/test_t28_migrations.py` 已覆盖 `0026` 字段、CHECK 约束和关系关键词回填。
- 交互与安全边界：所有状态变更仍为 POST + CSRF，新建和资料更新使用一次性 `form_key`；列表、详情、候选、合并均按 `owner_id` 隔离，跨 owner/不存在详情返回 404 且不泄露姓名；严格私密记录仍由既有查询层排除，D 未放宽隐私边界。列表与详情记录区使用既有 `.record-scroll` 固定高度滚动类，移动端 375px 视觉与横向溢出仍留待 G 批次真实浏览器冒烟。
- D 残留与下一步：尚未在重启后的真实 Web 进程做浏览器点击/移动端验收，未跑全量测试套件，未 commit/push；原开发库仍需在合适停机窗口备份并从 `0020` 升级到 `0026`。下一步进入 E（隐私一次解锁），随后 F（导出扩展），最后 G 执行全量回归、浏览器冒烟、旧库迁移演练复核和发布门禁。

## T28 R3.2 E 批次：隐私专区一次解锁（2026-12-30，自动化完成，浏览器冒烟待 G）

- E 范围：将旧版“每条严格私密记录单独输入密码查看”改为“进入隐私专区后输入一次登录密码，在当前会话内解锁全部 STRICT（严格私密）记录”；新增手动锁定、分类筛选、固定高度列表、解除严格私密路径级 POST 路由、退出/闲置锁自动清空隐私解锁时间，并确认 STRICT 不进入整理、展示、人物、传记和普通导出。
- E 修改/新增文件：`app/web/manage.py`、`templates/manage/privacy.html`、`app/identity/service.py`、`app/web/routes.py`、`tests/web/test_t28_privacy_unlock.py`、`tests/web/test_r3_web.py`、`tests/web/test_r3_qa_regressions.py`、`tests/web/test_r3_ux_clarifications.py`、`tests/web/test_records.py`、`tests/identity/test_web_shell.py`（仅复跑验证，未改）、T28 规格与测试清单。E 不新增迁移，直接使用 D 批次已落地的 `auth_session.privacy_unlocked_at` 字段和 `0026` 迁移。
- TDD 与真实排障证据：新增 `tests/web/test_t28_privacy_unlock.py` 后，首轮实现运行 **7 failed**，关键现象是隐私模板继承 `base.html` 但实际外壳块为 `content` 之外的结构，页面只渲染跳转链接；改为继承 `shell.html` 后剩 **5 failed / 2 passed**。随后依次修复：审计元数据必须使用白名单键（`section/reason/status`，不能使用 `scope/method`）；审计值中也不能出现 `password` 子串；解除成功重定向统一为干净的 `/manage/privacy`；闲置锁测试改用夹具 `FakeClock` 而非真实 `datetime.now()`；闲置锁重定向按既有安全设计携带 `?next=%2Fmanage%2Fprivacy`。最终新增文件 **9 passed in 8.27s**。
- 旧流程迁移：删除 `POST /manage/privacy/reveal` 与旧 `/manage/privacy/unstrict` 表单路径，改为 `POST /manage/privacy/unlock`、`POST /manage/privacy/lock`、`POST /manage/privacy/{record_id}/unstrict`；旧 reveal 路径由 `test_old_per_record_reveal_route_is_removed` 锁定为 404。解除操作仍要求 CSRF、`confirm_unstrict=on`、`expected_version` 乐观锁和已解锁会话；缺确认返回 400，未解锁返回 403，版本冲突返回 409，记录不存在/非 STRICT/跨 owner 返回 404。
- 安全生命周期：`privacy_unlocked_at` 仅在密码校验成功后写入；手动锁定、退出登录、闲置锁判定都会清空该字段。全局 HTTP 中间件继续为非静态响应设置 `Cache-Control: no-store` 与 `Pragma: no-cache`，隐私渲染函数也显式设置同一组头；解锁失败、锁定、解除和重定向响应均有测试断言。审计仅记录 `PRIVACY_UNLOCKED`/`PRIVACY_LOCKED` 的安全状态与允许字段，不记录密码；解除隐私继续复用 `CaptureService.update_metadata` 写入 `RECORD_PRIVACY_CHANGED` 审计。
- 跨板块隔离证据：新增测试对 `/organize/classify`、`/organize/daily`、`/organize/recall`、`/organize/knowledge`、`/display/daily`、`/display/recall`、`/display/knowledge`、`/life/people`、`/life/biography` 注入每日/回忆/知识三类 STRICT 正文，9 个页面均返回 200 且不含秘密标记；另用 `ExportService.resolve_records(DAY)` 验证同日普通记录可见、STRICT 记录被导出查询排除。
- 回归结果：隐私/R3 相关组合 `tests/web/test_t28_privacy_unlock.py tests/web/test_r3_web.py tests/web/test_r3_qa_regressions.py tests/web/test_r3_ux_clarifications.py tests/web/test_records.py tests/identity/test_auth_privacy.py` 为 **49 passed in 42.31s**。受影响大范围 `tests/web tests/identity tests/grants -q` 首次为 **281 passed / 1 failed in 209.52s**；唯一失败是重写隐私页时遗漏旧外壳测试要求的“闲置应用锁”“静态加密”“通知隐藏”安全能力边界文案。已在隐私页补回安全边界面板，复跑 `tests/identity/test_web_shell.py tests/web/test_t28_privacy_unlock.py` 为 **14 passed in 11.85s**。
- E 残留与下一步：未进行真实浏览器点击、移动端/读屏冒烟，未跑全量主套件和集成测试，未做 `0026` 旧库迁移演练，未 commit/push；全局 `tests/web tests/identity tests/grants` 在补文案后只复跑了失败文件 + 隐私新文件，完整复验并入 G。下一步进入 F（导出按板块/日期范围与 Markdown/CSV/JSON 格式扩展），随后 G 统一全量回归、迁移演练和浏览器发布门禁。

## T28 R3.2 F 批次：板块导出、日期范围与三种格式（2026-12-30，自动化完成，浏览器冒烟待 G）

- F 范围：在保留旧 `DAY`（单日导出）与 `RECORDS`（显式记录导出）的前提下，新增 `SECTION_RANGE`（按板块和日期范围导出）：支持 `DAILY`（每日小记）、`RECALL`（回忆拾取）、`KNOWLEDGE`（知识目录）多选，开始/结束日期边界与空日期不限，`MARKDOWN`/`CSV`/`JSON` 三种格式，ZIP 内写 `manifest.json`、`index.csv` 及对应板块文件；继续固定排除 STRICT（严格私密）、软删除和跨 owner 数据，单次最多 500 条，超出时预览提示并阻止创建截断 ZIP。
- F 修改/新增文件：`app/exports/service.py`、`app/web/exports.py`、`templates/exports/new.html`、`templates/exports/preview.html`、`tests/exports/test_t28_section_export.py`、`tests/exports/test_export_service.py`（仅适配故障注入测试桩的新可选参数）、T28 规格与测试清单。F 不新增数据库迁移，复用 `ExportJob`（导出任务表）、`request_hash`（范围指纹）和既有 `0026` 迁移。
- TDD 与真实排障：先新增 8 个规格测试并确认红灯（旧 `ExportScope` 不接受新参数、服务无 `SECTION_RANGE` 分支）。实现后依次修复测试造数外键顺序（先提交 `AppUser` 再插入 `SourceRecord`）、服务层 `flush()` 后测试需显式 `commit()`、Windows 下未关闭会话锁住临时 SQLite 文件、TestClient 多值表单需使用 `dict + list[str]` 而非元组列表、预览页不应断言正文（规格只要求计数与回传）等问题；未通过关闭外键、删除断言或降低标准绕过。
- 补齐验收覆盖：新增日期边界/空范围、单板块独立导出和 Web 422 表单校验后，`tests/exports/test_t28_section_export.py` 最终 **14 passed in 10.15s**；完整 `tests/exports` 为 **24 passed in 20.10s**；`tests/exports tests/web/test_t28_date_controls.py` 组合为 **48 passed in 28.01s**。`GetDiagnostics` 为 **0 files / 0 diagnostics**；`git --no-pager diff --check` 退出码 0，仅有 Windows LF/CRLF 换行提醒。
- 实现中修正的真实 Web 边界：日期分段解析在 `Depends(read_export_form)` 中提前抛出 `DateControlError` 会落到全局 500；现已在表单依赖中保存 `date_error`，由预览/创建路由的统一异常区映射为 422。板块为空/非法、格式非法、日期倒置在 POST 预览和创建路径均返回 422；其他导出业务错误仍保持 400/503 处理，创建失败后的临时 ZIP 目录清理逻辑保留。
- 安全与兼容：所有创建和下载仍为 POST + CSRF，`GET /exports/{id}/download` 继续 405；下载成功后沿用 `DOWNLOADED` 状态与后台临时 ZIP 清理；旧单日/显式记录、幂等键、失败任务、提交失败清理、owner 隔离等测试全部通过。CSV 文件写入 UTF-8 BOM（字节顺序标记，帮助 Excel 识别中文 UTF-8 编码），测试用 `utf-8-sig` 解码并通过 `csv.DictReader` 解析。
- F 残留与下一步：尚未做真实浏览器点击、移动端视觉、下载文件人工解压/Excel 打开验证，未跑全量主套件/集成测试，未做 `0020 -> 0026` 旧库迁移演练和性能规模基准，未 commit/push。下一步进入 G：全量回归、浏览器/移动端冒烟、IDE 诊断复核、旧库迁移演练、性能基准和发布门禁汇总。

## T28 R3.2 G 批次：自动门禁、迁移演练与性能基线（2026-12-30，浏览器冒烟仍待执行）

- G1/G2 全量主套件：命令为 `.\.venv\Scripts\python.exe -m pytest tests --ignore=tests/integrations -q --tb=short`，日志输出到 `backup/r3-2/`。首次真实结果为 **1024 passed、1 failed、1 skipped in 590.52s**（日志：`backup/r3-2/pytest-g-main-20261230.txt`）。唯一失败是 `tests/security/test_security_observability.py` 对隐私页安全边界文案的契约断言：E 批次重写 `templates/manage/privacy.html` 时漏掉“数据库、备份和导出 ZIP 未做静态加密；不做通知隐藏；不提供隐藏入口、生物识别或独立私密空间”等防夸大说明。修复只恢复既有安全文案，未改测试预期；随后 `tests/security/test_security_observability.py tests/web/test_t28_privacy_unlock.py tests/identity/test_web_shell.py` 为 **19 passed in 16.88s**。第二次全量复跑为 **1025 passed、1 skipped in 607.11s，exit code 0**（日志：`backup/r3-2/pytest-g-main-rerun-20261230.txt`）。唯一 skip 是 Windows 当前账号无创建符号链接权限导致的链接逃逸测试跳过。
- G3 集成测试：整目录运行曾因两条会读取本机 `.env` 飞书配置的 CLI 用例出现挂起，手动停止；该次重定向日志因缓冲不足不作为通过证据。按已知环境风险排除 `tests/integrations/feishu/test_runner.py::test_cli_run_feishu_fails_closed_when_disabled` 与 `tests/integrations/feishu/test_runner.py::test_cli_run_feishu_rejects_missing_secrets_before_database_or_network` 后，可隔离集合真实结果为 **42 passed、3 deselected in 19.29s**（日志：`backup/r3-2/pytest-g-integrations-runnable-20261230.txt`）。另显式运行 SDK 契约测试 `tests/integrations/feishu/test_adapter.py -m sdk`，结果 **1 passed、9 deselected in 39.60s**（日志：`backup/r3-2/pytest-g-integrations-sdk-20261230.txt`）。2 条 CLI 用例仍为“本机环境受限、未获得通过证据”，不能记为通过；3 deselected 中另含 pyproject 默认 `-m "not sdk"` 排除的 1 个 SDK 标记用例，该用例已单独通过。
- G4 旧库副本迁移演练：使用原开发库 `data/memory-agent.sqlite3` 的 SQLite Online Backup API（在线热备份接口）生成 `backup/r3-2/migration-drill-20261230-015810/memory-agent-pre-upgrade-snapshot.sqlite3`。升级前版本 `0020_r2_a_new_styles`，`PRAGMA integrity_check=ok`、外键违规 0、存在历史遗留 `_alembic_tmp_person` 表，源库与快照均为 688128 字节。使用正确参数顺序 `python -m alembic -c alembic.ini -x "db_path=<副本>" upgrade head` 后，版本为 `0026_r3_2_people_privacy_fields`，完整性 OK、外键违规 0、临时表已清理、`auth_session.privacy_unlocked_at` 字段存在；`app_user/source_record/current_archive/knowledge_item/knowledge_tag/export_job/auth_session` 行数升级前后差异均为 0。升级后再次通过 Backup API 生成 `memory-agent-post-upgrade-recovery.sqlite3`，恢复备份完整性 OK。有效证据为 `backup/r3-2/migration-drill-20261230-015810/post-upgrade-check-executed.txt`；同目录 `post-upgrade-check.txt` 是一次 PowerShell here-string 漏接 Python 解释器产生的脚本文本，不作为证据。原开发库仍保持 `0020` 且未被修改，正式停机升级未执行。
- G5 合成性能基准：新增可复跑脚本 `backup/r3-2/run_performance_benchmark.py`，在 `backup/r3-2/performance-drill-20261230-020433/` 下创建一次性合成 SQLite 库，造入 **1000 条 NORMAL（普通隐私）记录**（500 每日小记、300 回忆拾取、200 知识记录）和 **5 条 STRICT（严格私密）记录**，并为 200 条知识记录建立 `knowledge_item`、为其中 20 条建立标签。数据库 WAL checkpoint 后为 **1,601,536 字节（约 1.53 MiB）**。每个场景先预热 1 次、再用 `time.perf_counter()` 重复测量 7 次；环境为 Windows 11 10.0.26300、Python 3.12.10、SQLite 3.49.1、8 个逻辑 CPU、SQLAlchemy 2.0.59、FastAPI 0.162.7。
- G5 真实耗时（中位数）：全三板块 1000 条导出预览 **131.391ms**（min 124.090 / mean 151.492 / max 251.100，结果正确标记 `too_large=True`）；2026-01-01 至 2026-02-28 的 374 条日期切片预览 **49.279ms**、解析记录 **6.016ms**。登录后 Web TestClient（FastAPI 测试客户端，走完整路由/模板/中间件但不起真实浏览器）关键 GET 中位耗时：根记录页 **6.163ms**、收件箱 **11.583ms**、展示每日 **18.931ms**、展示回忆 **13.805ms**、展示知识 **13.733ms**、整理每日 **29.797ms**、整理回忆 **29.882ms**、整理知识 **40.436ms**、人物列表 **7.721ms**、导出中心 **7.380ms**。完整 JSON：`backup/r3-2/performance-drill-20261230-020433/benchmark-results.json`；控制台日志：`backup/r3-2/performance-benchmark-20261230.txt`。
- G5 限制：T28 规格和发布检查清单没有规定具体响应时间 SLA（服务等级协议，即“必须少于多少毫秒”的硬性指标），因此本轮只形成本地基线，不宣称“性能达标”。该基准覆盖本机合成数据、SQLite、服务层和 Web TestClient，不代表真实浏览器渲染、移动端 CPU、网络延迟、长期使用后的数据库膨胀、真实用户数据分布或多人并发。首次基准脚本曾把日期切片数量误估为 420，实际按确定性取模造数为 374；断言修正后复跑通过，未修改业务代码，也未放宽记录数/隐私断言。
- G6 静态复核：隐私模板最后一次修改后，`GetDiagnostics` 返回 **0 files / 0 diagnostics**；`git --no-pager diff --check` 退出码 0，仅有 Windows 工作区常见的 LF will be replaced by CRLF 警告，无空白错误或冲突标记。G 期间未调用真实模型、无 API 费用；未 commit、push、tag、部署，未停止用户原有 Python/Uvicorn 进程。
- 手工测试清单补充（2026-12-30，应负责人要求）：更新 `docs/manual-full-function-test-checklist.md`，保留负责人此前手工补充的本地真实模型授权、启动脚本和 `.env` 说明；将基线从 `0024` 更新到 `0026`，标注知识 AI 建议/相似/事件关联、人物 UUID 手输、隐私逐条验密等旧用例已被 T28 替代，并新增第 21 章“T28 R3.2 增量浏览器/移动端冒烟清单”和 G 自动门禁证据。该文件本轮差异约 158 行新增、67 行删除；Markdown 文件诊断为 0，`git diff --check` 退出码 0。浏览器/移动端结果仍保持未执行，不预填 PASS。
- G 结论：**自动门禁层面通过，但整体版本仍为 NO-GO（不具备完整发布条件）**。剩余阻断/待办是：浏览器人工与移动端冒烟（含导出文件人工解压/Excel 打开）、原开发库在正式停机窗口按备份与 SOP 升级、2 条飞书 CLI 用例在不受本机 `.env` 污染的隔离环境复验、真实模型/人工盲评等既有发布门禁。G 不把“自动化测试全绿”表述成“已经可以发布”。
