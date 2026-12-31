# T26 R2-C/D/E 增量 Spec

**状态**：Draft，待负责人确认  
**版本**：v1.0  
**关联 PRD**：13.2 节 R2-C/D/E + D9/D8/D4  
**依赖基线**：v0.4-alpha-r2ab（commit b8e9268）、Alembic 0022、三条 AI 模块语义零 CRITICAL、R2-B 人物合并已实现

---

## 一、三个功能与核心价值的关系

| 功能 | 核心价值 | 与现有流程的关系 |
|---|---|---|
| **R2-C GraphRAG** | 让用户看到"谁和我一起经历了什么"的关联网络，把零散的 PersonMention 从筛选提升到可视化 | **不改变核心工作流**，纯新增只读视图 |
| **R2-D 传记长文** | 让用户把同一人生阶段的多条档案合成一篇连贯的长文，是 AI"主动帮你整理回忆"的体验 | **新增一个独立 Workflow**，类似 STYLE_REWRITE 但输入是多条档案、输出是长文 |
| **R2-E 自动回顾** | 让系统主动提醒"去年的今天你记录了..."，利用 Worker Poller 扩展 reminder 任务 | **扩展 Poller**，新增每日触发器 |

---

## 二、R2-C：GraphRAG / 人物关系网

### 2.1 问题与目标

- **当前问题**：用户已经在 Person 页面看到"我"和每个人物的关联记录，但：① 两个人物共同出现了多少次？② 我和 A/B/C 三个人的事件有没有交集？③ 有没有一个全局视图看到"我"和周围人物的关系网络？
- **用户场景**：S1 用户想看到"林舟"和"张磊"有没有一起出过现在同一条记录里、S2 用户看到"我"和 10 个最常出现的人物形成什么网络、S3 用户想在 Person 卡片里看到共同出现次数
- **MVP 目标**：两个页面——① 全局人物关系网络图（我为中心）② 人物→档案时间线视图；不做亲密度推断、不做 GraphRAG 问答、不做向量图谱

### 2.2 业务规则

| # | 规则 | 理由 |
|---|---|---|
| BR-1 | 关系强度 = 两个 Person 共同出现在同一条 SourceRecord 中的次数 | 不引入复杂算法，SQL 联查即可 |
| BR-2 | 只统计已确认档案关联的 Person（PersonMention.status=CONFIRMED） | CANDIDATE/IGNORED/LATER 可能不准 |
| BR-3 | 图中只显示共同出现 ≥ 1 次的人物对 | 避免边太多 |
| BR-4 | 不引入 Neo4j/向量库，只用 SQLite + SQL 联查 | PRD 明确约束 |
| BR-5 | 时间线视图：选一个 Person → 列出它关联的所有 CurrentArchive 按时间排序 | 独立于关系图 |
| BR-6 | 性能要求：100 Person × 500 CurrentArchive ≤ 500ms（SQL 查询时间） | PRD PER-004 |

### 2.3 数据结构

**零新增表**。复用现有：
- `person`（Person 表，含 `canonical_person_id` 合并后指向主 Person）
- `person_mention`（PersonMention，含 `person_id`、`source_record_id`、`status`）
- `current_archive`（CurrentArchive，含 `owner_id`、`record_day`、`created_at`）

### 2.4 验收标准（AC）

| # | 场景 | 预期 |
|---|---|---|
| AC-1 | 空数据用户打开关系图 | 显示空状态提示"还没有足够的人物关联数据" |
| AC-2 | 3 个人物 × 20 条记录，其中 A/B 共同出现在 5 条 | 图中 A-B 边显示 weight=5 |
| AC-3 | 点一个 Person 卡片 | 跳转该 Person 的时间线视图，显示所有关联档案按时间排序 |
| AC-4 | 合并后的 Person | `canonical_person_id` 重指向后，关系图正确聚合到主 Person |
| AC-5 | 性能：200 Person × 1000 Archive | SQL 查询 ≤ 500ms（`EXPLAIN QUERY PLAN` 覆盖） |
| AC-6 | 跨 owner 隔离 | 只能看到自己的数据 |

### 2.5 影响范围

| 层 | 文件 | 改动类型 |
|---|---|---|
| ORM/Service | `app/people/service.py` | +2 函数：`get_relation_graph(owner_id)` + `get_person_timeline(person_id)` |
| 路由 | `app/web/people.py` | +2 路由：`GET /people/graph` + `GET /people/{id}/timeline` |
| 模板 | `templates/people/graph.html` | +1 新页面 |
| 模板 | `templates/people/timeline.html` | +1 新页面 |
| 导航 | `templates/_nav.html` | +1 入口 |
| 测试 | `tests/people/test_graph.py` | +6 条 |

---

## 三、R2-D：传记长文

### 3.1 问题与目标

- **当前问题**：用户可以选单条档案改风格，但无法把跨多条记录的同一人生阶段内容合成一篇长文（比如"大学四年"的所有日记 → 一篇"大学时光"）
- **用户场景**：S1 用户选 2018-2022 年的所有档案，生成"大学时期"长文草稿 → 编辑确认 → 保存为新档案；S2 用户选 2022 年至今生成"工作第一年"
- **MVP 目标**：手动触发、独立 Workflow、独立 Prompt、输出 Markdown 草稿、用户审核确认后保存为新档案

### 3.2 业务规则

| # | 规则 | 理由 |
|---|---|---|
| BR-1 | 输入：用户勾选 2-N 条 CurrentArchive（最少 2 条，最多 50 条） | 单条等于 STYLE_REWRITE；50 条以上输出会太长 |
| BR-2 | 输出：Markdown 格式长文草稿，只改表达不新增事实 | 与 STYLE 约束一致 |
| BR-3 | 必须包含每条原文的 uncertainty_note（如果原文有不确定项） | 不掩盖原始不确定性 |
| BR-4 | 用户审核确认后保存为新 CurrentArchive，`kind=STAGE_SUMMARY` | 独立类型，与 MEMORY/ARCHIVE 区分 |
| BR-5 | 不自动生成，不做传记自动修订，不支持多阶段自动拼接 | PRD 约束 |
| BR-6 | 成本预算：单篇传记 ≈ 2× STYLE（输入长，输出长） | 预算 ≈ 0.02-0.05 元/篇 |

### 3.3 数据结构

| 对象 | 改动 |
|---|---|
| `CurrentArchive.kind` | enum 新增 `STAGE_SUMMARY` |
| Alembic | 新增 1 个：0023 或 0024 |
| Prompt | 新增 `memory.biography.stage.v1` |
| Workflow | 新增 `BiographyWorkflow`（独立文件或在 jobs/service.py） |

### 3.4 验收标准（AC）

| # | 场景 | 预期 |
|---|---|---|
| AC-1 | 选 3 条 2020 年档案 → 生成"2020 回忆" | 输出 ≥ 300 字 Markdown，无原文没有的事实 |
| AC-2 | 选 25 条档案 | 正常输出，无 schema 错误 |
| AC-3 | 选 1 条档案 | 返回错误"传记至少需要 2 条档案" |
| AC-4 | 选 0 条 | 返回错误 |
| AC-5 | 用户编辑草稿 → 确认保存 | 新 CurrentArchive，`kind=STAGE_SUMMARY`（**已批准偏离**：因 CurrentArchive.source_record_id NOT NULL 外键与 kind 约束冲突，R2-D/R3 实际使用独立传记表 `biography` 保存，详见 decision-log D-R2D-02；原文此项保留作历史记录） |
| AC-6 | 同内容重复提交 | 幂等：返回同一 archive_id |
| AC-7 | 跨 owner 选档案 | 403 |
| AC-8 | Prompt 结构契约 | schema_version + markdown 字段必填，零 SCHEMA_MISMATCH |

### 3.5 影响范围

| 层 | 文件 | 改动类型 |
|---|---|---|
| Prompt | `prompts/memory.biography.stage.v1.md` | +1 新文件 |
| Registry | `prompts/registry.yaml` | +1 entry |
| Service | `app/archives/service.py` | +1 方法 `generate_biography(archive_ids, stage_name)` |
| Workflow | `app/jobs/service.py` | 新增 `BIOGRAPHY` action 分支 |
| 路由 | `app/web/archives.py` | +1 路由：`POST /archives/biography` |
| 模板 | `templates/archives/biography.html` | +1 新页面 |
| ORM | `app/archives/models.py` | CurrentArchive.kind Literal 扩到 3 种 |
| Migration | `0023_biography_stage_summary.py` | +1 |
| 测试 | `tests/archives/test_biography.py` | +8 条 |

---

## 四、R2-E：自动回顾 / 历史上的今天

### 4.1 问题与目标

- **当前问题**：用户每天收到消息→自己整理；系统不会主动提醒"去年的今天你记录了..."
- **用户场景**：S1 每天 00:10 自动收到飞书提醒"2023 年 12 月 19 日你有 5 条档案"→ 点开看；S2 用户可以关闭或修改提醒时间
- **MVP 目标**：Worker Poller 扩展每日 reminder 任务 + Preference 配置 + 飞书推送

### 4.2 业务规则

| # | 规则 | 理由 |
|---|---|---|
| BR-1 | 触发时间：每日 00:10（UTC+8） | 不抢占白天 Worker 资源 |
| BR-2 | 推送方式：飞书机器人主动发消息（Webhook / 消息 API） | PRD 明确，不引入 App Push/邮件 |
| BR-3 | 消息内容：只列出 X 年前的今天的 CurrentArchive 标题/摘要，不自动触发 AI 分析 | 提醒≠自动整理 |
| BR-4 | 配置：用户可在 Web 设置页开关、设置提醒时间 | 个性化 |
| BR-5 | Worker Poller 扩展 reminder 任务，与 Worker 分离（独立 schedule） | 不抢占 Worker 资源 |
| BR-6 | 频率：同一用户每天只发一次提醒 | 不骚扰 |
| BR-7 | 零数据时不发提醒（跳过） | 避免噪音 |

### 4.3 数据结构

| 对象 | 改动 |
|---|---|
| 新增 `Preference` 表 | `owner_id`、`daily_reminder_enabled`(bool default true)、`daily_reminder_hour`(int default 0)、`daily_reminder_minute`(int default 10) |
| Alembic | 新增 1 个 |
| Worker Poller | 新增 `run_daily_reminders()` schedule |

### 4.4 验收标准（AC）

| # | 场景 | 预期 |
|---|---|---|
| AC-1 | 开关开启 → 第二天 00:10 → 飞书收到提醒 | ✅ |
| AC-2 | 开关关闭 → 第二天不收到 | ✅ |
| AC-3 | 修改时间为 21:30 → 每天 21:30 收到 | ✅ |
| AC-4 | 某用户零数据 → 不发提醒 | ✅ |
| AC-5 | 同一用户有 2022+2023 年同日数据 → 提醒列出两年 | ✅ |
| AC-6 | 跨 owner 隔离 | 各自配置独立 |
| AC-7 | Poller reminder 与 Worker 并行运行不冲突 | ✅ |
| AC-8 | 进程重启后 Poller reminder 自动恢复 | ✅（靠 Poller 本身） |

### 4.5 影响范围

| 层 | 文件 | 改动类型 |
|---|---|---|
| ORM | `app/models/preference.py` | +1 新文件（Preference 表） |
| Alembic | `0024_preference_daily_reminder.py` | +1 |
| Service | `app/preferences/service.py` | +1 新文件（CRUD + daily_reminder 查询） |
| Poller | `app/jobs/poller.py` | +1 schedule task：每日触发 reminder |
| Reminder | `app/reminders/service.py` | +1 新文件（飞书推送 + 历史查询） |
| 路由 | `app/web/preferences.py` | +1 设置页面 |
| 模板 | `templates/preferences/settings.html` | +1 新页面 |
| 配置 | `app/config.py` | 飞书 webhook / app id + secret 读取 |
| 测试 | `tests/reminders/test_daily.py` | +6 条 |
| 测试 | `tests/preferences/` | +4 条 |

---

## 五、三个功能的任务拆分（独立可验收）

### R2-C GraphRAG（~2h）

| 任务 | 类型 | 依赖 | 验收 |
|---|---|---|---|
| C-1 | PersonService.get_relation_graph() 实现 | R2-B ✅ | SQL 查询 ≤ 500ms |
| C-2 | PersonService.get_person_timeline() 实现 | 无 | 按时间排序返回正确 |
| C-3 | 路由 + 模板 + 导航 | C-1/C-2 | 浏览器打开看到图 |
| C-4 | 测试 + 回归 | 全部 | 零回归 |

### R2-D 传记长文（~3h）

| 任务 | 类型 | 依赖 | 验收 |
|---|---|---|---|
| D-1 | 写 `memory.biography.stage.v1.md` + registry + SHA | 无 | Prompt 注册 + 结构契约清晰 |
| D-2 | Alembic 0023 + CurrentArchive.kind 扩 enum | D-1 | DB 迁移 |
| D-3 | BiographyWorkflow 实现 | D-1/D-2 | 独立 Workflow 跑通 |
| D-4 | 路由 + 模板 + 审核 | D-3 | 用户选 3 条 → 生成 → 确认保存 |
| D-5 | 真实 API 评测（8 条合成集） | D-3 | 结构有效率 100% |
| D-6 | 测试 + 回归 | 全部 | 零回归 |

### R2-E 自动回顾（~4h）

| 任务 | 类型 | 依赖 | 验收 |
|---|---|---|---|
| E-1 | Preference ORM + Alembic 0024 | 无 | DB 迁移 |
| E-2 | PreferenceService CRUD | E-1 | 开关/时间读写 |
| E-3 | DailyReminderService 查询 + 飞书推送 | E-2 | 单用户 reminder 组装正确 |
| E-4 | Poller 扩展 reminder schedule | E-3 | Poller 进程每日触发 |
| E-5 | 设置页面 + 路由 | E-2 | Web 开关 |
| E-6 | 测试（全部，零 API 调用） | 全部 | 10 条测试 |

### 总体预算估算

| 功能 | API 调用数 | 估算成本 | 测试数据量 |
|---|---|---|---|
| R2-C | 0（纯 SQL 联查） | **0 元** | 0 |
| R2-D | 8 条合成评测集 + 少量 E2E | **≈ 0.05 元** | 8 条合成传记输入 |
| R2-E | 0（飞书推送是消费方向，不消耗我的 API） | **0 元** | 构造 30 天数据 mock |
| **合计** | | **≤ 0.1 元** | |

---

## 六、非目标（本轮明确不做）

| 编号 | 不做 | 理由 |
|---|---|---|
| NO-1 | GraphRAG 亲密度/关系类型推断 | PRD PER-004 明确后续 |
| NO-2 | GraphRAG 自动问答 | 不引入向量/Embedding |
| NO-3 | 传记自动修订、多阶段自动拼接 | 手动触发才符合"用户审核确认"原则 |
| NO-4 | 传记自动生成（无用户选档案） | 同上 |
| NO-5 | R2-E App Push / 邮件 / 跨平台 | PRD 只定飞书 |
| NO-6 | R2-E 每小时回顾 / 年度总结 | 每日一个 reminder 够用 |
| NO-7 | Neo4j / 向量库 / GraphRAG 引擎 | PRD 约束 + 当前数据量不需要 |

---

## 七、尚待确认的问题

| # | 问题 | 影响 | 建议 |
|---|---|---|---|
| **Q1** | GraphRAG 图可视化：用哪个前端库？vis-network / D3 / 简单 SVG 自己画？ | 开发时间 | 简单 SVG + 原生 JS 够用，不需要引入 vis-network 依赖 |
| **Q2** | 传记长文要不要在审核前先跑事实抽取（FACT_EXTRACT）再汇总？ | 质量 vs 成本 | 建议**先传记再抽事实**（当前单 Workflow），成本低一半 |
| **Q3** | 每日提醒触发时间：UTC+8 00:10 是否会有"刚写完就收到昨天的"问题？ | 体验 | 改成 06:10 更合理（起床看前一天），但还是等你决定 |
| **Q4** | 飞书推送用哪个渠道？Webhook 还是 Message API + User ID？ | 技术实现 | Webhook 更简单（零鉴权），但只能推到固定群；Message API + User ID 可以推个人，但需要 app_id + secret + 用户授权 |
| **Q5** | 三个功能的实现顺序？R2-C 依赖 R2-B ✅，R2-D/E 独立 | 排期 | 建议 C→D→E，C 成本最低（零 API）先做快速出结果 |

---

等你确认 Q1-Q5 和整体方案，我再进入实现阶段。确认后我会按：
1. 先写每个子任务的独立增量 Spec（T26-C / T26-D / T26-E 各一份）
2. 再逐个子任务按 TDD 规范实现、测试、验收
3. 每个子任务完成后汇报，再进下一个
