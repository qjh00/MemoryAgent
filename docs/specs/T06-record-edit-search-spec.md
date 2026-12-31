# T06 记录编辑、事件时间修正与基础搜索 SpecDD

- 任务：T06
- 日期：2026-12-13
- 状态：**已批准，实现与验证进行中**
- 批准方案：`.trae/documents/T06-record-edit-search_plan.md`
- 需求：CAP-003、CAP-005、CAP-008、LIB-001、LIB-002、LIB-004（本轮适用部分）、NFR-003；E03
- 前置：T02/T03/T04/T05 G-A 已验收
- 迁移基线：无旧项目代码；旧项目 KEEP/REFACTOR/REPLACE/REMOVE 均为 0。T02—T05 已验收能力按 REUSE/KEEP 复用。

## 1. 范围与依赖修正

本轮只处理已经存在的 `source_record` 原话：

1. 用户显式编辑正文，经过风险预览和确认；
2. 保留 T04 已实现的分类、隐私、事件时间修正；
3. 按当前正文、类型、隐私和 UTC+8 记录日范围做基础查找；
4. 执行 E03 合成中文搜索对照，不因此自动启用 FTS5。

当前不存在任务、草稿、证据、档案、人物和知识来源表。经负责人 2026-12-13 选择，本轮不提前建立这些空表。以下验收延期：

- AC-CAP-008-2 的“旧草稿不能直接确认、当前正式档案不变”端到端部分，待 T10/T11；
- 草稿/正式/失败任务状态筛选、人物筛选、知识来源/标签筛选，待对应模块；
- 删除 API、回收站、导出和正式时间轴不在本轮。

本轮为 T10/T11 提供正确的 `content_version/content_hash` 和原子版本保护，但不能据此声称旧草稿 STALE 阻断已经完成。

## 2. 数据契约

不新增生产表或列，不修改 `0004_feishu` 迁移。

- `current_text`：当前正文，保留前后空格和换行，非纯空白，长度不超过 `record_max_chars`；
- `content_hash`：当前正文 UTF-8 SHA-256，小写十六进制；不是语义去重或自动判重依据；
- `content_version`：正文版本，创建为 1；只有实际正文变化才递增；
- `version`：整行乐观锁版本；元数据或实际正文变化均递增；
- `received_at/record_date/record_timezone/source_type/source_connection_id/platform_message_id/platform_event_id/owner_id`：正文编辑不可修改；
- `deleted_at`：本轮仍不提供删除入口，但所有读取、更新和搜索继续排除非空值。

不建立正文历史表、旧正文 diff 表或旧正文 FTS 索引。应用层不保留旧正文完整版本，不等于 SQLite 空闲页、WAL、备份或文件级物理残留已经擦除。

## 3. 正文编辑输入输出

### 3.1 页面流程

1. `GET /records/{id}/edit`：读取当前记录和版本，显示正文编辑表单；
2. `POST /records/{id}/edit/preview`：校验 owner、CSRF、表单签名、正文和预期版本，显示风险确认页；此步不写数据库、不消耗幂等键；
3. `POST /records/{id}/edit/confirm`：再次校验并要求 `confirmed=1`，成功后提交并 303 到 `/records/{id}?text_saved=1`；
4. 取消返回详情，不修改；确认页必须说明旧正文不可回查、旧来源以后需重新核对、当前正式档案不会被自动改写。

### 3.2 服务输入

`owner_id`、`record_id`、`expected_version`、`expected_content_version`、`text`、`form_key`。不接受表单提供 owner、接收时间、记录日、新哈希或新版本号。

### 3.3 规则

- 先确认记录存在且属于 owner、未删除；不存在/跨 owner 统一 `RecordNotFoundError`，Web 返回 404；
- 正文校验复用 Capture 的同一规则；
- 同键同请求已完成时返回已保存记录，不再次更新；同键不同请求抛 `FormKeyReusedError`，Web 返回 409；
- 首次执行时，`expected_version` 必须等于当前 `version`，`expected_content_version` 必须等于当前 `content_version`；
- 实际变化：原子 UPDATE 同时匹配 id、owner、version、content_version、deleted_at IS NULL，写入新正文/哈希并将两个版本各 +1；
- 无实际正文变化：不增加版本、不写正文修改审计，但完成本次幂等响应；
- 变化成功后写一条 `RECORD_TEXT_CHANGED` 审计，仅含版本整数元数据；
- 任一版本条件不满足或原子影响行数不为 1：版本冲突，事务回滚，不覆盖；
- 失败时不显示保存成功；数据库异常回滚并由统一错误页处理。提交结果未知时不得谎称已保存，用户可用同一表单键核对/重试，不盲目创建第二条记录。

## 4. 搜索输入输出

`GET /search`：

- `q`：可选，去除首尾空白后按当前正文字面连续子串匹配；最长 200 字符的查询技术上限；
- `kind=ALL|UNCLASSIFIED|MEMORY|KNOWLEDGE`，默认 ALL；
- `privacy=ALL|EXCLUDE_STRICT|ONLY_STRICT`，默认 ALL；
- `date_from/date_to`：可选，UTC+8 记录日闭区间，真实日期且 from <= to；
- `page`：正整数，默认 1；`page_size` 复用 `inbox_page_size`，1—100；
- 结果固定为 `content_type=SOURCE`，页面显示“原话”和具体类型。

所有条件与 `owner_id == 当前 owner`、`deleted_at IS NULL` 同时成立。关键词中的 `%`、`_`、`\`、引号及 FTS 操作符只按普通字符处理。SQL 使用参数绑定和显式 LIKE ESCAPE，不拼接用户输入。

排序为 `received_at DESC, id DESC`；返回总数和分页信息。空关键词只显示搜索引导/首次无数据状态，不执行全量正文结果列表；有关键词或筛选时才返回结果。深页 offset 超过总数时直接返回空页。

非法枚举、日期、范围、关键词长度、页码返回安全 422。无结果不生成答案，也不表示记录已被删除。搜索词不进入审计、访问日志或异常；query string 不进入访问日志。

## 5. 安全边界

1. 所有搜索和编辑页面要求已认证会话；所有编辑 POST 校验 CSRF 和短期 HMAC 表单键；
2. 所有资源查询和原子更新带 owner，跨 owner 与不存在统一最小响应；
3. STRICT 不阻止本人搜索，但持续显示标识；不会因搜索发送到模型或外部服务；
4. Jinja 自动转义正文、搜索词和事件时间文本；不使用 `safe` 输出用户内容；
5. 审计仅允许固定白名单；本轮新增 `content_version/previous_content_version`，禁止正文、旧正文、diff、哈希、搜索词、form_key、CSRF 和 Cookie；
6. 不把用户正文当指令；本轮没有模型、工具或 SQL 执行入口；
7. 测试只使用合成数据和 `data/test-dbs/` 临时库，不读取真实 `.env` 或真实记忆，不连接飞书或模型；
8. Uvicorn 默认访问日志与应用 JSON 日志都必须去除 URL query。真实 Chromium 验证曾发现 Uvicorn 原生日志遗漏，已通过 `PathOnlyAccessFormatter` 修复并补回归测试。

## 6. 验收与测试矩阵

| 编号 | 场景 | 通过条件 |
|---|---|---|
| T06-E01 | 正文逐字更新 | 空白/换行保留，hash/content_version/version 正确，接收时间和记录日不变 |
| T06-E02 | 取消、空文本、纯空白、超长、缺确认 | 不修改；非法输入 422 并安全保留输入 |
| T06-E03 | 预览和确认提示 | 预览不写；三项风险完整；确认后才写审计 |
| T06-E04 | 元数据/无变化/正文版本 | 元数据不增加正文版本；无变化不递增；正文只 +1 |
| T06-E05 | 过期版本和并发 | 任一版本不符返回冲突；交错更新不覆盖 |
| T06-E06 | 幂等重放/同键异请求/失败回滚 | 成功重放不二次递增；异请求 409；失败无假完成 |
| T06-E07 | 认证、CSRF、owner | 未登录拒绝；CSRF 错误 403；跨 owner 读写 404 |
| T06-E08 | 隐私扫描 | 审计、日志、异常无旧/新正文、diff、搜索词或令牌；无旧正文表 |
| T06-E09 | 删除预留 | deleted_at 非空后详情/编辑/搜索不可见 |
| T06-S01 | 中文与短句 | 两字词、三字词、完整句和换行附近文本可查；编辑后旧词消失、新词命中 |
| T06-S02 | LIKE 特殊字符 | `%/_/\`、引号、FTS 符号按字面匹配，不扩大结果或报错 |
| T06-S03 | 组合筛选 | 类型、隐私、日期范围同时生效；非法日期/范围 422 |
| T06-S04 | 分页和日志 | 稳定排序、总数、深页和非法页码正确；query 不入日志 |
| T06-S05 | 空状态 | 空关键词、首次无数据、筛选无结果可区分 |
| T06-S06 | owner 隔离 | 不返回他人正文、数量、ID；STRICT 不跨 owner 泄露 |
| T06-S07 | 删除一致性 | 软删除后不可搜索；生产无 FTS 残留问题 |
| T06-S08 | XSS 与输入转义 | 正文/搜索词/事件提示中的 HTML 不执行、不原样注入 |
| T06-S09 | T01—T05 回归 | 创建、元数据、幂等、隐私候选、飞书去重和安全行为不退化 |
| T06-E03-EXP | E03 实验 | 固定合成查询集、预期 ID、真实耗时和增删改/重建一致性；不虚构准确率或性能达标 |
| T06-MIG | 迁移与 ORM | head 仍为 0004；upgrade/check/downgrade 回归通过，无新漂移 |

## 7. E03 实验设计

- 规模：1,000 条合成记录，其中少量人工边界记录，其余为避免目标关键词的中性背景记录；
- 查询：精确词、两字词、三字词、完整短句、错别字/近义观察、组合筛选、空结果和特殊字符；
- 对照：转义 LIKE、FTS5 trigram、FTS5 + 两字 LIKE 兜底；FTS 仅存在于临时实验表；
- 指标：Top-10 命中、误返回、p50/p95 查询耗时、样本数、SQLite/FTS 信息和可取得的索引空间；
- 一致性：插入、正文更新、硬删除、软删除查询过滤和全量重建；
- 没有经批准的 Q11 延迟目标，因此只报告测量值，不写“达标”；小样本人工查询集不能代表真实搜索质量；
- 实验不进入生产迁移，不改变默认 LIKE 搜索。未来若启用 FTS5，必须另审同步、删除、备份、恢复和迁移方案。

## 8. 交付与完成定义

实现完成后必须记录：真实测试命令与结果、TDD 红灯、失败根因和纠正、E03 数字及限制、修改文件、运行方式、浏览器是否实测、未覆盖项和遗留。只有满足上述适用验收并由负责人确认后，T06 才算通过；AC-CAP-008-2 和不存在内容的状态筛选不得提前标记完成。

## 9. 最终验证记录（2026-12-13）

| 检查 | 真实结果 |
|---|---|
| TDD 初始红灯 | 正文服务 11 项因 `app.records.update` 缺失失败、1 项无关前置通过；搜索因 `app.search.queries` 缺失在收集阶段报 ModuleNotFoundError。前置 owner/提交问题先修正后确认红灯来自功能缺失 |
| 最终相关服务/Web 测试 | `uv run python -m pytest tests/web/test_record_edit.py tests/web/test_search.py tests/records/test_text_edit.py -q` → **37 passed** |
| 默认全量 | `uv run python -m pytest -q` → **293 passed, 1 deselected, 0 failed**，2 warnings in 40.83s |
| 含 SDK 全量 | `uv run python -m pytest -q -m "sdk or not sdk"` → **294 passed, 0 failed, 0 skipped**，4 warnings in 70.51s（最终重放提示修正后重新运行） |
| E03/版本专项 | `tests/search/test_e03.py` + `tests/db/test_versioning.py` 早期运行 **9 passed**；新增版本用例后相关记录/版本文件 **27 passed**，最终由全量覆盖 |
| 迁移/ORM | 全新临时库 `upgrade head` → `0004_feishu (head)`；`alembic check` → `No new upgrade operations detected.`；无生产迁移 |
| 依赖/诊断 | `uv lock --check` 通过；GetDiagnostics 无诊断；未新增依赖 |
| 浏览器 | Chromium 实测登录、搜索“小学”、打开详情、取消后版本仍 1、风险确认后正文版本 2、新词命中/旧词无结果；390px 移动导航可见且无横向溢出 |
| 服务器日志运行时验证 | 独立临时服务请求 `/search?q=SENSITIVE_RUNTIME_QUERY_123` 后，Uvicorn 实际输出为 `GET /search HTTP/1.1`，应用 JSON 日志 path 也是 `/search`；两处均无 query 或该合成搜索词 |
| 未覆盖浏览器 | Firefox/WebKit、读屏、完整键盘流程、真实多标签并发、大数据量页面性能 |
| E03 | 见第 7 节设计、`T06-e03-results.json` 和 `docs/06-tech-selection.md` 的实测记录；未取得 dbstat 索引体积，未声称 Q11 或端到端性能达标 |

中间失败及纠正已同步到 `docs/progress.md` 第 2.3 节，包括测试夹具、漏传 `request` 参数和 Uvicorn query 日志问题；没有通过删除安全断言或修改预期掩盖缺陷。

**当前状态：负责人已于 2026-12-13 明确回复“T06 验收通过”。本任务关闭；T07 按负责人已批准的实施方案启动。**
