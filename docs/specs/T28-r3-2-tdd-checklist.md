# T28 R3.2 测试设计与 TDD 执行清单

- 关联规格：[T28-r3-2-realpoint-interaction-overhaul-spec.md](./T28-r3-2-realpoint-interaction-overhaul-spec.md)
- 状态：**测试设计已编写；尚未进入红/绿测试执行**
- 创建日期：2026-12-29
- 适用基线：`ba39965`，Alembic head `0024`
- 执行原则：先写/改测试并看到预期失败，再写实现；不得删除安全断言、降低阈值或修改预期来让代码“假通过”。

---

## 0. 使用说明

1. 本文件是实施前的测试设计和执行清单，不代表测试已经运行。
2. 每个批次开始时，先把对应测试补到测试文件中，运行定向测试，记录“实现前结果”。
3. 实现完成后再次运行同一组测试，记录“实现后结果”。
4. 若测试失败，先分析是测试错误、规格遗漏还是实现缺陷，不得直接改预期追随实现。
5. PowerShell 5 不支持 `&&`；多条命令使用 `;` 或分开执行。
6. 测试数据库通常由现有 fixture 自动创建在 `data/test-dbs/`，不要依赖手工创建的临时数据库文件。
7. 创建多条记录、任务或审批时，`form_key` 必须唯一，建议使用 `"t28-" + uuid4().hex`，避免 `FormKeyReusedError`。

---

## 1. 测试环境与基础命令

### 1.1 推荐 Python 解释器

```powershell
.\.venv\Scripts\python.exe --version
```

### 1.2 常用定向测试命令模板

```powershell
.\.venv\Scripts\python.exe -m pytest tests\<目录或文件> -q
```

### 1.3 主回归命令

```powershell
.\.venv\Scripts\python.exe -m pytest tests --ignore=tests/integrations -q
```

### 1.4 集成测试注意事项

本机 `.env` 可能启用飞书相关配置，导致两个飞书 CLI 集成用例尝试真实连接并卡住。集成测试应单独运行：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integrations -q
```

若确认仅飞书 CLI 用例受本机 `.env` 影响，可先通过 `pytest tests/integrations --collect-only -q` 找到对应 node id，再使用 `--deselect <node_id>` 排除；必须在结果记录中说明排除原因，不能把未运行用例记为通过。

---

## 2. 阶段 0：实施前安全与基线检查

| 检查项 | 命令/动作 | 通过证据 | 状态 |
|---|---|---|---|
| Git 工作区状态 | `git --no-pager status --short` | 实施前仅存在用户已要求但未提交的 `docs/manual-full-function-test-checklist.md` 修改；若出现其他意外变更，先暂停确认 | [ ] |
| 当前提交 | `git --no-pager log -1 --oneline` | 基线为 `ba39965` 或用户明确指定的新基线 | [ ] |
| 迁移 head | 阅读 `migrations/versions/` 或运行现有迁移版本测试 | C 批次新增前 head 为 `0024`；C 完成后 head 为 `0025`，D/E 再新增 `0026` | [x] |
| 活动后台任务 | 查询 `analysis_job` 非终态任务或使用现有运维检查 | 删除知识相关表前无 `QUEUED/RUNNING/CANCEL_REQUESTED/FAILED_RETRYABLE` 知识任务；真实开发库检查结果为 0 | [x] |
| 数据库备份 | 复制 SQLite 数据库到 `backup/`，文件名含 `before-0025` 与时间戳 | 已生成 `memory-agent-before-0025-20261229-233852.sqlite3`，大小 688128 字节，`PRAGMA integrity_check=ok` | [x] |
| 备份恢复演练 | 在临时目录/测试库恢复备份并执行完整性检查 | pytest 备份恢复用例通过；真实旧库副本可打开、升级后完整性和外键检查通过 | [x] |

> 备份只能写入工作区 `backup/`，不得写入 C 盘备份目录，不得把 `.env`、数据库备份或 API Key 提交 Git。

---

## 3. 测试文件规划

### 3.1 建议新增测试文件

| 文件 | 覆盖内容 |
|---|---|
| `tests/web/test_t28_date_controls.py` | 年月日分段解析、旧参数兼容、非法日期、闰年、Web 筛选参数 |
| `tests/web/test_t28_realpoint_ui.py` | 分类按钮横排、AI 工具行、知识/展示布局类、动态标题、滚动容器 |
| `tests/web/test_t28_job_status.py` | 内联任务状态端点、owner 隔离、终态、Worker 状态展示 |
| `tests/knowledge/test_t28_tag_preset.py` | 手工标签自动沉淀、去重、owner 隔离、事务回滚 |
| `tests/knowledge/test_t28_knowledge_removal.py` | 事件关联/AI 建议路由 404、模板入口消失、Prompt 历史可读、手工知识主流程保留 |
| `tests/people/test_t28_people_ia.py` | 人物列表/新建/详情三页、旧路由跳转、筛选、候选确认、合并选择控件 |
| `tests/db/test_t28_migrations.py` | `0025` 删除废弃表、活动任务阻断、备份恢复、`0021` 残留临时表自愈；D/E 阶段再覆盖 `0026` 新增字段与关系回填 |
| `tests/web/test_t28_privacy_unlock.py` | 隐私一次解锁、错误密码、筛选、锁定、缓存头、严格私密隔离 |
| `tests/exports/test_t28_section_export.py` | 板块+日期范围+格式导出、500 条上限、CSV BOM、JSON/Markdown 内容 |

### 3.2 预计需要更新的既有测试

| 既有文件 | 更新原因 |
|---|---|
| `tests/web/test_r3_ux_clarifications.py` | 分类/AI 工具行/知识布局/展示标题等 UI 结构变化 |
| `tests/web/test_records.py` | 隐私页从逐条 reveal 改为一次解锁；若断言旧 reveal 路由需同步更新 |
| `tests/web/test_r3_web.py`、`tests/web/test_r3_qa_regressions.py` | 隐私、人物、日期筛选和知识入口变化 |
| `tests/people/test_people_web.py` | 人物三页路由、昵称/关系大类/生日分段参数、旧链接跳转 |
| `tests/people/test_people.py` | Person 服务新增字段、枚举校验、关系分类 |
| `tests/people/test_merge.py` | 合并入口从手输 UUID 改为选择控件，后端契约尽量保持 |
| `tests/knowledge/test_knowledge_web.py`（若存在） | 删除事件关联、AI 建议、相似内容路由和页面区块 |
| `tests/knowledge/` 下建议/相似性/关联专属测试 | 随功能彻底删除而删除；仅删除被废弃功能的专属用例 |
| `tests/exports/test_web_exports.py`、`tests/exports/test_export_service.py` | 新增 `SECTION_RANGE` 与格式；旧 `DAY/RECORDS` 用例保留 |
| `tests/identity/test_auth_privacy.py`、`tests/web/test_failure_message_privacy.py` | `auth_session.privacy_unlocked_at` 与隐私解锁流程 |
| `tests/db/test_migrations.py`、`tests/db/test_r3_migration.py` | 新 head、迁移链和硬编码版本号 |
| `tests/grants/test_web_grants.py` | 若知识 AI 整理入口删除影响旧 grant 页面断言，仅调整知识入口相关断言，保留外发授权安全测试 |

> 删除测试必须满足两个条件：（1）被测功能在 T28 规格中明确删除；（2）在测试记录中写明删除的文件/用例和对应 Spec 编号。安全、owner 隔离、CSRF、审计、手工标签和通用任务测试不得一并删除。

---

## 4. 详细测试用例

---

## 4.1 T28-DATE：统一日期控件

### DATE-UNIT-01：旧 ISO 参数仍可解析

- 文件：`tests/web/test_t28_date_controls.py`
- 准备：调用统一日期解析函数。
- 输入：`date_from="2026-12-01"`、`date_to="2026-12-29"`。
- 断言：返回 `date(2026,12,1)`、`date(2026,12,29)`，不抛异常。

### DATE-UNIT-02：分段参数可解析

- 输入：`date_from_year="2026"`、`date_from_month="12"`、`date_from_day="29"`。
- 断言：结果为 `2026-12-29`。

### DATE-UNIT-03：三段全空等于未筛选

- 输入：年月日均为 `""` 或 `None`。
- 断言：返回 `None`，不返回 `date.min` 或当前日期。

### DATE-UNIT-04：部分日期不完整返回 422

- 输入组合：
  - 只有年；
  - 有年、月，缺日；
  - 有月、日，缺年且该字段不允许年份未知。
- 断言：抛出统一日期校验错误，Web 层响应 422，错误信息包含字段中文名。

### DATE-UNIT-05：非法日期

- 输入：`2026-02-30`、`2026-13-01`、`2023-02-29`。
- 断言：拒绝并返回明确错误。

### DATE-UNIT-06：闰年合法日期

- 输入：`2024-02-29`。
- 断言：解析成功；`2026-02-29` 被拒绝。

### DATE-UNIT-07：开始日期晚于结束日期

- 输入：`date_from=2026-12-29`、`date_to=2026-12-01`。
- 断言：Web 层返回 422，页面保留用户输入。

### DATE-UNIT-08：新旧参数冲突

- 输入：同时提供 `date_from=2026-12-01` 与 `date_from_year=2026&date_from_month=11&date_from_day=30`。
- 断言：返回 422，不静默选择其中一个。

### DATE-WEB-01：展示与整理路由使用统一解析

- 覆盖路由：
  - `/display/daily`
  - `/display/recall`
  - `/display/knowledge`（如存在日期参数）
  - `/organize/daily`
  - `/organize/recall`
  - `/biography`
  - `/exports` 预览/新建表单
- 断言：合法分段参数返回 200；非法参数返回 422；响应 HTML 中年月日控件正确回显。

### DATE-WEB-02：分页链接保留筛选

- 动作：带关键词、类型、标签、日期范围访问列表并翻页。
- 断言：分页 `href` 保留所有有效筛选参数，URL 编码正确。

### DATE-BIRTH-01：生日完整日期与年份未知

- 输入：`1990-05-01` 与 `05-01`。
- 断言：服务层均接受；数据库分别按现有字符串/日期字段规则保存；详情页正确回显。

### DATE-ZODIAC-01：星座边界

- 参数化测试每个星座至少覆盖起始日、结束日和一个普通日。
- 重点边界：`03-21`、`04-19/20`、`05-20/21`、`06-21/22`、`07-22/23`、`08-22/23`、`09-22/23`、`10-23/24`、`11-22/23`、`12-21/22`、`01-19/20`、`02-18/19`。
- 断言：服务端计算结果与规格表格一致；用户手工传入合法星座时可覆盖自动值。

---

## 4.2 T28-UI：布局、滚动与动态标题

### UI-CLASSIFY-01：分类按钮横向工具条

- 文件：`tests/web/test_t28_realpoint_ui.py`
- 准备：创建一条 `UNCLASSIFIED` 普通隐私记录并登录。
- 动作：GET `/organize/classify`。
- 断言：
  - 三个分类表单均存在；
  - 工具条使用约定 class（如 `.classify-target-bar`）；
  - 每个按钮的 `formaction`/提交路径、CSRF、`expected_version` 不丢失；
  - HTML 中不存在导致竖排的旧内联块结构依赖。

### UI-CLASSIFY-02：分类 POST 不回归

- 分别 POST 每日、回忆、知识分类。
- 断言：重定向、记录 `record_kind/memory_category` 或知识类型符合现有服务契约；非法 CSRF 被拒绝。

### UI-INLINE-01：AI 操作同一工具行

- GET `/organize/daily` 与 `/organize/recall`。
- 断言：卡片内存在统一 AI 工具行 class；提取按钮、风格 `<select name="style">`、生成按钮均在同一容器；风格 8 个枚举值完整。

### UI-INLINE-02：确认面板折叠技术细节

- 触发或渲染 `inline_preview`。
- 断言：主操作文案可见；审批 ID、指纹、模型审计等位于 `<details>` 或等效折叠容器；CSRF、`form_key`、授权摘要仍存在。

### UI-KNOW-FORM-01：双列表单结构

- GET `/organize/knowledge` 或当前知识整理页。
- 断言：知识类型与标签位于同一行网格容器；作者与来源名位于同一行网格容器；选填标签含 `.optional-label`；模板不依赖 inline style 实现主布局。

### UI-SCROLL-01：固定高度列表

- 覆盖：
  - `/organize/knowledge`
  - `/display/daily`
  - `/display/recall`
  - `/display/knowledge`
  - `/manage/privacy`
  - `/life/people`
- 断言：列表主体使用 `.record-scroll` 或规格约定的滚动容器；筛选区、标题和分页位于滚动容器外。

### UI-DISPLAY-TITLE-01：全部内容

- 无参数访问三个展示页。
- 断言：标题文本为“全部内容”，数量正确。

### UI-DISPLAY-TITLE-02：筛选内容

- 分别仅提供 `q`、单个日期、单个类型或标签。
- 断言：标题为“筛选内容”；清空参数后恢复“全部内容”。

### UI-BIO-COPY-01：传记素材数量文案

- GET `/biography/new`。
- 断言：页面可见“2～50 条”或等价明确文案；不存在与后端冲突的“至少一条即可”表述。

---

## 4.3 T28-JOB：排队状态与自动刷新

### JOB-STATUS-01：owner 可查询自己的任务

- 创建 `AnalysisJob` 和 `AnalysisItem`，GET `/organize/jobs/{job_id}/status`。
- 断言：200，JSON 包含 `status`、中文 `status_label`、终态标识或结果入口；不包含 API Key、完整 Prompt。

### JOB-STATUS-02：跨 owner 与不存在任务

- 使用第二个 owner 或随机 UUID 请求。
- 断言：404，不泄露任务是否存在。

### JOB-STATUS-03：终态停止轮询契约

- 分别构造 `SUCCEEDED`、`PARTIAL_SUCCESS`、`FAILED_FINAL`、`BUDGET_BLOCKED`、`SECURITY_BLOCKED`。
- 断言：JSON 中 `terminal=true`，前端 JS 据此停止轮询。

### JOB-WORKER-01：页面展示 Worker 配置

- 在 `worker_autostart=true/false` 两种设置下渲染页面。
- 断言：状态区正确显示模式、Worker 开关和轮询间隔；关闭且存在 `QUEUED` 任务时显示启动命令提示。

### JOB-JS-01：外部脚本符合 CSP

- 断言：轮询 JS 位于 `app/static/`；模板使用 `<script src=...>`；不存在新增内联 `<script>` 业务代码。

### JOB-FAKE-E2E-01：fake 模式真实测试客户端链路

- 使用 fake provider、Web 内 Worker 或测试 Worker 执行一次 `FACT_EXTRACT`/`STYLE_REWRITE`。
- 断言：任务从 `QUEUED` 到终态，候选/结果可在卡片或详情中查看；该用例不得调用真实外部模型。

---

## 4.4 T28-TAG：标签沉淀

### TAG-PRESET-01：新标签自动写入预设

- 文件：`tests/knowledge/test_t28_tag_preset.py`
- 动作：创建知识条目，标签为 `"读书, 成长"`。
- 断言：
  - `knowledge_tag` 中存在两个标签并关联条目；
  - 当前 owner 的 `knowledge_tag_preset` 中存在“读书”“成长”；
  - 其他 owner 查询不到该预设。

### TAG-PRESET-02：重复标签幂等

- 同一 owner 再次保存 `"读书，成长,读书"`。
- 断言：预设不重复；条目标签去重；不触发唯一约束异常。

### TAG-PRESET-03：历史标签回显与勾选

- 准备仅有 `knowledge_tag`、尚无 preset 的历史数据。
- GET 知识新增/编辑页。
- 断言：历史标签可选择或在编辑页回显，不要求用户手工重输。

### TAG-PRESET-04：同事务失败整体回滚

- 模拟知识、知识标签或常用标签预设写入过程中发生异常。
- 断言：知识条目、条目标签和预设处于同一个数据库事务中，任一失败则整个请求事务回滚，不留下无主条目、条目标签或半写入预设。

### TAG-PRESET-05：标签规范化与安全

- 覆盖超长标签、纯逗号、前后空格、HTML/脚本字符串。
- 断言：遵循现有长度和转义规则；页面渲染不执行脚本；错误输入返回明确 400。

---

## 4.5 T28-KNOW-REMOVAL：事件关联与 AI 建议删除

### KNOW-LINK-REMOVE-01：页面入口消失

- GET `/organize/knowledge`、知识编辑页和知识详情相关页面。
- 断言：HTML 不包含“关联的人生事件”“确认建立关联”“重新确认关联”等废弃 UI。

### KNOW-LINK-REMOVE-02：旧路由 404

- 对以下路径发送带合法 CSRF 的 POST（如路由仍需认证）：
  - `/knowledge/{item_id}/links`
  - `/knowledge/links/{link_id}/reconfirm`
  - `/knowledge/links/{link_id}/delete`
- 断言：路由不存在，返回 404；不得因为 CSRF 先返回 403 而掩盖路由已删除的事实（测试可先完成登录和 CSRF 获取）。

### KNOW-SUGGEST-REMOVE-01：AI 建议入口消失

- 断言：知识页不再渲染“待确认的 AI 建议”“候选标签”“相似内容提示”。

### KNOW-SUGGEST-REMOVE-02：旧操作路由 404

- POST `/knowledge/suggestions/{id}/decide`
- POST `/knowledge/similarities/{id}/ignore`
- 断言：404。

### KNOW-REMOVE-03：手工知识主流程保留

- 覆盖知识新增、编辑、删除、标签、类型筛选、来源字段校验、分页和导出。
- 断言：这些测试继续通过。

### KNOW-REMOVE-04：Prompt 历史保留

- 读取 `prompts/registry.yaml` 并校验 `memory.knowledge.organize` 历史版本文件和 SHA-256。
- 断言：v3/v4/v5 历史记录未被物理删除；若 active 指针调整，注册表测试和契约测试通过。

### DB-0025-01：迁移删除废弃表

- 文件：`tests/db/test_t28_migrations.py`
- 在测试数据库执行到 `0025`。
- 断言：
  - `knowledge_event_link` 不存在；
  - `knowledge_suggestion` 不存在；
  - `knowledge_similarity` 不存在；
  - `knowledge_item`、`knowledge_tag`、`knowledge_tag_preset` 仍存在。

### DB-0025-02：活动任务阻断与备份恢复优先于 downgrade

- 插入 `KNOWLEDGE_ORGANIZE + RUNNING` 活动任务后执行 `0025`，断言迁移失败、版本仍为 `0024`、废弃表仍存在。
- 测试环境中演练：升级 `0025` → 确认废弃表删除 → 从备份恢复到升级前副本。
- 断言：备份恢复后旧表和测试数据可查询；真实旧库副本升级后 `PRAGMA integrity_check=ok`、`PRAGMA foreign_key_check` 为 0 条违规。
- 注意：downgrade 即使可建回空表，也不能承诺恢复已删除数据。

### DB-0021-01：历史 batch 临时表自愈

- 从 `0020` 旧库创建 `_alembic_tmp_person` 残留表并写入一条正式 `person` 数据。
- 执行到 `0025`。
- 断言：迁移成功，临时表被清理，正式人物数据仍存在。

---

## 4.6 T28-PEOPLE：人物字段、三页结构与关系

### DB-0026-01：人物与会话新增字段

- 从 `0025` 升级到 `0026`。
- 断言：
  - `person.nickname` 可空且长度符合规格；
  - `person.relationship_category` 非空，默认/回填为 `UNKNOWN` 或合法枚举；
  - `auth_session.privacy_unlocked_at` 可空。

### DB-0026-02：旧关系文本回填

- 参数化准备旧 `relationship`：
  - `"妈妈"` → `FAMILY`
  - `"男朋友"` → `PARTNER`
  - `"大学同学"` → `CLASSMATE`
  - `"班主任"` → `TEACHER`
  - `"同事"` → `COLLEAGUE`
  - `"客户"` → `BUSINESS`
  - `"邻居"` → `NEIGHBOR`
  - `"神秘关系"` → `OTHER`
  - `""`/`NULL` → `UNKNOWN`
- 断言：原 `relationship` 文本仍保留，分类符合优先级。

### PEOPLE-LIST-01：列表页职责收敛

- GET `/life/people`。
- 断言：
  - 存在搜索、关系筛选、状态筛选和“新建人物”链接；
  - 列表项含姓名/昵称/关系标签/状态/详情入口；
  - 不存在完整新建表单、完整编辑表单、UUID 合并文本框、mention 偏移调试表。

### PEOPLE-LIST-02：筛选

- 分别按 `q`（姓名、昵称、电话）、`relationship_category`、`status` 筛选。
- 断言：只返回当前 owner 符合条件的人物；分页参数保留。

### PEOPLE-NEW-01：新建页可访问并提交

- GET `/life/people/new` 返回 200。
- POST `/life/people` 提交唯一 `form_key`、名字、昵称、关系大类、具体称谓、生日分段、星座、性别、电话、性格和 CSRF。
- 断言：创建 `CONFIRMED` 人物，重定向到 `/life/people/{id}?created=1`。

### PEOPLE-NEW-02：新建校验失败保留输入

- 提交空名字、超长昵称、非法关系枚举、非法生日。
- 断言：返回 400/表单错误页，HTML 保留已输入的合法字段，不创建人物。

### PEOPLE-DETAIL-01：详情页

- GET `/life/people/{id}`。
- 断言：资料卡、相关记录卡、高级维护折叠区、CSRF 表单和返回列表链接存在；完整 UUID 仅在高级区展示。

### PEOPLE-DETAIL-02：旧链接跳转

- GET `/life/people?person_id={id}`（不跟随重定向）。
- 断言：303，`Location` 为 `/life/people/{id}`。

### PEOPLE-DETAIL-03：跨 owner/不存在

- 断言：随机/他人人物详情返回 404，不泄露姓名、昵称或关系。

### PEOPLE-PROFILE-01：更新资料

- POST `/life/people/{id}/profile` 修改昵称、关系大类、具体称谓、生日、星座、性别、电话、性格。
- 断言：数据库更新、审计/更新时间符合现有机制，重定向详情页并显示保存成功。

### PEOPLE-CANDIDATE-01：AI 候选确认流程

- 准备 `CANDIDATE` 和 `LATER` 人物。
- 在详情页提交 `decide` 的 `confirm/later/ignore` 动作及补充资料。
- 断言：状态流转、资料更新、列表筛选结果和重定向正确；非法动作返回错误。

### PEOPLE-MERGE-01：下拉选择合并

- 准备两个同 owner 人物，GET 详情页。
- 断言：合并表单展示其他人物选项，不再要求手输目标 UUID。
- POST `source_ids={other_id}` 后，复用现有 `PersonMergeService` 完成合并、来源迁移和审计。

### PEOPLE-MERGE-02：非法合并

- 覆盖自己合并自己、空 `source_ids`、跨 owner、重复 ID、已删除人物。
- 断言：沿用现有错误码和事务回滚，不产生半成品合并。

### PEOPLE-NO-CODE-01：不新增短工号

- 断言：T28 迁移和 Person 模型不新增 `person_code`；主页面不出现 `P-0001/JR-0001/TX-0001` 等工号文案；内部 UUID 关联和详情页只读展示不受影响。

**D 批次执行记录（2026-12-30）**：已新增 `tests/people/test_t28_people_ia.py` 覆盖 `PEOPLE-LIST-01`、`PEOPLE-LIST-02`、`PEOPLE-NEW-01/02`、`PEOPLE-DETAIL-01/02/03`、`PEOPLE-PROFILE-01`、`PEOPLE-CANDIDATE-01`、`PEOPLE-MERGE-01/02`、`PEOPLE-NO-CODE-01`；`DB-0026-01/02` 由 `tests/db/test_t28_migrations.py` 覆盖。新增测试先按预期失败（缺失 `people/new.html`、`people/detail.html`、旧页仍是混合表单），实现后 `9 passed in 8.23s`；同步更新 `tests/people/test_people_web.py` 与 `tests/web/test_r3_web.py` 的人物页面契约，`tests/people` 为 `32 passed in 15.05s`。

---

## 4.7 T28-PRIVACY：一次解锁专区

### PRIVACY-LOCKED-01：未解锁不泄露列表

- 准备多条严格私密记录并登录。
- GET `/manage/privacy`。
- 断言：200，页面只有密码解锁卡；响应 HTML 不包含任何严格私密正文、记录日期摘要或知识正文。

### PRIVACY-UNLOCK-01：错误密码

- POST `/manage/privacy/unlock` 错误密码 + CSRF。
- 断言：不写入 `privacy_unlocked_at`；返回 401/400 和通用错误；不泄露记录数量或内容。

### PRIVACY-UNLOCK-02：正确密码一次解锁

- POST 正确密码。
- 断言：303 到 `/manage/privacy`；数据库 `auth_session.privacy_unlocked_at` 非空；随后 GET 可看到全部严格私密记录。

### PRIVACY-FILTER-01：分类筛选

- 准备 STRICT 的每日、回忆、知识记录。
- 分别 GET `?kind=all|daily|recall|knowledge`。
- 断言：分类计数和列表归属正确；非法 `kind` 返回 422。

### PRIVACY-LIST-01：固定高度与内容展示

- 断言：列表容器使用 `.record-scroll`；展示类型、日期、正文、版本和解除隐私表单；页面设置 `Cache-Control: no-store`、`Pragma: no-cache`。

### PRIVACY-LOCK-01：立即锁定

- POST `/manage/privacy/lock`。
- 断言：`privacy_unlocked_at=NULL`；重定向后 GET 重新只显示解锁卡。

### PRIVACY-SESSION-01：退出/会话过期失效

- 解锁后退出登录，再访问 `/manage/privacy`。
- 断言：需要重新登录/解锁；旧会话 cookie 不能继续访问。

### PRIVACY-UNSTRICT-01：解除严格私密

- 在解锁状态下提交解除表单，带 CSRF 和 `confirm_unstrict=on`。
- 断言：操作成功并写审计；缺少确认勾选时拒绝；操作后该记录按普通隐私规则进入对应板块。

### PRIVACY-EXCLUSION-01：其他板块继续排除

- 解锁隐私页不影响其他查询。
- 断言：`/organize/*`、`/display/*`、`/life/people`、`/biography`、普通导出均不包含 STRICT 正文。

### PRIVACY-OLD-ROUTE-01：旧逐条 reveal 流程清理

- 若旧 `/manage/privacy/reveal` 或等价路由被删除，带登录/CSRF 请求应返回 404；若保留兼容，必须在规格实施记录中说明且不得与一次解锁状态冲突。默认按“删除旧流程”设计。

**E 批次执行记录（2026-12-30）**：新增 `tests/web/test_t28_privacy_unlock.py`，覆盖 `PRIVACY-LOCKED-01`、`PRIVACY-UNLOCK-01/02`、`PRIVACY-FILTER-01`、`PRIVACY-LIST-01`、`PRIVACY-LOCK-01`、`PRIVACY-SESSION-01`、`PRIVACY-UNSTRICT-01`、`PRIVACY-EXCLUSION-01`、`PRIVACY-OLD-ROUTE-01`。实现过程中先复现模板仍继承 `base.html` 导致正文块为空（7 failed），修正为 `shell.html` 后又依次修复审计元数据白名单不接受 `scope/method`、审计值包含 `password` 子串、解除成功重定向最初保留 `?unstrict=1` 而规格要求回到干净的 `/manage/privacy`、闲置锁测试最初使用真实时间而夹具使用 `FakeClock`、闲置重定向实际带安全 `next` 参数等问题；分别通过修正实现、对齐测试时钟和断言安全回跳参数处理，未删除安全断言。最终新增文件 **9 passed in 8.27s**。旧 R3 隐私流程测试已迁移到 `/manage/privacy/unlock`、`/manage/privacy/lock`、`/manage/privacy/{id}/unstrict`，并保留错误密码、CSRF、版本冲突、owner 隔离、审计和 no-store/no-cache 断言；`tests/web/test_r3_web.py`、`tests/web/test_r3_qa_regressions.py`、`tests/web/test_r3_ux_clarifications.py`、`tests/web/test_records.py`、`tests/identity/test_auth_privacy.py` 与新文件组合 **49 passed in 42.31s**。`tests/web tests/identity tests/grants -q` 首次 **281 passed / 1 failed in 209.52s**，唯一失败是隐私页重写后遗漏旧外壳测试要求的“闲置应用锁/静态加密/通知隐藏”安全能力文案；已补回安全边界面板，复跑 `tests/identity/test_web_shell.py tests/web/test_t28_privacy_unlock.py` 为 **14 passed in 11.85s**。跨板块隔离由 `test_strict_records_remain_excluded_from_other_read_pages` 对 `/organize/classify`、`/organize/daily`、`/organize/recall`、`/organize/knowledge`、`/display/daily`、`/display/recall`、`/display/knowledge`、`/life/people`、`/life/biography` 验证；普通导出由 `test_strict_records_are_excluded_from_day_export_scope` 验证 `ExportService` 查询排除 STRICT。浏览器真实点击、移动端视觉和全量主套件仍留待 G 批次。

---

## 4.8 T28-EXPORT：板块、日期范围与格式

### EXPORT-SCOPE-01：板块校验

- POST 预览/创建，`scope_type=SECTION_RANGE`，`sections` 分别为空、`DAILY`、`RECALL`、`KNOWLEDGE`、多选、非法值。
- 断言：空选择和非法值返回 422；合法选择进入预览或创建流程。

### EXPORT-SCOPE-02：日期范围与边界

- 准备 `record_date=2026-12-01` 和 `2026-12-29` 的记录。
- 使用 `date_from=2026-12-01&date_to=2026-12-29`。
- 断言：两天均包含；范围外记录排除；空日期表示不限制。

### EXPORT-COUNT-01：分类计数

- 同一日期准备每日小记、回忆拾取、知识条目。
- 断言：预览分别返回 `daily_count`、`recall_count`、`knowledge_count`，总数等于去重后的来源记录数或规格定义的条目数，口径在 `manifest.json` 中说明。

### EXPORT-LIMIT-01：超过 500 条阻止

- 构造 501 条命中记录（可使用批量 fixture）。
- 断言：预览/创建返回 `EXPORT_RANGE_TOO_LARGE` 或等价错误；不生成截断 ZIP；错误提示要求缩小范围。

### EXPORT-MD-01：Markdown ZIP

- 选择 `MARKDOWN` 和三个板块。
- 断言：ZIP 包含 `manifest.json`、`index.csv`、`daily.md`、`recall.md`、`knowledge.md`；Markdown 含日期、正文、标签、来源；严格私密和已删除数据不存在。

### EXPORT-CSV-01：CSV ZIP 与 BOM

- 选择 `CSV`。
- 断言：ZIP 中 CSV 文件以 UTF-8 BOM 开头；使用 `utf-8-sig` 可解析；列包含日期、类型、正文、标签、来源等必要字段；中文不乱码。

### EXPORT-JSON-01：JSON ZIP

- 选择 `JSON`。
- 断言：`export.json` 可被 `json.loads` 解析，结构包含 manifest、records、knowledge；日期、标签、板块和数量与预览一致。

### EXPORT-SECURITY-01：owner/隐私/删除隔离

- 准备他人记录、STRICT 记录、已删除记录。
- 断言：三类数据均不出现在预览计数和 ZIP 中；跨 owner 直接传参不能导出。

### EXPORT-WEB-01：预览、CSRF 与 POST 下载

- 断言：预览页隐藏字段保留 `scope_type/sections/日期/format/idempotency_key`；创建和下载均要求 CSRF；GET 下载不执行下载状态变更；下载后临时文件按策略清理。

### EXPORT-REGRESSION-01：旧导出范围不回归

- 运行 `tests/exports/test_export_service.py` 与 `tests/exports/test_web_exports.py`。
- 断言：`DAY`、`RECORDS`、50 个显式 ID 上限、ZIP 结构、manifest、下载和清理旧行为保持通过；如旧测试因新增字段需要更新，只能追加断言或适配新参数，不得删除旧安全断言。

---

## 4.9 T28-BIO：传记回归

### BIO-FLOW-01：生成与审核主流程

- 运行现有传记相关测试。
- 断言：2～50 条校验、Prompt v2 指纹记录、安全阻断、预算阻断、草稿/确认/驳回、ZIP 导出均不回归。

---

## 5. 浏览器人工冒烟清单

自动化测试通过后，必须使用真实浏览器验证；建议使用 `scripts/start-local.ps1 -Port 8989` 启动最新代码，而不是连接旧进程。

### 5.1 启动前

- [ ] 停止占用 8989 的旧进程。
- [ ] 确认 `.env` 中 fake/real 模式符合本轮测试目的。
- [ ] 若执行真实调用，已完成单独预算确认。

### 5.2 页面检查

- [ ] `/organize/classify`：三个分类按钮横排，删除确认弹窗正常。
- [ ] `/organize/daily`、`/organize/recall`：AI 工具行整齐；风格下拉不占两行；任务状态自动更新。
- [ ] `/organize/knowledge`：类型/标签同行，作者/书名同行；标签可勾选和手工新增；列表固定高度滚动；无 AI 建议和事件关联区。
- [ ] `/life/people`：列表/筛选/滚动正常；新建页完整；详情页资料、相关记录、高级折叠正常。
- [ ] `/manage/privacy`：未解锁只见密码框；解锁后筛选、滚动、锁定正常。
- [ ] `/display/daily`、`/display/recall`、`/display/knowledge`：筛选同行、列表滚动、标题切换正确。
- [ ] `/exports/new`：板块、日期、格式选择和预览/下载流程正常。
- [ ] `/biography/new`：2～50 条提示正确。
- [ ] 375px 移动视口：所有页面无横向溢出，工具条和表单可换行。
- [ ] 浏览器硬刷新后加载最新 CSS/JS，不使用旧缓存静态资源。

### 5.3 控制台与网络

- [ ] 浏览器 Console 无新增 JavaScript 错误。
- [ ] Network 中静态 JS/CSS 返回 200。
- [ ] 任务轮询在终态和后台标签页时停止。
- [ ] 隐私页面响应包含 no-store/no-cache。

---

## 6. 真实模型最小验证门禁

用户已原则允许一次最小真实模型调用，但执行前仍必须重新报告并获得确认。

执行前报告必须包含：

- 供应方与模型名；
- 使用的 action（建议只选 `FACT_EXTRACT` 或 `STYLE_REWRITE` 中的一个）；
- 记录类型与虚构测试正文长度；
- 最大调用次数：1 次；
- 预估最大输出 token 与费用口径；
- 本地审批策略是否限制为 1 次调用/1 次尝试；
- 失败时如何查看 `analysis_job`、`analysis_item`、审批和 Worker 日志。

未获得最终“执行”确认前，不得发起外部请求。真实调用结果必须记录实际输入规模、输出 token、耗时、状态码/错误码和费用（若供应商返回），不得虚构。

### F 批次红绿执行记录（2026-12-30）

```text
批次：T28-EXPORT 板块、日期范围与 Markdown/CSV/JSON 格式导出
对应 Spec 编号：4.16 / EXPORT-SCOPE-01、EXPORT-SCOPE-02、EXPORT-COUNT-01、EXPORT-LIMIT-01、EXPORT-MD-01、EXPORT-CSV-01、EXPORT-JSON-01、EXPORT-WEB-01、EXPORT-WEB-02

实现前测试命令：
.\.venv\Scripts\python.exe -m pytest tests\exports\test_t28_section_export.py -q

实现前结果：
新增规格测试先红：ExportScope 不接受 sections/date_from/date_to/export_format，导出服务尚无 SECTION_RANGE 分支，符合 TDD 预期。

实现后测试命令与真实结果：
1) .\.venv\Scripts\python.exe -m pytest tests\exports\test_t28_section_export.py -q
   最终：14 passed in 10.15s。
2) .\.venv\Scripts\python.exe -m pytest tests\exports -q --tb=short
   最终：24 passed in 20.10s。
3) .\.venv\Scripts\python.exe -m pytest tests\exports tests\web\test_t28_date_controls.py -q --tb=short
   最终：48 passed in 28.01s。
4) GetDiagnostics：0 files, 0 diagnostics。
5) git --no-pager diff --check：退出码 0；仅有 LF will be replaced by CRLF 的 Windows 换行提醒。

覆盖结果：
- 空板块、非法板块、非法格式、日期倒置在服务层和 Web 层均有测试；Web 预览/创建的确定性表单错误返回 422。
- 日期边界 2026-12-01 与 2026-12-29 均包含；空日期范围表示不限。
- 预览计数覆盖 DAILY/RECALL/KNOWLEDGE 与 knowledge_item_count，且预览总数和 ZIP/JSON 记录数一致。
- 501 条命中时创建被 EXPORT_RANGE_TOO_LARGE 阻断，任务表为 0，导出目录无 ZIP。
- Markdown/CSV/JSON 均通过解压、UTF-8/BOM、CSV DictReader 或 JSON 结构解析。
- 三个板块可单独导出，未选板块不生成对应 Markdown 文件；多选只生成勾选板块文件。
- STRICT、软删除、跨 owner 数据在预览计数、记录解析和 ZIP 内容中断言排除。
- Web 流程覆盖登录、CSRF、预览 200、创建 303、详情页 POST 下载 200、ZIP 内容；未登录/缺 CSRF 的安全行为沿用旧导出测试。
- 旧 DAY/RECORDS、幂等、失败任务、下载后清理、GET 下载 405 等 tests/exports 全量通过。

失败、偏差与纠正措施：
1) 初版测试辅助函数在同一事务先 add AppUser 再 add SourceRecord，Windows/SQLite 下出现 FOREIGN KEY constraint failed。根因是测试造数事务刷写顺序不能保证父表先提交；改为先 commit AppUser，再开新会话插入业务记录。未关闭外键、未弱化约束。
2) 服务 create() 只 flush 不 commit；测试在新会话读取导出任务前补 session.commit()，并将 ZIP 辅助函数改为接收 export_id，避免依赖 detached object。
3) 超限测试的 ExportService 会话未关闭，Windows 锁住临时 SQLite 文件并导致 teardown PermissionError；改为 with session_factory() as service_session 管理生命周期。
4) Web 多值表单最初使用元组列表传给当前 TestClient/httpx 组合，服务端 request.form() 为空并触发 CSRF 403；改为 dict + sections: list[str] 的标准表单编码。
5) 测试曾要求预览页直接显示记录正文；回到 Spec 4.16.5 后确认预览页只要求范围、日期、格式和数量，正文在 ZIP 断言。测试改为校验计数、隐藏字段和日期回传。
6) Web 表单校验初版把板块/格式/日期错误统一映射为 400，且日期依赖在路由 try 外抛 DateControlError 导致 500；已改为依赖保存 date_error，路由内统一映射三类表单错误为 422，并保留创建失败后的临时目录清理。
7) 旧故障注入测试的 broken_documents 桩函数缺少新增 scope 参数，仅适配测试桩签名为 (job, records, scope=None)，未删除失败状态、错误码和无 ZIP 断言。

浏览器/迁移/真实模型证据：
- 本批次仅完成自动化测试；浏览器冒烟归入 G 批次。
- 本批次无新增迁移，复用 0026；旧库迁移演练归入 G 批次。
- 未调用真实模型。

是否达到该批次验收标准：是（自动化层面）；发布仍需等待 G 批次全量回归、浏览器/移动端冒烟、旧库迁移演练和性能基准。
```

---

## 7. 全量回归与发布门禁

| 门禁 | 命令/动作 | 通过标准 | 结果记录 |
|---|---|---|---|
| 定向测试 | 各批次新增/修改测试 | 实现后全部通过；删除功能的旧测试按规格清理 | A–F 已完成；G 发现隐私安全文案回归后修复模板，`tests/security/test_security_observability.py tests/web/test_t28_privacy_unlock.py tests/identity/test_web_shell.py` 复跑 **19 passed in 16.88s** |
| 主套件 | `.\.venv\Scripts\python.exe -m pytest tests --ignore=tests/integrations -q` | 无 `FAILED/ERROR`；已知 skip 需说明原因 | 首次 **1024 passed / 1 failed / 1 skipped in 590.52s**（日志（原本地路径 `../../backup/r3-2/pytest-g-main-20261230.txt` 未随公开发布副本提供））；修复隐私文案后复跑 **1025 passed / 1 skipped in 607.11s**，exit 0（日志（原本地路径 `../../backup/r3-2/pytest-g-main-rerun-20261230.txt` 未随公开发布副本提供））。唯一 skip 为 Windows 无创建符号链接权限的链接逃逸用例 |
| 集成测试 | `pytest tests/integrations -q`，必要时排除受本机 `.env` 影响的飞书 CLI 用例 | 可隔离用例通过；排除项有明确原因，不记为通过 | 可隔离集合 **42 passed / 3 deselected in 19.29s**（日志（原本地路径 `../../backup/r3-2/pytest-g-integrations-runnable-20261230.txt` 未随公开发布副本提供））；SDK 契约专项 **1 passed / 9 deselected in 39.60s**（日志（原本地路径 `../../backup/r3-2/pytest-g-integrations-sdk-20261230.txt` 未随公开发布副本提供））。2 条飞书 CLI 用例因本机 `.env` 污染存在真实连接/挂起风险，未获得通过证据，不得记为通过；另有 1 个 `sdk` 标记用例按 pytest 默认配置排除并已单独运行 |
| 迁移演练 | 备份副本上执行升级、完整性检查和备份恢复 | C 批次 `0025` 已在真实旧库副本成功；D/E/F 复用 `0026`，旧库 `0020 -> 0026` 演练待 G 执行 | 已在 backup/r3-2/migration-drill-20261230-015810（原本地路径 `../../backup/r3-2/migration-drill-20261230-015810/` 未随公开发布副本提供） 的 Online Backup 一致性副本完成 `0020_r2_a_new_styles -> 0026_r3_2_people_privacy_fields`；升级后 `integrity_check=ok`、`foreign_key_check=0`、`_alembic_tmp_person` 已清理、核心表行数差异均为 NONE；升级后恢复备份完整性 OK。证据：post-upgrade-check-executed.txt（原本地路径 `../../backup/r3-2/migration-drill-20261230-015810/post-upgrade-check-executed.txt` 未随公开发布副本提供）。原开发库未升级、原库未修改 |
| IDE 诊断 | 编辑完成后获取诊断 | 无新增错误；警告需说明 | G 收尾 `GetDiagnostics` 返回 **0 files / 0 diagnostics**；`git diff --check` exit 0，仅有 Windows LF/CRLF 换行警告 |
| 性能基准 | 合成 1000 条 NORMAL + 5 条 STRICT 记录，预热 1 次、每场景重复 7 次 | 规格未定义数值 SLA；本轮只记录真实本地基线，不自行宣称达标 | 已完成服务/Web TestClient 层基准；全量导出预览中位数 **131.391ms**，374 条日期切片预览 **49.279ms**、解析 **6.016ms**；关键页面中位耗时约 **6.163–40.436ms**。证据：performance-benchmark-20261230.txt（原本地路径 `../../backup/r3-2/performance-benchmark-20261230.txt` 未随公开发布副本提供）、benchmark-results.json（原本地路径 `../../backup/r3-2/performance-drill-20261230-020433/benchmark-results.json` 未随公开发布副本提供）。该结果不是浏览器端到端或真实数据基准 |
| 浏览器冒烟 | 第 5 节清单 | 全部关键路径通过 | **仍待执行**；本轮按负责人选择先完成自动门禁，未自动启动浏览器人工/移动端冒烟 |
| 真实模型 | 第 6 节门禁 | 仅在单独批准后执行并记录证据 | G 未调用真实模型，无 API 费用；真实模型评测仍按既有单独批准流程管理 |
| 文档同步 | 进度、测试计划、手册、决策日志 | 与真实实现和测试结果一致 | 已同步 T28 清单、`docs/manual-full-function-test-checklist.md` 第 21 章、`docs/progress.md`、`docs/decision-log.md` 与发布检查清单；未 commit/push |

### G 批次证据口径补充

1. 首次全量套件的唯一失败是隐私页安全边界文案契约回归：E 批次重写模板时漏掉“数据库/备份/ZIP 未静态加密、不提供隐藏入口/生物识别/独立私密空间”等防夸大说明。修复仅恢复安全文案，未删除或弱化测试断言；修复后先跑 19 项定向测试，再完成 1025 项全量复跑。
2. 集成测试整目录运行曾出现挂起并被手动停止；结合历史记录与用例代码，风险来自 2 条会读取本机飞书 `.env` 并可能尝试真实连接的 CLI 用例。G 只把可隔离集合与 SDK 契约专项作为通过证据，被排除 CLI 用例保持“环境受限、未验证”。
3. 迁移演练只操作工作区 `backup/` 中的一致性副本；Alembic 的 `-x db_path=...` 必须放在 `upgrade head` 子命令前。演练目录中的 `post-upgrade-check.txt` 是一次 PowerShell here-string 漏接 Python 解释器产生的脚本文本，不作为证据；有效证据文件为 `post-upgrade-check-executed.txt`。
4. 性能基准使用一次性合成 SQLite 库（1,601,536 字节，约 1.53 MiB），环境为 Windows 11、Python 3.12.10、SQLite 3.49.1、8 CPU 逻辑核；测量包含本地模板渲染和 TestClient 请求栈，不包含真实浏览器渲染、网络延迟、磁盘冷启动长期分布或真实用户数据分布。

---

## 8. 红绿记录模板

每个批次实施时复制下表并填写真实输出：

```text
批次：
对应 Spec 编号：
实现前测试命令：
实现前结果（失败/通过/错误，粘贴关键断言）：
修改文件：
实现后测试命令：
实现后结果（passed/failed/skipped 数量与耗时）：
失败、偏差与纠正措施：
浏览器/迁移/真实模型证据：
是否达到该批次验收标准：是/否
```

---

## 9. 完成定义

- [ ] T28 规格中的验收标准均有自动化测试、浏览器证据或明确的“不适用”说明。
- [ ] 本清单中的测试结果为真实执行结果。
- [ ] 未通过删除测试、降低阈值或篡改预期掩盖缺陷。
- [ ] 备份位于工作区 `backup/`，未写入 C 盘备份目录。
- [ ] 未提交密钥、`.env`、数据库备份或真实隐私数据。
- [ ] 未获用户明确指令前不 commit、不 push、不部署。
- [ ] 项目是否可发布仍以完整发布门禁为准；本规格完成不自动等同于发布。
