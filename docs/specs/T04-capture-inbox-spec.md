# T04 文字捕获、未分类收件箱与基础隐私/时间字段 SpecDD

- 任务：T04
- 日期：2026-12-13
- 状态：**实现、自动化验证与 Chromium 主流程验证完成，待负责人验收**
- 批准方案：`.trae/documents/T04-capture-inbox_plan.md`
- 需求：CAP-001、CAP-003（基础分类）、CAP-004、CAP-005、CAP-006、CAP-007、LIB-001、SEC-008
- 前置：T01/T02/T03 已验收

## 1. 范围

本轮由唯一 Web owner 创建和阅读原始文字，维护分类、隐私与事件时间；提供默认未分类收件箱和基础筛选。不做正文编辑、AI 整理、正式时间轴、飞书、删除、导出、搜索、模型调用和平台事件去重。

已确认：仅元数据编辑；事件精度为 `UNKNOWN/YEAR/MONTH/DATE/AGE_RANGE/FUZZY`；正文临时上限 20,000 Unicode 字符，待 Q07；默认收件箱只显示未分类但可按类型查看；列表显示最多 120 字摘要；今日页只提供正文和创建时 STRICT 选项；审计可记录 `previous_kind`、`previous_privacy` 两个枚举。

## 2. 数据契约

`source_record` 属于且仅属于一个 `app_user`。关键字段：

- `source_type=WEB`，`source_connection_id/platform_message_id/platform_event_id` 本轮为空；
- `record_kind=UNCLASSIFIED|MEMORY|KNOWLEDGE`，数据库与服务默认 UNCLASSIFIED；
- `privacy_level=NORMAL|STRICT`，默认 NORMAL；
- `current_text` 非空、逐字保存；`content_hash` 为正文 UTF-8 SHA-256，不用于语义去重；
- `content_version=1` 且不可由元数据接口修改；`version` 为元数据乐观锁，初始 1；
- `received_at` 由服务端时钟生成；`record_date` 为该时刻 UTC+8 的 `YYYY-MM-DD`，`record_timezone=Asia/Shanghai`；
- `event_time_status=NONE|USER_CONFIRMED`；UNKNOWN 为 NONE，其余有效输入为 USER_CONFIRMED；CANDIDATE/CONFLICT 留给后续；
- YEAR 值为 `YYYY`，MONTH 为 `YYYY-MM`，DATE 为 `YYYY-MM-DD`；AGE_RANGE/FUZZY 的 `event_time_value=NULL`，用户原文提示在 `event_time_text`，最多 200 字符；
- `deleted_at` 本轮恒空，查询仍默认排除已删除记录。

所有读取、列表、更新和候选查询必须带 `owner_id`。跨 owner 与不存在统一返回 404，不泄露资源是否存在。

## 3. 输入、输出与异常

### 创建

输入：已认证 owner、原文、初始 privacy、CSRF、一次性 `form_key`。不接受表单传入的 owner、received_at、record_date、content_version 或记录 ID。

- 成功：同一事务写入 source_record、审计和幂等完成记录，提交后 303 到 `/inbox?created=1`；
- 空/纯空白/超过配置上限：422，不截断、不建记录，HTML 保留本次输入；
- 相同 owner + form_key + 相同规范化请求哈希且已完成：返回同一记录，不新增；
- 相同 form_key 不同请求哈希：409，不覆盖；
- 幂等键仍在处理中或写入失败：不显示保存成功；异常回滚后由通用错误页/安全提示处理；
- 两条正文相同但 form_key 不同：创建两条，不按 content_hash 去重。

### 元数据更新

输入：记录 ID、expected `version`、kind、privacy、事件字段、CSRF。

- 只更新白名单元数据；实际无变化时不增加版本；
- 有变化时 `version + 1`，写对应审计，成功后 303 回详情；
- 版本冲突、记录不存在或 owner 不匹配：409/404，不后写覆盖；
- 非法枚举、日期、时间组合或超长提示：422，保留表单输入，不修改原文和版本；
- `current_text/content_hash/content_version/received_at/record_date/owner_id` 受保护。

### 收件箱

- 默认 `kind=UNCLASSIFIED`、`privacy=ALL`、`page=1`，每页最多 50，可配置但不超过 100；
- `kind=ALL|UNCLASSIFIED|MEMORY|KNOWLEDGE`，`privacy=ALL|EXCLUDE_STRICT|ONLY_STRICT`，可选 `date=YYYY-MM-DD`；
- 按 `received_at DESC, id DESC` 稳定排序；只显示 120 字摘要，不显示完整正文；
- 无记录与筛选无结果使用不同空状态；非法筛选返回安全 422；
- 模型候选策略查询只返回 `record_kind in MEMORY/KNOWLEDGE` 且 `privacy=NORMAL` 的未删除记录；UNCLASSIFIED 与 STRICT 均排除。该函数只是未来打包策略，不代表已有模型调用或外发授权。

## 4. 安全与隐私边界

1. 所有记录 POST 必须通过会话、CSRF Cookie 与表单令牌校验；GET 列表/详情也必须认证。
2. 审计只允许动作、实体 ID、版本、状态、分类和隐私枚举等固定白名单；禁止正文、事件时间文字、form_key、CSRF、Cookie、密码、next query。
3. 普通访问日志沿用 T01，不记录 query、请求体或正文；异常响应不回显 SQL、路径和内部异常。
4. STRICT 在详情和列表持续显示“严格私密 · 不交给外部模型”；它不等于本地加密、应用锁、飞书侧不可见或禁止本人查看。
5. 不实现额外隐藏入口；本人收件箱默认仍可管理 STRICT。默认摘要只是共享屏幕风险缓解，不是应用锁。
6. 用户正文视为数据，不执行其中的指令；本轮没有工具或模型执行路径。

## 5. 验收映射与测试设计

| 编号 | Given/When/Then 摘要 | 测试层 |
|---|---|---|
| T04-01 | 合成文字创建后逐字读回，来源/接收时间/记录日完整 | service + Web |
| T04-02 | 空、纯空白、20,001 字符拒绝；20,000 字符可保存；原文前后空格/换行不被裁剪 | service/Web |
| T04-03 | UTC 15:59 与 16:00 的 record_date 按 UTC+8 正确分界 | time/service |
| T04-04 | UNKNOWN 不产生事件日期；YEAR/MONTH/DATE 规范校验；AGE_RANGE/FUZZY 保存提示 | time/service/Web |
| T04-05 | 默认 UNCLASSIFIED；可改 MEMORY/KNOWLEDGE；版本递增、审计含旧/新枚举 | service/Web |
| T04-06 | 过期 version 更新冲突，原文和版本不变；受保护字段不能更新 | service/Web |
| T04-07 | STRICT 落库并持续展示；候选查询排除 STRICT；本人收件箱仍可见 | query/Web |
| T04-08 | UNCLASSIFIED 不进入模型候选；kind/date/privacy 筛选正确且稳定 | query/Web |
| T04-09 | 同文不同 form_key 保留两条；同键同内容重放只一条；同键不同内容 409 | service/Web |
| T04-10 | 写入异常回滚且不谎报成功；CSRF 缺失/错误拒绝；跨 owner 读改 404 | Web/service |
| T04-11 | 日志、审计不包含正文、事件提示、form_key 或令牌 | service/Web |
| T04-12 | 空状态、筛选无结果、失败保留输入、移动导航、无 CDN | Web/必要时浏览器 |
| T04-13 | 0002→0003、重复 upgrade、downgrade base、模型迁移无漂移 | migration |
| T04-14 | T01—T03 全量回归与隔离环境通过 | regression |

## 6. 交付文件

预计新增/修改：`app/capture/`、`app/inbox/`、`app/web/records.py`、`templates/today.html`、`inbox.html`、`records/detail.html`、`app/static/app.css`、`app/config.py`、`app/audit/service.py`、`app/main.py`、`migrations/env.py`、`migrations/versions/0003_capture_records.py`、`tests/capture/`、`tests/web/`、迁移测试和配置测试。

## 7. 实施记录

### 7.1 TDD 红灯与过程偏差

- 首批 `tests/capture`：27 项因 `ModuleNotFoundError: app.capture` 失败，符合业务实现前的预期红灯；实现后该批服务/时间测试通过。
- 首批 Web：11 个 setup error，原因是 `tests/web` 未引入身份测试夹具；新增 `tests/web/conftest.py` 后解决，不是业务安全断言被绕过。
- 表单键先后出现“签名被当作完整令牌”“Cookie 中写入裸签名”“成功响应删除 Cookie 后无法原样重放”等测试失败。最终按负责人批准的默认防重复提交决策，改为隐藏字段携带 `issued.key.signature` 自包含 HMAC 令牌，30 分钟有效；创建成功不删除令牌，数据库幂等记录负责重放，CSRF 仍独立校验。
- 版本冲突测试曾得到 200 而非 303，原因是 TestClient 默认跟随重定向；测试改为 `follow_redirects=False`，未修改版本策略。
- 全量回归首轮 170 passed、1 failed：T03 旧测试要求所有页面含“尚未接入/未提供”。首页和收件箱已成为真实功能页，因此将断言按演进后的能力更新为真实功能文案；日历、知识库和设置的诚实占位断言保留。
- 新增异常 Web 测试首次漏登录，在获取表单时被重定向到登录页；补登录后验证 500 不回显内部异常。
- 复核发现并修复：过期表单重绘未下发新键、错误页未使用配置字数上限；`page` 改为显式十进制解析，非正数/非数字返回安全 422，超大页码在 offset 超过总数时直接返回空页；哈希 CHECK 改为完整 64 位小写十六进制；创建请求哈希纳入 `source_type` 和 `record_kind`。
- 上述修复中的一次 `NameError` 来自新分支尚未定义 `settings`，已通过显式读取配置修复；页码空结果测试最初错误地假设空页也显示分页计数，随后让空筛选结果显示真实总数/页码。表单键单元测试补齐统一时钟后通过。没有删除、跳过或放宽 CSRF、owner、版本、审计和隐私断言。

### 7.2 最终真实结果（2026-12-13）

| 检查 | 结果 |
|---|---|
| 普通环境 `pytest -q` | **190 passed，0 failed，0 skipped；2 warnings in 28.85s** |
| `uv lock --check` | 通过，37 个解析包 |
| `uv run --isolated --locked --group dev python -m pytest -q` | **190 passed，0 failed，0 skipped；2 warnings in 32.93s** |
| Alembic `upgrade head` / `current` | `0003_capture (head)` |
| `alembic check` | `No new upgrade operations detected.` |
| `GetDiagnostics` | 0 files、0 diagnostics |
| Chromium 本机合成数据 | 创建、详情、知识分类、STRICT、模糊时间、知识筛选、578px 移动表单均通过；控制台无错误 |

两个 warning 均来自 FastAPI/Starlette 对现有 OpenTelemetry 与 TestClient/httpx 依赖的弃用提示，不是 T04 功能失败；未在本轮升级无关依赖。

### 7.3 文件与运行

新增 `app/capture/{models,time,service}.py`、`app/inbox/query.py`、`app/web/records.py`、`migrations/versions/0003_capture_records.py`、`templates/today.html`、`templates/inbox.html`、`templates/records/detail.html` 和 `tests/capture/`、`tests/web/`。修改 `app/config.py`、`app/audit/service.py`、`app/main.py`、`migrations/env.py`、`app/static/app.css`、T03 页面契约测试、迁移测试和配置测试。

默认配置：`MEMORY_AGENT_RECORD_MAX_CHARS=20000`（1—100000），`MEMORY_AGENT_INBOX_PAGE_SIZE=50`（1—100）。20,000 字只是本轮临时技术上限，最终产品限制仍待 Q07。

本地现有数据库需先执行 `uv run alembic upgrade head`，再启动并使用已有 owner 登录。不要对未备份的真实数据库直接做实验性 downgrade。

### 7.4 未覆盖与边界

- 未做正文编辑、正式时间轴、搜索、删除、导出、飞书入口、AI/模型调用和平台事件去重；
- 未验证 Safari、Firefox、真机、完整读屏、极高数据量性能、多进程并发和崩溃恢复；
- Chromium 只验证一条合成记录的主流程，未覆盖所有浏览器/所有筛选组合；
- STRICT 只排除未来模型候选并持续显示提示，不是本地加密、应用锁、飞书侧不可见或禁止本人查看；
- 分页 offset 方案适合当前小规模 MVP，深页性能和全文搜索留待 T06/E03；
- 本轮没有迁移或初始化默认真实数据库，没有读取真实记忆、调用模型/飞书或产生外部费用。
