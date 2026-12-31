# T27 R3 增量技术方案（基于已确认 Spec）

- 日期：2026-12-22
- 状态：已实现并完成 QA/真实评测（2026-12-22）；交付检查结论：**不可发布（NO-GO）**，详见第八节版本记录
- 对应规格：[T27-r3-information-architecture-spec.md](./T27-r3-information-architecture-spec.md)（Q1-Q10 已按负责人 2026-12-22 回复确认：均按建议执行）
- 基线：commit `8998a43`，Alembic head `0023_r2_d_biography`
- 原则：沿用 FastAPI + Jinja2（服务端模板渲染，页面由后端生成 HTML）+ SQLAlchemy 2.x + Alembic + SQLite 现有技术栈；不引入新依赖、不做全局重构；优先复用已有服务与安全中间件。

---

## 一、开发前基线确认与保存要求

### 1.1 稳定版本

| 项 | 当前值/动作 | 说明 |
|---|---|---|
| 当前提交 | `8998a43`（工作区仅剩未跟踪的 T27 规格文档） | 实现前先提交 T27 规格与本技术方案文档 |
| 建议标签 | `v0.5-pre-r3`（annotated tag，打在实现前提交） | 用于回滚到本轮开始前；现有最新 tag 是 `v0.4-alpha-r2ab`，R2-C/D 尚未打 tag |
| 建议分支 | `feature/r3-ia`（从基线切出） | 不在主分支直接开发迁移与大面积路由变更 |
| 数据库 | 当前 Alembic head `0023_r2_d_biography` | 迁移 0024 前必须通过现有备份流程在本地 `backup/` 生成并验证一份快照，不写 C 盘 |

### 1.2 测试基线

- 代码核实：`python -m pytest --collect-only -q` 当前输出 **977/978 tests collected（1 deselected）**；`docs/progress.md` 历史记录全量回归为 **544 passed / 0 failed**（R2-D 交付口径）。
- 差异说明：collect-only 与历史 passed 数字口径可能不同（参数化/标记/环境依赖），**开发前必须实际执行一次全量基线并记录真实 passed/failed/skipped 数字**，不得直接引用历史数字作为本轮门槛。
- 基线命令（停掉 dev server 后执行，避免 SQLite WAL 写入锁）：
  - `python -m pytest -q`，保存终端输出与 JUnit XML 到小范围临时目录/测试报告位置（不写入源码目录外的 C 盘）。
  - 定向基线：`tests/db/test_migrations.py`、`tests/identity/test_web_shell.py`、`tests/identity/test_idle_lock.py`、`tests/knowledge/`、`tests/people/`、`tests/exports/`、`tests/deletion/`、`tests/prompts/`、`tests/db/test_versioning.py`。
- 基线门槛：实现前 0 failed；实现后全量结果为 0 failed（或明确记录并批准的唯一 skip/例外），新增测试全部通过。

### 1.3 AI Evals 基线（已读取真实文件）

- 注册表 `prompts/registry.yaml` 当前 active 知识提示词：`memory.knowledge.organize.v3`，`sha256=01665dd4c6ebeb8037aeca839889fa1b9545359d04c69113e5812ae37c2eda61`，`schema_version=knowledge-suggestion-v1`。
- 已有的 phase9 知识评测文件 `evaluation/runs/phase9-v03-knowledge-v3-r01.scored.json`：
  - `KNOWLEDGE_ORGANIZE`：8/8 executed，结构有效率 1.0（100%），端到端成功率 1.0，input_tokens_known=6019，output_tokens_known=7204，latency_ms_p50=8875，latency_ms_p95=18390，语义 `NOT_MEASURED_AWAITING_HUMAN_REVIEW`。
  - 语义盲评（人工不告知来源的评分）在 v3 修复后未重跑：见 `docs/decision-log.md` UX-D34。
- 开发前动作：记录上述 active Prompt 文件/版本/SHA-256 与评测文件路径，作为实现后对比基线；实现只新建 `v4`，不得改动其他 Prompt 文件/hash。

### 1.4 性能基线（无现成数值，先测量）

- 当前 Q11 没有新页面的数值性能目标，不编造毫秒阈值。
- 开发前在**临时/隔离数据库副本**（不碰正式库）构造合成数据：1,000 条 SourceRecord（覆盖三类及严格私密）、200 个 Person、500 条 CurrentArchive，记录现有 `/search`、`/knowledge`、`/people`、`/library` 列表查询的响应耗时与 `EXPLAIN QUERY PLAN`，命名保存为 `perf-baseline-r3` 记录（不提交含敏感数据的生成库）。
- 实现后以同数据量测量新增展示页/人物/传记年份/删除预览/知识整理列表的 p50/p95 与查询计划，与基线对比并报告。

---

## 二、现有架构、可复用能力与关键文件定位

### 2.1 现有分层

| 层 | 位置 | 本轮复用与改动 |
|---|---|---|
| 应用入口/中间件/路由注册 | `app/main.py` | 新增 organize/display/manage/life 路由模块注册；既有 auth/CSRF/闲置锁中间件不改 |
| Web 路由 | `app/web/routes.py`、`records.py`、`knowledge.py`、`people.py`、`styles.py`、`biography.py`、`exports.py`、`deletions.py`、`library.py`、`days.py`、`day_review.py`、`search.py`、`grants.py`、`jobs.py`、`reviews.py`、`archives.py` | 页面 GET 归位/重定向；既有动作端点尽量保留路径以降低测试影响；新增薄路由适配器 |
| Web 公共能力 | `app/web/forms.py`（CSRF/安全 next/unlock 映射）、`templates.py`、`safe_display.py` | 更新 `safe_unlock_next_path` 对新路径/下载 POST/删除 section 的映射 |
| 领域服务 | `app/capture/service.py`、`knowledge/service.py`、`knowledge/review.py`、`knowledge/workflow.py`、`people/service.py`、`identity/service.py`、`styles/*`、`biography/*`、`exports/service.py`、`deletion/service.py`、`inbox/query.py`、`search/*` | 复用为主，按需新增方法/校验/字段 |
| 数据模型/迁移 | `app/*/models.py`、`migrations/versions/0023_r2_d_biography.py` | 新增 0024 迁移；修改 3 组模型，新增 1 张表 |
| Prompt 资产 | `prompts/registry.yaml`、`prompts/memory.knowledge.organize.v3.md`、`app/schemas/knowledge_suggestion.py` | 新增 v4 文件 + schema v2 文件/注册；保留 v3 |
| 前端模板 | `templates/shell.html`、各业务模板、`static/app.css` | 五板块导航重排；页面模板复用/改造；新增 organize/display/manage 模板；无图标、无前端框架 |
| 测试 | `tests/**`（包含 web/knowledge/people/exports/deletion/prompts/db/identity/e2e 等） | 按 AC 扩展/调整；保持既有行为断言不被削弱 |

### 2.2 关键发现与必要修正

1. **知识 Workflow 历史硬编码**：`app/knowledge/workflow.py:52` 当前固定 `load_version("memory.knowledge.organize", "v1")`，并固定用 `StructuredOutputContract("knowledge-suggestion-v1", KnowledgeOrganizeOutput)`；而 `AnalysisJob.prompt_version` 在 `app/jobs/service.py:137-143` 已按 active 版本固定。本轮改为读取 `job.prompt_version`（缺失时才回退），同时把 contract 切到 `knowledge-suggestion-v2`；否则新增 v4 不会真正生效。此改动需同步 `app/web/grants.py:152`（KNOWLEDGE_ORGANIZE 的 `schema_version` 从 v1 改 v2，建议抽常量）。
2. **记录创建/分类集中在 CaptureService**：`CaptureService.create_text_record` / `update_metadata` 已包含幂等、版本、隐私、事件时间、审计与“已有 KnowledgeItem 不允许改类型”保护；分类页可直接复用，不必新建平行写入逻辑。
3. **删除中心已具备备份/确认/幂等/清理**：`DeletionService` 的 `_records` / `_archives` / `execute` 与 `app/web/deletions.py` 表单基础完整；只需给 `DeletionScope` 增加 `section` 约束和校验，不改备份/恢复机制。
4. **知识词表/标签已有完整逻辑**：`KnowledgeTag`、`KnowledgeService.add_confirmed_tags`、AI 标签审核、相似提示、关联档案均存在；本轮只补 `knowledge_tag_preset` 下拉来源和三类枚举。
5. **人员页面已有确认/改名/合并/撤销/解除关联**：`PersonService` 已覆盖大部分人物生命周期；新增手工创建与档案字段即可。
6. **导出服务已完整支持 ZIP/JSON/Markdown/一次性下载**：只需在 `_build_documents` 增加 `persons`、升 schema v2，并将下载路由改为 POST+CSRF。
7. **登录/改密/闲置锁在 IdentityService**：`OwnerCredential`、`AuthSession`、`verify_credentials`、失败锁定、`revoke_all_sessions` 已存在；改密可复用这些原语，不新建认证体系。
8. **知识回填服务能力可复用**：`KnowledgeService.list_backfill_records` / `backfill_from_knowledge_record` 已存在；删除 Web 页面 `/knowledge/backfill` 时把该能力挂到知识整理页即可，服务方法保留。

---

## 三、增量功能与技术方案

### 3.1 数据模型与 Alembic 0024

新增单一迁移 `migrations/versions/0024_r3_ia_foundation.py`（若 SQLite 批量重建顺序复杂可拆 0024/0025，但最终 head 唯一，当前按单迁移设计）：

1. **`source_record` 增加 `memory_category`**
   - 列：`String(16) NULL`；`CheckConstraint` 表达 `(record_kind='MEMORY' AND memory_category IN ('DAILY_NOTE','RECALL')) OR (record_kind<>'MEMORY' AND memory_category IS NULL)`。
   - 回填：`UPDATE source_record SET memory_category='DAILY_NOTE' WHERE record_kind='MEMORY' AND memory_category IS NULL`（按负责人 Q2 确认）；`UNCLASSIFIED`/`KNOWLEDGE` 保持 NULL。
   - 索引：新增组合索引 `(owner_id, record_kind, memory_category, deleted_at, record_date)`；模型 `app/capture/models.py` 增加列与 CheckConstraint。
   - 注意：SQLite 加带 CHECK 约束的列需在事务内安全处理（可先加可空列+回填，再以 batch_alter_table 建约束/索引；模型测试覆盖）。

2. **知识类型迁移（四类 → 三类）**
   - 在 `app/knowledge/models.py` 把 `KNOWLEDGE_TYPES` 改为 `("BOOK_EXCERPT", "LIFE_INSIGHT", "COPYWRITING")`，新增标签映射常量 `KNOWLEDGE_TYPE_LABELS`。
   - 数据迁移 SQL（在重建 CheckConstraint 前）：
     - `BOOK_EXCERPT` → `BOOK_EXCERPT`
     - `PERSONAL_EXPERIENCE` → `LIFE_INSIGHT`
     - `QUOTE` / `EXTERNAL_EXPERIENCE` → `COPYWRITING`
     - 同步修正 `origin_class`：`LIFE_INSIGHT`→`PERSONAL_SUMMARY`，其余→`EXTERNAL_CONTENT`
     - 同样迁移 `knowledge_suggestion.suggested_type` 与 `suggested_origin`；`source_json` 不删除，读取时只取 `title/author`。
   - 使用 `op.batch_alter_table("knowledge_item")` 重建表更新 `ck_knowledge_type` 等约束，保持 `knowledge_tag`、`knowledge_suggestion` 等外键不悬空；迁移前后执行 `PRAGMA foreign_key_check`（测试）。
   - `source_reference / source_version / page_or_location / source_note` 列保留不删；迁移不回填/不清空。
   - 保留 old enum 常量仅用于迁移/兼容测试，应用层只接受新枚举。

3. **`person` 增加档案列**
   - 新增 nullable 列：`gender String(16)`、`relationship String(100)`、`birthday String(20)`、`zodiac String(20)`、`personality String(500)`、`phone String(50)`。
   - `gender` 允许 `MALE/FEMALE/OTHER` 或 NULL（服务层校验，可选加 CHECK）；旧数据保持 NULL。
   - 模型 `app/people/models.py` 更新；不新建 profile 表（避免额外 join 与迁移复杂度）。

4. **新增 `knowledge_tag_preset` 表**
   - 字段：`id`(UUID PK，复用 UUIDPrimaryKeyMixin)、`owner_id`、`name String(50)`、`created_at`；唯一约束 `(owner_id, name)`；索引 owner。
   - 种子迁移：`INSERT OR IGNORE ... SELECT DISTINCT owner_id, TRIM(name) FROM knowledge_tag WHERE status='CONFIRMED' AND TRIM(name)<>''`；去重后的初始预设词表；空库为空。
   - 模型放在 `app/knowledge/models.py` 或独立 `preset_models.py`（建议同文件减少导入面）。

5. **迁移验证与回滚**
   - `downgrade()` 逆向恢复四类枚举（`LIFE_INSIGHT`→`PERSONAL_EXPERIENCE`、`COPYWRITING`→`QUOTE`、`BOOK_EXCERPT`不变），删除新列/表/索引/约束；明确指出 `COPYWRITING` 回滚为 `QUOTE` 属近似（旧 `EXTERNAL_EXPERIENCE` 信息在合并后无法精确还原），**精确回滚以迁移前 `backup/` 快照为准**。
   - 0024 升级前检查：无 `QUEUED/RUNNING` 的 `KNOWLEDGE_ORGANIZE` 任务（见 3.3），否则先等待/显式处理，避免新 schema 与旧任务错配。
   - 新库 `alembic upgrade head`、旧库 0023→0024（带合成四类数据/旧 MEMORY/tag 数据）、`alembic check` 无漂移；`tests/db/conftest.py` 动态 CURRENT_REVISION 不需要硬编码旧 0023 的地方同步。

### 3.2 领域服务改造（最小变更）

#### CaptureService（`app/capture/service.py`）
- 新增校验函数 `_validate_memory_category(record_kind, memory_category)`：
  - `MEMORY` 必须且只能是 `DAILY_NOTE`/`RECALL`；
  - `UNCLASSIFIED`/`KNOWLEDGE` 必须为 `None`。
- `create_text_record(..., memory_category: str | None = None)`：校验后写入；`_request_hash` 加入 `memory_category`（防同 form_key 不同子类型重放）；审计 metadata 增加 `memory_category`。
- `update_metadata(..., memory_category: str | None = _UNSET)`：保留现有调用兼容（省略时沿用旧值）；变化时加入版本化 UPDATE、审计 metadata 增加 new/old category；已有 KnowledgeItem 时保留 `KNOWLEDGE_KIND_LOCKED` 阻断。
- 新增 `classify_record(owner_id, record_id, expected_version, target)`：把 `DAILY_NOTE/RECALL/KNOWLEDGE` 映射到 `(record_kind, memory_category)`，读取当前 privacy/event_time 后调用统一的 metadata 更新路径，供消息分类页使用（避免前端拼字段覆盖其他元数据）。
- 不加新表、不改 form_key/幂等/长度校验语义。

#### KnowledgeService / Review / Workflow / Schema
- `app/knowledge/models.py`：三类常量 + `KnowledgeTagPreset`。
- `app/knowledge/service.py`：
  - `KNOWLEDGE_TYPES` 自动变三类；`create_from_record`/`update_classification` 的 expected_origin 改为 `LIFE_INSIGHT→PERSONAL_SUMMARY`、`BOOK_EXCERPT/COPYWRITING→EXTERNAL_CONTENT`。
  - `KnowledgeSourceInput` 新面：`title`、`author` 两项生效；旧字段保留为兼容属性（供旧数据/旧测试），但新表单只传 title/author；`update_source` 只写 `source_title/source_author`（旧扩展列不触碰）；`_source_values` 只校验/返回 title/author（或分 `legacy` 标记）；`source_status` 语义按是否有值。
  - `add_confirmed_tags` 保持不变；新增 `list_preset_tags(owner_id)` 返回预设标签列表；手工标签仍走 `add_confirmed_tags`，不写 preset 表。
  - `list_backfill_records` 保留，Web 入口改到知识整理页；`search` 的 `source` 过滤只匹配 title/author（旧 reference 匹配可移除/兼容）。
- `app/knowledge/review.py`：`decide` 的 expected origin 映射改为新三类；source 差异比较仅 `title/author`；旧迁移 suggestion 可正常决定。
- 新 schema：`app/schemas/knowledge_suggestion_v2.py`：
  - `KnowledgeSourceSuggestionV2` 仅 `title`(≤300)/`author`(≤200)，`extra="forbid", strict=True`。
  - `KnowledgeOrganizeOutputV2`：`schema_version: Literal["knowledge-suggestion-v2"]`，`knowledge_type: Literal["BOOK_EXCERPT","LIFE_INSIGHT","COPYWRITING"]`，`origin_class` 同两值（可加模型校验保证 `LIFE_INSIGHT↔PERSONAL_SUMMARY` 一致），`tags` 最多8，`source` V2。保留旧 `knowledge_suggestion.py` v1 供历史文件/测试。
- `app/knowledge/workflow.py`：
  - 从 `job.prompt_version` 加载 Prompt（修复硬编码 v1）；缺失时回退 `"v4"`；
  - 使用 `StructuredOutputContract("knowledge-suggestion-v2", KnowledgeOrganizeOutputV2)`；
  - persist 写 `source_json=output.source.model_dump()`（只有 title/author）；沿用 strict/owner/版本安全阻断逻辑不变。
- `app/web/grants.py`：KNOWLEDGE_ORGANIZE 的 `schema_version` 改 `knowledge-suggestion-v2`（建议从 schema 模块导出常量）。
- Prompt 资产：
  - 新建 `prompts/memory.knowledge.organize.v4.md`：以 v3 为基底，只改：知识分类枚举/中文标签为三类、来源只要求 title/author（选填）、来源不得包含版本/章节/页码/其他字段、保留原有反偷懒/严格输出/安全约束。
  - `prompts/registry.yaml` 登记 v4：`schema_version: knowledge-suggestion-v2`、新 sha256、changelog、updated_at、allowed_variables 不变；待离线契约/黄金集回归通过且真实小样本评估批准后，v4 active、v3 deprecated（回滚只改指针，但需与代码联动回滚，见第七节）。
  - 其他 Prompt 文件/hash/active 零改动。

#### PersonService（`app/people/service.py`）
- 新常量/校验：gender 三值、各字段长度、strip 归一化为 None；拒绝超长/非法值并抛 `PersonError("PERSON_PROFILE_INVALID")`（沿用现有错误模式）。
- `create_manual(owner_id, display_name, *, gender=None, relationship=None, birthday=None, zodiac=None, personality=None, phone=None) -> Person`：校验非空 display_name，创建 `identity_status='CONFIRMED'`、`confirmed_at=now`、`updated_at=now`；写入档案字段；同名允许、不自动合并；审计记录 `PERSON_CREATED`（不含手机号等字段值）。
- `update_profile(owner_id, person_id, **fields)`：仅更新档案字段/display_name，校验 owner；沿用 rename 的 owner 校验风格；不改变 status/mentions/merge；审计只记字段名集合，不记值。
- 候选确认时可选补充字段：在 Web 层 decide 成功后若提交了可选档案字段再调用 `update_profile`（避免破坏 decide 既有签名/测试）。
- `get_relation_graph`/timeline 等方法保持不变（档案字段可随后续展示使用，本轮不改图谱逻辑）。

#### IdentityService / Settings（`app/identity/service.py`、`app/config.py`）
- `Settings.idle_lock_seconds` 默认 `900 → 10800`；`IdentityService.__init__` 的默认参数同步（或确认只从 settings 注入）；`.env.example`、`docs/deployment.md` 同步。
- 新增 `change_password(owner_id, *, current_session_id, current_password, new_password) -> None`：
  - 先查 `login_lock()` 如已锁定抛 `IdentityError("LOGIN_LOCKED")`；用 `verify_credentials(current_password)` 校验；
  - 校验新密码（复用 `PasswordHasher` 的长度常量/策略，12–1024，拒绝与旧相同/确认不一致在 Web 层或服务层校验）；
  - 失败调用 `record_failed_login()` + 审计 `PASSWORD_CHANGE_FAILED`（无密码）；成功更新 `OwnerCredential.password_hash`/`updated_at`，`revoke_all_sessions` 排除当前 `AuthSession.id`（需新增只撤销其他会话的 update 语句），`clear_login_failures()`，写审计 `PASSWORD_CHANGED`（元数据不含 hash/密码）。
  - 不改 `initialize_owner` 的 CLI 轮换行为与单 owner 绑定。

#### ExportService（`app/exports/service.py`）
- `EXPORT_SCHEMA` 升为 `"memory-export-v2"`（manifest/index/knowledge 引用统一同步；旧导出文件保留不动）。
- 新增 `_build_person_documents(owner_id, records)`：
  - 查询与导出记录通过 `PersonMention.source_record_id IN (...)` 关联的去重 Person（owner 过滤）；
  - 加上 owner 手工创建且没有任何 `PersonMention` 的 Person（按无 mention 的 CONFIRMED 人物识别，或实现时加显式判定）；
  - 输出字段：`person_id, display_name, gender, relationship, birthday, zodiac, personality, phone, mention_record_ids`；不输出 merge 内部快照/其他 owner 数据。
- `_build_documents` 返回 index 增加 `persons`（`index.json` 含 `schema_version` v2 + `records` + `persons`）；manifest 增加 `person_count` 与 `content_manifest.person_profiles=true`；保持原 records/knowledge 字段完全兼容。
- `ExportService.create` 的 ZIP 写入逻辑按当前 `_build_documents` 返回值做最小适配。

#### DeletionService（`app/deletion/service.py`、`app/web/deletions.py`）
- `DeletionScope` 新增 `section: str | None = None`；`canonical()` 仅当 `section is not None` 时加入该键（保证旧无 section 的 request_hash 不变）；`request_hash` 自动覆盖。
- 增加 `SECTION_VALIDATORS`/SQL 条件：
  - unclassified: `record_kind='UNCLASSIFIED'`
  - daily: `record_kind='MEMORY' AND memory_category='DAILY_NOTE'`
  - recall: `record_kind='MEMORY' AND memory_category='RECALL'`
  - knowledge: `record_kind='KNOWLEDGE'`
- `_records` 在 owner/deleted 基础上应用 section 条件；若 `scope_type='RECORDS'` 且返回数量不等于提交 ID 数，抛新错误 `DELETION_SECTION_SCOPE_INVALID`（400；不泄露其他记录内容）。模式校验：`section in {'unclassified','knowledge'}` 且 `mode='ARCHIVE'` → `DELETION_MODE_INVALID`。
- `preview` 返回增加 `section` 与板块文案（不改变安全文案核心）；`web/deletions.py` 从 query/form 读取 `section`，校验必填、非法 section 返回 400/403 导向；`/deletions` 无 section 访问返回 400 提示从整理板块进入；`delete_record_page` 按记录类型自动推导 section 或保留内部调用。
- 模板 `deletions/new.html`、`confirm.html` 增加隐藏 section、板块名称展示、按钮标题；备份/确认短语/幂等/清理代码逻辑不动。

#### 新增查询/编排模块
- `app/organize/query.py`：`list_memory_records(owner_id, memory_category, record_day=None)` 返回 SourceRecord 列表；`list_unclassified` 复用 `app/inbox/query.py`；包含展示/删除入口所需 meta。避免把查询逻辑塞进模板/路由。
- `app/display/query.py`：
  - `search_daily_notes(owner_id, q, date_from, date_to)`：SourceRecord（MEMORY/DAILY_NOTE、未删）+ left join CurrentArchive；q 匹配 current_text 或 archive.current_text（按需）；返回 `(record, archive)`。
  - `search_recalls(owner_id, q, event_from, event_to)`：同上 + 事件日期条件（`event_time_precision in ('YEAR','MONTH','DATE')` 按 `event_time_value` 前缀/区间比较，构造 SQL 条件）；无日期筛选返回全部并标 unknown/fuzzy；有日期筛选时排除 UNKNOWN/AGE_RANGE/FUZZY。
  - 知识展示直接复用 `KnowledgeService.search(owner_id, knowledge_type=..., tag=..., keyword=...)`（已按 CONFIRMED + owner + deleted 过滤），并新增 `list_confirmed_tags(owner_id)` 供标签下拉。
  - 统一 `q` 去空白、≤200 字符校验（复用/对齐 `MAX_QUERY_CHARS=200`）。
- `app/biography/timeline.py`：纯查询/聚合函数 `build_year_timeline(owner_id, date_from=None, date_to=None)`：
  - 查询 `CurrentArchive JOIN SourceRecord`（owner、未删）；按 3.8 的展示日期规则计算 `display_date`：DATE 事件日期优先；YEAR/MONTH 用 `event_time_value` 年/月首日；否则记录日；解析失败安全回退记录日；
  - 按年份倒序分组、条目按日期倒序；日期范围过滤基于 `display_date`；返回结构供模板渲染；所有日期解析不抛 500。
- `app/knowledge/presets.py` 或在 KnowledgeService 内：读取/校验预设标签；不在本轮提供维护 UI。
- `app/people/profile.py`（可选小模块）：字段常量与校验函数，供 service/web 复用，避免重复。

### 3.3 路由、页面与交互状态设计

#### 路由组织原则（最小改动）
- **页面 GET 路由**使用新五板块路径；**既有动作 POST 路由**尽量保留原路径作为内部端点（表单 action 指向它们），避免一次性重命名所有写入端点导致大量测试/链接风险；如果旧页面 GET 与新页面冲突，则旧 GET 返回 303 到新页面。
- 所有新页面统一用 `load_current_session` + `require_page_session`，沿用 CSRF token 传递（`auth.csrf_token`）与模板 `_render`；不引入任何客户端 JS 框架。

#### 新增/调整的 Web 模块
| 模块 | 职责 |
|---|---|
| `app/web/records.py`（扩展） | `/` 每日小记记录；新增 GET `/record/recall`、`/record/knowledge`；`POST /records` 增加 `capture_kind`（daily/recall/knowledge，默认 daily）；成功跳回对应记录页（`?created=1`）不再跳 `/inbox`；原 `/inbox` GET 303 → `/organize/classify` |
| `app/web/organize.py`（新建） | GET `/organize/classify`、`/organize/daily`、`/organize/recall`、`/organize/daily/styles`、`/organize/recall/styles`、`/organize/knowledge`（若知识页面复用 context builder 也可由 knowledge.py 输出）；POST 分类动作 `/organize/classify/{record_id}`；知识待分类记录创建动作 `/organize/knowledge/records/{record_id}/classify`；风格页共享样式服务过滤逻辑 |
| `app/web/knowledge.py`（调整） | 保留 `/knowledge/*` 动作端点；删除 `/backfill` GET/POST 及模板；抽出 `build_knowledge_page_context` 供 `/organize/knowledge` 使用；调整分类/来源/标签表单字段（三类、title/author、预设下拉）；来源表单兼容旧数据；`/knowledge` GET 303 → `/organize/knowledge` |
| `app/web/styles.py`（调整） | 抽出候选列表 context builder，支持 `memory_category` 过滤；`/styles` GET 303 → `/organize/daily/styles`；既有候选动作端点保留 |
| `app/web/people.py`（调整） | 抽出现有列表/候选/合并上下文的渲染，新增 GET `/life/people` 别名或由 `life.py` 包装；新增 POST `/life/people`（手工创建）与 `/life/people/{id}/profile`（编辑）；既有 `/people/{id}/decide|rename|merge|...` 动作保留；`/people` GET 303 → `/life/people` |
| `app/web/biography.py`（调整） | 页面向年份时间线增加 context（调用 `timeline.build_year_timeline`）；`/biography` GET 303 → `/life/biography`（或新增 `/life/biography` GET 渲染同一 context）；既有 `/biography/new|generate|{id}/review|...|export` 端点保留 |
| `app/web/display.py`（新建） | GET `/display/daily`、`/display/recall`、`/display/knowledge`；只读查询/搜索/筛选、分页；GET-only，POST 路由不存在（405） |
| `app/web/manage.py`（新建） | GET `/manage/privacy`；POST `/manage/privacy/reveal`、`/manage/privacy/unstrict`；GET `/manage/security`；POST `/manage/security/password`；使用 `IdentityService`/`CaptureService`/`AuditService` |
| `app/web/routes.py`（调整） | `/calendar` 303 → `/display/daily`；`/search` 303 → `/display/daily?q=...`；`/settings` 303 → `/manage/security`；`/settings/privacy` 303 → `/manage/privacy`；保留 login/unlock/logout/api auth；把 PAGES 中废弃入口移除或保留空壳 |
| `app/web/exports.py`（调整） | 保留 `/exports` 页面/动作；`/{id}/download` 改为 POST + CSRF（无 CSRF 403）；模板改为 POST 表单；页面 active 归入管理 |
| `app/web/deletions.py`（调整） | section 参数贯穿 GET/POST/confirm；无 section 拒绝；页面 active 归入整理或保持内部 |
| `app/web/forms.py`（调整） | `safe_unlock_next_path` 将 `/organize/*`、`/display/*`、`/life/*`、`/manage/*`、`/record/*`、`/deletions?section=...`、`/exports/{id}/download` POST 映射到安全 GET 目标；移除/更新 `/knowledge/backfill` 等旧规则；防止解锁后丢失筛选参数或重放 POST |

#### 关键交互流程
1. **记录**：`/`、`/record/recall`、`/record/knowledge` 复用同一捕获表单模板（`templates/capture_form.html` 或改造 `today.html` 参数化），提交 hidden `capture_kind`；服务端只信映射；严格私密勾选保留；成功 303 回对应页 `?created=1`。
2. **消息分类**：`/organize/classify` GET 只列 `UNCLASSIFIED`（支持全部/隐私筛选）；每行三按钮分别 POST `/organize/classify/{record_id}`（含 CSRF/expected_version/target），调用 `CaptureService.classify_record`；成功 303 回来；目标记录从默认列表消失；提供「去整理」链接；删除按钮 → `/deletions?section=unclassified`。
3. **每日小记整理**：`/organize/daily` GET 列 DAILY_NOTE（按记录日分组/筛选）；动作区：
   - 「调整内容」链接现有 `/records/{id}/edit` 两步确认；
   - 「人名提取」→ 可选记录表单直接 POST 既有 `/analysis/grants/preview`（action=FACT_EXTRACT，隐藏 csrf/record_ids）→ 既有授权预览/任务链；完成后「去人物确认」→ `/life/people`；
   - 「风格改写」→ POST 既有 `/analysis/grants/preview`（action=STYLE_REWRITE、style、source_type）→ 预览/任务；风格候选链接 `/organize/daily/styles`（底层 `/styles/{id}/...` 动作不变）；
   - 「删除数据」→ `/deletions?section=daily`。
4. **回忆拾取整理**：`/organize/recall` 同构但过滤 RECALL、显示事件时间/记录日；「补充年月日」链接 `/records/{id}` 元数据表单（已含事件时间字段）；「详细补充内容」只提供手工编辑；风格页 `/organize/recall/styles`；删除 `/deletions?section=recall`。
5. **知识目录整理**：`/organize/knowledge` GET 复用 `list_knowledge` 上下文 + 追加 `pending_records`（`list_backfill_records`）；每条已有条目表单：类型三选一下拉、来源仅 title/author（仅 BOOK_EXCERPT 显示）、标签预设多选 + 逗号手输、现有 AI 建议/相似/关联/标签审核；待分类记录表单 POST `/organize/knowledge/records/{record_id}/classify` 调 `backfill_from_knowledge_record`（三类 + 可选来源/标签）；删除按钮 → `/deletions?section=knowledge`；旧 `/knowledge/backfill` 405/404。
6. **展示三页**：GET-only；表单 `method="get"`，各自 q/date/type/tag 筛选；列表展示当前确认档案或未整理原话标识；展示页不渲染修改/删除/分类表单；详情展开只读文本或链 `/archives/{id}`；分页 `page` 参数（如沿用/统一 page_size）。
7. **人物**：`/life/people` GET 显示所有人物与档案字段、新建表单、现有候选确认/合并/改名/撤销/解除关联；POST `/life/people` 创建 → 303；POST `/life/people/{id}/profile` 更新 → 303；动作校验 CSRF/owner；`/people/...` 旧动作端点保留。
8. **传记**：`/life/biography` GET 显示现有传记列表/生成入口/导出链接 + 年份时间线（年筛选/日期区间 GET 参数）；生成/审核/导出动作仍走既有 `/biography/*`；时间线只读；`/biography` GET 303 到 `/life/biography`。
9. **管理-隐私**：`/manage/privacy` GET 只传 STRICT 记录的元数据（类型/日期/字数），模板不接收正文；POST reveal 校验密码后仅渲染所查记录的正文（不落 cookie 解锁标记）；POST unstrict 需 `confirmed=1` + `expected_version`，调用 `CaptureService` 元数据更新路径改为 NORMAL；失败/锁定沿用既有登录失败锁定。
10. **管理-安全**：`/manage/security` GET 显示闲置锁分钟（`settings.idle_lock_seconds // 60`）、7 天期限与改密表单；POST password 调 `IdentityService.change_password`；成功 303 回安全页（当前会话保持、其他会话撤销）；错误渲染 4xx 可理解信息。
11. **导出**：`/exports` 仍为管理-导出入口；详情页下载按钮为 POST 表单（csrf）；`download_export` POST-only 调 `_valid_csrf` 后执行原一次性下载逻辑；ZIP index 带 `persons`。
12. **删除**：四整理页各有「删除数据」→ `/deletions?section=<...>`；`deletions/new.html` 隐藏 section；preview/execute 复用原安全流程但服务端限定 section；确认页显示板块名；无 section 访问 400。

#### 模板与静态资源
- `templates/shell.html` 五组导航（桌面侧栏+移动底部），无图标；为兼容现有模板 active 值，在 shell 映射旧 token 到新板块高亮，同时新页面使用新 token。
- 复用现有 `base.html`/`app.css` 组件样式（form/card/notice/table/button），仅新增少量布局类（五板块导航分组、时间线、只读展示 badge），不引入 CSS 框架/图标库。
- 新增模板：`templates/capture/record.html`（或参数化 today）、`templates/organize/classify.html`、`daily.html`、`recall.html`、`templates/display/daily.html`、`recall.html`、`knowledge.html`、`templates/manage/privacy.html`、`security.html`；改造：`shell.html`、`knowledge/list.html`、`styles/list.html`、`people/list.html`、`biography/list.html`、`exports/detail.html`、`deletions/new.html`、`deletions/confirm.html`、`records/detail.html`（分类三选含子类型）、`records/edit*`（回跳保持来源页或整理页）；删除 `templates/knowledge/backfill.html`、原 `settings/privacy.html` 内容迁移后可按兼容保留或重定向。

#### 安全与权限设计
- 所有写操作：`load_current_session`/`require_page_session` + `_valid_csrf`（或统一 helper），owner 强校验；展示页无写路由。
- 密码 reveal/改密：密码不落日志/审计/URL；错误提示统一；失败计入 `LoginAttemptState`（复用 `record_failed_login`/锁定检查）；改密撤销其他会话但保留当前会话。
- 严格私密：列表 HTML 默认不包含正文；授权/Workflow 仍排除 STRICT（现有逻辑不动）；导出只包含明确范围的 STRICT 原文（既有导出即如此，新 persons 不改变）。
- 删除/导出：scope 校验在服务层完成，不能只靠前端隐藏字段；备份失败阻断等既有保护全部保留。
- `safe_unlock_next_path` 更新覆盖新路由，避免解锁后跳转被降级成 "/" 或重放 POST；新 POST 仍映射安全 GET。

### 3.4 技术选型与替代方案

| 决策点 | 采用方案 | 替代方案 | 选择理由 |
|---|---|---|---|
| 记录子类型存储 | `source_record.memory_category` 新增可空列 + CHECK | 新建子表 / 扩展 `record_kind` 枚举 | 最小迁移、保留旧枚举语义与全部既有查询/授权/删除逻辑；新表过度设计 |
| 知识分类枚举 | 新三类枚举值，迁移旧四类并废弃旧值 | 保留旧四类只改中文标签 / 映射表 | 负责人明确“四类废弃”；enum 值清晰，避免旧值继续写入 AI/表单；迁移数据可控 |
| 人员档案字段 | 在 `person` 加 nullable 列 | 新建 `person_profile` 1:1 表 | 只读/编辑简单、无需额外 join；字段固定且数量少 |
| 固定标签词表 | 新表 `knowledge_tag_preset` + 迁移种子 | 写死在代码常量 / JSON 配置 | 支持按 owner 存储与后续扩展，SQLite 小表成本低；不需要后台 UI |
| 页面架构 | 继续 FastAPI + Jinja2 服务端渲染 | 引入 SPA / 前端框架 / HTMX | 现有模板与安全中间件完整、个人工具无需 SPA；避免引入新技术与双端状态 |
| 隐私查看控制 | 每次 POST 重验密码，单次渲染正文 | 会话内保持解锁 / 新增加密的隐私空间 | 复用现有校验与锁定，成本低且安全；加密空间成本高风险高，列入非目标 |
| 导出下载 | POST + CSRF 表单，沿用一次性下载/后台清理 | 保留 GET + 一次性 token | 修复 CSRF 状态变更；POST 是现有框架最小修复，不引入 token 表 |
| 知识 Prompt 升级 | 新文件 v4 + 独立 schema v2 类，旧 v3/v1 保留 | 原地改 v3 / 复用 v1 加 union | 遵守 Prompt 版本只读/审计/回滚规范；v2 严格拒绝旧字段与新枚举 |
| 旧页面动作端点 | 保留原 POST 路径，仅迁移 GET 页面与新动作 | 全部改成 `/organize/...` 前缀 | 减少 500+ 测试与模板改动面，降低回归风险；旧 URL 通过 303 兼容 |

---

## 四、预计修改范围与影响分析

### 4.1 文件/模块影响清单（主要）

| 范围 | 文件 | 变更类型 | 说明 |
|---|---|---|---|
| 数据模型/迁移 | `app/capture/models.py`、`app/knowledge/models.py`、`app/people/models.py`、`migrations/versions/0024_r3_ia_foundation.py`、`tests/db/test_migrations.py` 等 | 修改/新增 | 见 3.1 |
| 捕获/分类服务 | `app/capture/service.py`、`app/web/records.py`、`templates/today.html` 等 | 修改 | 子类型、三入口、分类动作、跳转 |
| 知识服务/AI | `app/knowledge/service.py`、`review.py`、`workflow.py`、`handler.py`、`app/web/knowledge.py`、`app/web/grants.py`、`app/schemas/knowledge_suggestion*.py`、`prompts/memory.knowledge.organize.v4.md`、`prompts/registry.yaml`、`templates/knowledge/*` | 修改/新增/删除 | 三类、来源精简、预设标签、回填页移除、Prompt v4、schema v2 |
| 风格/整理 | `app/web/organize.py`、`app/web/styles.py`、`app/web/grants.py`、`templates/styles/list.html`、`templates/organize/*` | 新增/修改 | 页面归位、子类过滤、授权流程复用 |
| 展示 | `app/display/query.py`、`app/web/display.py`、`templates/display/*`、`templates/shell.html` | 新增/修改 | 三只读页+搜索筛选 |
| 人物/传记 | `app/people/models.py`、`app/people/service.py`、`app/people/*`、`app/web/people.py`、`app/web/biography.py`、`app/biography/timeline.py`、模板 | 修改/新增 | 档案字段、手工创建、年份时间线 |
| 管理 | `app/web/manage.py`、`app/identity/service.py`、`app/config.py`、`templates/manage/*`、`templates/settings/privacy.html`（迁出）、`.env.example`、`docs/deployment.md` | 新增/修改 | 隐私、改密、3h 闲置锁 |
| 导出/删除 | `app/exports/service.py`、`app/web/exports.py`、`app/deletion/service.py`、`app/web/deletions.py`、`templates/exports/detail.html`、`templates/deletions/*` | 修改 | persons v2、POST 下载、section 限定 |
| 路由/导航 | `app/main.py`、`app/web/routes.py`、`app/web/forms.py`、`templates/shell.html`、静态 CSS | 修改 | 注册新路由、重定向、解锁路径映射 |
| 测试 | `tests/web/*`、`tests/knowledge/*`、`tests/people/*`、`tests/exports/*`、`tests/deletion/*`、`tests/identity/*`、`tests/prompts/*`、`tests/db/*`、`tests/e2e/*`、`tests/styles/*`、`tests/library/*`、`tests/days/*` | 修改/新增 | 见第六节 |
| 文档 | `docs/03-PRD.md`、`docs/04-UX-design.md`、`docs/05-architecture.md`/`06-tech-selection.md`、`docs/08-test-plan.md`、`docs/09-evaluation-report.md`、`docs/decision-log.md`、`docs/progress.md`、`docs/deployment.md`、`README.md`、`docs/USER-GUIDE.md`、Spec T26 AC-5 | 修改 | 记录 Q1-Q10 决策、路由/配置/v2/Prompt 变更 |

### 4.2 对现有功能、接口、权限、数据、AI、性能的影响

| 维度 | 影响 | 控制措施 |
|---|---|---|
| 现有功能/接口 | 旧页面 URL 多数 303 兼容；POST `/records` 不再默认进未分类而按 capture_kind 归类；导出 schema v1→v2；删除页新增 section 必填；下载 GET→POST；知识旧四类→三类；`/search` `/calendar` `/inbox` `/styles` `/settings` 等 GET 重定向 | 保留旧动作端点；更新所有模板/测试/文档；错误提示保持可理解且不泄露；303 仅内部路径 |
| 数据 | 旧 MEMORY 回填 DAILY_NOTE；知识旧四类映射并合并（QUOTE/EXTERNAL_EXPERIENCE 合并为 COPYWRITING，原始区别丢失，靠备份保留）；旧 legacy source 字段保留；新列全部 nullable；旧 tag 去重生成预设 | 备份快照；测试旧数据升级；downgrade 说明近似性；不删旧列不删正文 |
| 权限/安全 | 新增页面/动作扩大攻击面；隐私 reveal/改密涉及密码；导出新增 PII（phone）；删除范围错误可能导致误删 | 统一 auth/CSRF/owner/版本校验；服务端强制 section/合法性；HTML 不外泄 STRICT 正文；日志脱敏；不改现有认证/CSRF/备份机制 |
| AI 链路 | 知识 Prompt 从 v3→v4、schema v1→v2、知识 workflow 改为读取 job.prompt_version（修复硬编码）；旧待执行 KNOWLEDGE 任务兼容风险；FACT/STYLE/Biography 不变 | 迁移前 drain/取消旧任务；新增契约/回归测试；v4 先过离线测试再切换 active；真实评测先报预算；其他 Prompt hash 断言不变 |
| 依赖 | 不新增 Python 包/前端库/数据库 | `pyproject.toml`/`uv.lock` 应保持不变；新增模板只用 Jinja/CSS |
| 性能 | 展示页新增 join/筛选/LIKE 查询；传记时间线聚合；导出 persons 查询；删除预览 section 条件 | 新增组合索引；复用现有分页/上限；查询计划检查；合成数据测量 p50/p95；不压测不虚构阈值 |
| 兼容性 | 旧链接/旧导出文件/旧 suggestions/旧 SourceRecord/旧 Person 兼容；旧测试大面积更新 | 按“页面别名+保留动作端点+3.1/3.2 迁移”控制；每 Phase 跑定向+全量回归 |

---

## 五、分阶段任务清单、验收与测试计划

> 每个任务采用 TDD（先写/更新测试为红灯，再实现到绿灯）；完成任务后更新 `docs/progress.md` 并运行对应回归。任务依赖顺序如下，允许并行执行互不冲突的测试编写。

| 任务 | 前置 | 内容与主要文件 | 对应验收 | 测试方式 |
|---|---|---|---|---|
| **T0 基线冻结** | — | 提交 T27 Spec/技术方案（当前待确认）；创建基线 tag `v0.5-pre-r3` 与分支；备份当前 DB 到 `backup/`；执行全量 pytest 与 collect-only 记录真实数字；记录 Prompt active/hash 与 phase9 scored 基线；合成性能基线测量 | 基线章节 | 命令输出/报告留档；`git tag`/`git status` 干净；备份可验证 |
| **T1 数据迁移与模型** | T0 | 0024 迁移、`capture/models.py`、`knowledge/models.py`、`people/models.py`、`KnowledgeTagPreset`；动态 head 更新 | AC-MIG-01/02、AC-PRM-01 前置 | `tests/db/test_migrations.py` 新增 0023→0024 合成旧数据升级/回滚/新库/check；模型单元测试 |
| **T2 捕获子类型与分类服务** | T1 | `CaptureService` 新字段/校验/`classify_record`；audit metadata；更新 `tests/capture`、`tests/web/test_records.py` | AC-REC-01~04、AC-CLS-01~03 | 单元 + TestClient：三类型、空白/超长、严格私密、幂等、版本冲突、KnowledgeItem 锁定、跨 owner |
| **T3 知识服务三类/来源/标签预设** | T1 | `KnowledgeService`、`KnowledgeSuggestionService`、类型常量/标签、source title/author、preset 查询；迁移旧四类测试 | AC-KORG-02~05、AC-KORG-06 部分 | 单测 + web 测试：三类 CRUD/拒旧四类/来源限制/预设+手输/旧数据兼容/来源清空保护 |
| **T4 人物档案与手工创建** | T1 | `PersonService.create_manual/update_profile`、字段校验、模板/路由/动作；审计 | AC-PER-01/02 | 单测 + Web：创建/编辑/非法值/跨 owner/同名；旧确认合并测试回归 |
| **T5 身份与配置（闲置锁/改密逻辑）** | T0 | `config.py` 默认 10800、`IdentityService.change_password` + 其他会话撤销、`.env.example`、`tests/test_config`、`tests/identity` 更新/新增 | AC-SEC-01/02/03（服务层） | 单元 + Web：默认值/env 覆盖、改密成功/失败/锁定/边界/会话撤销；既有 idle lock 测试按新值更新 |
| **T6 知识 Prompt v4 + schema v2 + Workflow** | T3 | 新 `prompts/memory.knowledge.organize.v4.md`、registry、`app/schemas/knowledge_suggestion_v2.py`、`knowledge/workflow.py` 读 job.prompt_version、`grants.py` schema 常量、旧 v3 deprecated 切换规则 | AC-PRM-01/02、AC-EVL-01（待批） | Prompt registry/contracts/黄金集离线测试；fake workflow 持久化 v2；旧任务 drain 前置检查；真实评测另报预算 |
| **T7 五板块导航/重定向/解锁路径** | T0/T5 | `templates/shell.html`、`app/main.py`、`app/web/routes.py`、`app/web/forms.py`；页面映射/303/404；注册新路由模块 | AC-NAV-01~05 | Web 测试逐路由、未登录/闲置锁、`safe_unlock_next_path`；更新 `tests/identity/test_web_shell.py` 等 |
| **T8 记录三入口与知识整理页路由** | T2/T3/T7 | `templates/capture`、`records.py` 三页/跳转；`app/web/organize.py`；`knowledge.py` 抽 context、移除 `/knowledge/backfill` 页面/路由/模板、待分类创建动作；`/organize/knowledge` 页面 | AC-REC-01~04、AC-KORG-01/06/07 | TestClient：三入口落库/跳转、旧回填 404、待分类创建条目、超长/CSRF/幂等 |
| **T9 消息分类与每日/回忆整理页+风格页** | T2/T7 | `app/web/organize.py`、`app/organize/query.py`、`templates/organize/*`、`styles.py` 过滤与别名、记录详情元数据子类型；删除按钮链接待 T11 | AC-CLS-01~03、AC-DORG-01~06、AC-RORG-01~05 | Web 测试：列表过滤/分类/风格候选子类隔离/授权链接/事件时间/只读/跨 owner；复用现有 grants/style 测试 |
| **T10 展示三页只读查询** | T2/T3/T7 | `app/display/query.py`、`app/web/display.py`、三个模板、`safe_unlock`/分页；`/search` 303 | AC-DSP-01~04 | Web 测试：只读断言/POST 405/q 200/201 字/日期边界/拒绝非法 type/跨 owner；事件日期 precision 规则单测 |
| **T11 删除范围限定与四按钮** | T1/T2/T7 | `DeletionScope.section`、`DeletionService`、`web/deletions.py`、`deletions/*` 模板、四整理页按钮；旧 `/deletions` 无 section 处理 | AC-DEL-01~04 | 单元 + Web：四 section、越界整批拒绝、ARCHIVE 拒绝、ALL 短语、备份失败、幂等、旧测试回归 |
| **T12 人生-人物页与传记时间线** | T4/T7 | `/life/people` 页面/创建/编辑、`app/biography/timeline.py`、`biography.py` 上下文、`/life/biography`/重定向、模板；日期筛选/只读；导出前验 | AC-PER-01~03、AC-BIO-01/02 | Web 测试 + 时间线单测：年分组/事件年优先/未知日期/日期区间/只读/旧传记流程回归 |
| **T13 导出 v2 与 POST 下载** | T4/T7/T12 | `ExportService._build_person_documents`/EXPORT_SCHEMA v2/`exports.py` POST+CSRF、模板下载按钮；`tests/exports` 更新 | AC-EXP-01~03、AC-PER-03 | 导出服务单测索引 JSON persons/手机号/范围；Web 测试 GET 405 或不可消费、POST+CSRF、过期/幂等/跨 owner；脱敏日志断言 |
| **T14 管理与隐私/安全页面** | T5/T7/T8 | `app/web/manage.py`、`templates/manage/*`、`/settings*` 重定向；隐私 STRICT 列表/隐藏/reveal/unstrict；安全页改密表单；现有 privacy 模板内容迁移 | AC-PRV-01~03、AC-SEC-01~03 | Web 测试：HTML 无 STRICT 正文、密码 reveal 成功/失败/锁定、unstrict 版本/确认、改密/会话、CSRF、跨 owner；`tests/identity/test_web_shell.py` 文案更新 |
| **T15 导出/删除/搜索/旧页面回归清理与文档** | T8-T14 | 全量测试断言更新（旧路由→303、新文案、新枚举、schema v2、900→10800）、T26 AC-5/PRD/UX/test-plan/decision-log/progress/README/deployment/eval 报告；模板编译/compileall/uv lock check | AC-REG-01/02、AC-MIG-02、全部 AC 汇总 | 停 dev server 全量 pytest 0 failed；浏览器冒烟五板块、移动导航、隐私/导出/删除流程；记录真实结果 |

### 关键测试文件调整清单

- 必改（会因导航/路由/枚举/默认值变化失败）：`tests/identity/test_web_shell.py`、`test_idle_lock.py`、`tests/test_config.py`、`tests/web/test_records.py`、`tests/web/test_record_edit.py`、`tests/web/test_search.py`、`tests/knowledge/test_knowledge_web.py`、`test_suggestion_web.py`、`tests/people/test_people_web.py`、`tests/exports/test_web_exports.py`、`tests/deletion/test_web_deletions.py`、`tests/db/test_migrations.py`、`tests/prompts/test_registry.py`、`tests/library/test_day_library.py`、`tests/e2e/*`。
- 新增测试模块建议：`tests/display/`、`tests/organize/`、`tests/manage/`、`tests/biography/test_timeline.py`、`tests/exports/test_person_export.py`、`tests/db/test_migration_0024.py`、`tests/prompts/test_knowledge_v2_contract.py`。
- 默认运行：`python -m pytest -q`（停 dev server）；关键节点先跑定向测试；不通过不得宣称完成。

---

## 六、主要风险、待确认决策与回滚方案

### 6.1 主要风险与缓解

| 风险 | 等级 | 缓解措施 | 验证 |
|---|---|---|---|
| SQLite batch 迁移重建知识表导致索引/FK 异常或旧数据丢失 | 高 | 迁移测试使用含四类/来源扩展/标签/建议的合成旧库；事务与 `PRAGMA foreign_key_check`；迁移前备份；旧列保留 | `tests/db` 升级/降级/新库/check 全过 |
| 旧待执行知识任务与新 v4 schema 不兼容 | 高 | 迁移/切换门禁：检查 `KNOWLEDGE_ORGANIZE` 非终态任务为 0，否则等待/显式处理；workflow 读取 job.prompt_version；旧 suggestion 数据迁移 | 迁移门禁测试 + fake workflow v4 测试 |
| 知识四类合并为三类丢失旧 `QUOTE`/`EXTERNAL_EXPERIENCE` 区分 | 中高 | 备份快照；文档明确合并映射与 downgrade 近似性；迁移前人工确认 Q1 已确认 | 迁移前后 row count/映射断言 |
| 导航/页面大改导致大量既有测试失败或遗留死链 | 中高 | 保留旧动作端点 + 303 兼容 + 逐任务更新测试；shell active 映射；路由清单测试 | AC-NAV 全路由测试 + 全量回归 |
| 隐私管理默认页面或日志泄漏 STRICT 正文 | 高 | 模板不传 STRICT 正文；reveal 校验成功才查询/渲染；日志/审计白名单；测试断言 HTML/日志 | 隐私 Web 测试、安全观察测试 |
| 改密后会话处理不当（把当前会话也撤销/未撤销其他） | 中 | 服务层按 current_session_id 排除当前、撤销其他；测试双会话；密码不落日志 | 身份 Web/单元测试 |
| 导出 GET→POST 改变旧测试/客户端行为 | 中 | 详情页改 POST 表单+CSRF；旧 GET 返回 405（不消费文件）；更新测试/文档；`safe_unlock_next_path` 兼容 | 导出 Web/服务测试 |
| 删除范围错误或旧 ALL 删除误伤其他板块 | 高 | 服务端强制 section 过滤与 ID 归属校验；保留备份/确认短语/幂等；旧 `/deletions` 无 section 拒绝；测试跨 section 整批拒绝 | AC-DEL 全部 + 既有删除回归 |
| 展示页事件日期/年份筛选逻辑在 YEAR/MONTH/UNKNOWN 下边界错误 | 中 | 查询层用专门 helper + 参数化边界表测试；页面标注事件日/记录日 | AC-DSP/AC-BIO 日期边界测试 |
| Prompt v4 语义回归/来源被模型编造 | 中 | v3 基线留档；v4 只改指令层分类/来源约束；离线契约+黄金集测试；人工小样本评测 CRITICAL=0；预算另报 | 评估报告、registry/hash 审计 |
| 新查询/展示页性能退化 | 中 | 组合索引；分页；避免 N+1；合成数据测量并记录查询计划 | 性能测量报告 |
| 工作区/IDE 并行修改、Windows SQLite WAL 锁导致测试 flaky | 中 | 开发前停 dev server、单进程跑全量；工作区分支隔离；不删既有测试；异常按失败处理 | 基线/回归输出 |

### 6.2 待确认决策（实现前需负责人确认的默认项）

规格中的 Q1-Q10 已确认；以下是技术实施层面建议默认，如无异议按默认执行：

1. **旧路由动作端点保留策略**：新页面 GET 使用新路径，既有 POST 动作端点（`/knowledge/*`、`/styles/*`、`/people/*`、`/biography/*` 等）保留内部路径，避免大规模重命名；旧 GET 按规格 303。是否同意？
2. **`/biography` 与 `/life/biography`**：规格 3.1 与 3.2 存在路径表述差异；建议 `/life/biography` 作为页面 GET 路由，`/biography` GET 303 到它，生成/审核/导出动作保留 `/biography/*`。是否同意？
3. **`/deletions` 无 section 访问行为**：建议返回 400 提示从整理板块入口进入（不提供全局删除页）；是否接受？
4. **导出人物范围**：建议导出“导出记录关联到的人物 + 手工创建且无任何来源提及的 CONFIRMED 人物”，不导出无关人物；是否确认？
5. **知识 Prompt 真实小样本评测**：同意先离线契约/黄金集回归，真实 8 例评测另报调用次数与预算获批后执行；切换 active 以批准结果为门禁。
6. **隐私 reveal 交互**：每次重输密码、不持久解锁；如你希望“同一页面 15 分钟内免重复输入”，需增加会话标记并评估安全成本，默认不做。
7. **手工标签是否进入固定词表**：默认不自动进入（已确认 Q4），后续如需维护预设词表另立入口。

> 备注：Q1-Q10 已按建议确认，本节仅为实施路径/交互细节，未确认前不改变业务代码；若均无异议，可开始 T0 → T1 实施。

### 6.3 回滚方案

| 回滚层级 | 做法 | 数据影响/限制 |
|---|---|---|
| 代码/路由 | 回滚本轮实现提交到 `v0.5-pre-r3` 基线；旧路由重定向随代码回滚恢复 | 需同时回滚模板/测试；不触碰数据 |
| 数据库迁移 | 优先使用迁移前 `backup/` 快照精确恢复；如需 `alembic downgrade 0023_r2_d_biography`，仅对隔离副本/确认后执行 | 类型合并映射回滚为近似（`COPYWRITING→QUOTE`），旧 `EXTERNAL_EXPERIENCE` 区分无法恢复；精确恢复用备份 |
| Prompt v4 | registry 指针切回 v3（`status` active/deprecated 对调）并回滚对应 workflow/schema 代码；旧 v3 文件保留 | 新知识条目已写入新三类，回滚 v3 后旧四类 schema 无法直接处理已存在新枚举；必须与 DB 备份/迁移降级配套，不能只改指针 |
| 导出/删除 | 导出 v1 旧文件保留可读；旧数据删除操作不可逆，恢复依赖删除前备份与 manifest；回滚代码不自动恢复已删数据 | 维持既有“无回收站、备份恢复”边界 |
| 闲置锁/密码 | 配置默认回 900 或通过环境变量覆盖；改密后旧密码不回滚（认证数据以备份为准）；会话撤销不可撤销旧会话但可重新登录 | 仅代码回滚不改已更新 credential/hash；审计保留 |
| 失败处置 | 任一 Phase 失败：停止继续写，保留当前分支/WIP，不合并主分支；若已迁移开发库则先修复或恢复备份，再回到基线 | 不通过删除失败测试/放宽断言过关 |

---

## 七、执行顺序摘要

1. 负责人确认本技术方案与 6.2 默认项 → 提交 Spec/技术方案，打基线 tag/分支、备份、跑全量基线、记录 Prompt/性能基线（T0）。
2. T1 迁移模型 → T2 CaptureService → T3 Knowledge 服务 → T4 Person → T5 Identity/config → T6 Prompt v4/schema v2（按依赖分批跑测试）。
3. T7 导航路由 → T8 记录三入口/知识整理 → T9 分类+每日/回忆整理+风格 → T10 展示三页 → T11 删除范围 → T12 人物/传记 → T13 导出 v2 → T14 管理隐私/安全。
4. T15 测试断言/文档/评估/冒烟/全量回归 → 独立 QA/Review → 负责人验收。真实模型评测单独报预算获批后执行，不阻塞离线实现测试，但阻塞 v4 active 切换/验收结论。

## 八、R3 版本记录与交付检查（2026-12-22）

- **实现范围**：T0–T15 全部代码、迁移、测试与文档已落地；基线 commit `8998a43`，迁移 head `0023_r2_d_biography` → `0024_r3_ia_foundation`，无新依赖、无新外部服务、无业务功能超范围新增。
- **变更摘要**：
  - 新增：五板块路由/页面（`app/organize`、`app/display`、`app/biography/timeline.py`、`app/web/organize.py`、`display.py`、`manage.py`）、`memory_category`、knowledge 三类与固定标签表、人物档案六字段/手工新建、Prompt v4 + schema `knowledge-suggestion-v2`、导出 `memory-export-v2`（含人物资料）、隐私 reveal/unstrict、安全改密、删除 `section` 范围、QA 回归文件。
  - 优化：闲置锁默认 900→10800 秒（3 小时）；展示三页只读独立搜索；风格页按每日/回忆隔离；旧入口 303 兼容重定向；来源只保留书名/作者；标签支持预设与手工；人物传记年份时间线。
  - 修复：QA 发现的 10 项问题（知识整理页旧搜索/新建入口、非书籍来源拒绝与隐藏、展示状态标识、传记详情链接、隐私 unstrict 拒绝普通记录、敏感响应 `Cache-Control: no-store`、重分类保留候选事件状态、迁移活动知识任务门禁、记录校验 400/非法类型拒绝、分页参数 URL 编码）。
- **兼容性影响**：旧知识四类迁移为三类且低版本 downgrade 只能近似；旧 `source_record` MEMORY 回填 DAILY_NOTE；旧路由 GET 303 到新页、`/knowledge/backfill` 404；导出下载从 GET 改 POST+CSRF、旧 GET 405；导出 schema v2/ZIP 新增 `persons/`（含手机号，属敏感文件）；`/deletions` 强制 section；Prompt 原为 v4 active、v3 deprecated，R3.1 后为 v5 active、v4/v3 deprecated（见第九节）；旧扩展来源列保留但新界面不展示不接收。
- **QA 结果**：返修后全量 `pytest -q`（排除 2 条本地 `.env` 冲突 Feishu CLI 用例）**1007 passed、0 failed、1 skipped、3 deselected、109 warnings，581.69s**；`compileall`、43 模板编译、`uv lock --check`、临时库 `alembic upgrade head` + `alembic check` 通过。
- **AI Evals**：知识 v3/v4 冻结 8 例、同模型/参数、各 3 轮交错共 48 次真实调用全部成功；v4 结构/绑定 24/24、CRITICAL=0、来源规则 24/24（v3 19/24），但类型/origin 19/24（79.2%）低于 v3 21/24（87.5%），K04 外部经验 2/3 回退，K06 两版均未解决；延迟/成本基本持平，非人工盲评。详见 [09-evaluation-report.md](../09-evaluation-report.md) 第 15 节与 `backup/r3-eval/`。
- **交付结论**：**不可发布（NO-GO）**。硬性 AC-EVL-01 形式通过，但存在准确性回归；未关闭项：浏览器人工/移动端冒烟、IDE 诊断 0 错误、本地 `.env` 影响的两条 Feishu CLI 测试、本地旧数据库 0020 + `_alembic_tmp_person` 残留清理/迁移、性能规模基准、人工盲评、其他 AI 任务与外部通道真实 E2E。建议返回 **AI Prompt 评估/优化阶段（T6）** 修复 K04/K06 并复评，QA 门禁关闭后再决定是否发布；是否保留 v4 active 或回退 v3 由负责人决定。
- **发布/回滚**：按用户授权规则，本轮未执行 commit、push、tag 或部署；发布前须另行授权并固定源码工件。v4 回滚到 v3 需同时处理 registry、workflow/schema/旧枚举与数据库备份/降级，不能只改指针；数据库精确回滚依赖迁移前 `backup/` 快照，`downgrade 0023` 仅近似；详见 [deployment.md](../deployment.md) 第 11–12 节。

## 九、R3.1 增量：知识 Prompt v5 候选与边界回归集（2026-12-22）

- **需求编号**：KNW-PRM-V5（Prompt 修复）、KNW-EVL-BOUNDARY（边界回归集）、KNW-EVL-BUDGET（真实复评预算）；本增量不改变数据库、API 契约或业务功能，schema 仍为 `knowledge-suggestion-v2`。
- **已确认约束与最终决定**：评测阶段按负责人要求保留 v4 为 active；真实模型调用前另行获批预算。复评完成后负责人最终决定：**接受旧 K06 tags_any 词表差异；切换 v5 为 active；v4 转 deprecated 保留用于回滚（同为 schema v2，可仅改指针回退到 v4）；不继续优化 Prompt**。v3/v4/v5 文件只读、不改写；切换只修改 registry 状态指针与契约测试，不改数据库或业务代码。
- **v5 候选**：新增 `prompts/memory.knowledge.organize.v5.md`，sha256 `6eaa53ffaaf4b9e8cb1991f96e4b9816121ca94ded0a47bfc1b4d683f9abd33b`；registry 登记为 v5，非启用状态（registry 仅支持 active/deprecated，v5 以 deprecated 保存为未启用候选）。修复内容：明确 BOOK_EXCERPT / COPYWRITING / LIFE_INSIGHT 判定优先级；他人经验/转述即使像人生智慧也归 COPYWRITING；读书笔记/译本/摘抄即使含“我的笔记”也归 BOOK_EXCERPT；非书籍来源必须空、冲突或作者不详时 author 为 null；保留标签否定语义与注入防护；说明 current_type 只是参考线索。
- **边界回归集**：新增 `evaluation/datasets/knowledge_boundary_v1.json`（sha256 `273e5a28323af88d953b653ba82babddb884b34ce32d71f7b76f2a5cc802c1b8`），14 条独立合成边界例 B01–B14（BOOK_EXCERPT 6、LIFE_INSIGHT 4、COPYWRITING 4），覆盖外部经验/家人转述、读书笔记/译本、明确来源、仅有书名、未知作者、多作者冲突、书摘注入、否定语义标签。旧冻结集 `phase9_independent_v1.json` 未修改、SHA-256 保持不变。
- **离线测试**：新增 `tests/prompts/test_knowledge_v5_contract.py`、`tests/evaluation/test_knowledge_boundary_dataset.py`，更新 `tests/prompts/test_registry.py` 条目数与 v5 指纹断言；先验证新测试在实现前失败，再实现并通过；相关套件 `tests/prompts tests/evaluation tests/knowledge tests/workflows` 实测 **191 passed、1 skipped**（Windows 符号链接权限）。未运行全量 1007 项回归。
- **真实复评（已执行）**：负责人批准 132 次调用、上限 5 元后执行 v4/v5 配对，22 例（旧 8 + 新 14）× 2 臂 × 3 轮共 **132/132 次全部成功**；实际 input 152,832 / output 83,315 tokens，估算成本 **0.347216 元**（公开参考价，非账单）。结果：v4 类型/origin 55/66（83.3%）、单次全规则通过 55/66（83.3%）；v5 类型/origin 66/66（100%）、单次全规则通过 63/66（95.5%）、CRITICAL=0，新 14 例边界 42/42 全通过；v5 修复 K04 与 K06 类型，但 K06 tags_any 仍 0/3（输出“读书笔记/译本对比”未命中冻结集“翻译/阅读”子串），旧 8 例 tags_any 9/12 低于 v4 10/12。证据 `backup/r4-eval/`。
- **未关闭**：v5 已 active、v4 deprecated 保留回滚；旧 K06 tags_any 词表差异已记录并经负责人接受，不再继续优化；人工盲评、全量回归、其他 AI 任务、QA 门禁与发布门禁仍需处理；当前版本仍不可发布（NO-GO），不因切换 Prompt active 而改变。切换后相关测试 `tests/prompts tests/knowledge tests/workflows tests/jobs` 实测 224 passed、1 skipped。
