# T02：数据库、迁移、审计与幂等基础 SpecDD

- 任务编号：T02
- 版本：v1.0（按负责人批准的实施方案形成）
- 日期：2026-12-12
- 对应 PRD：CAP-001、CAP-007、ORG-003、OPS-003、NFR-001、NFR-002、NFR-005；支撑 SEC-005、DAT-002、OPS-001
- 对应计划：[07-development-plan.md](../07-development-plan.md) T02
- 批准方案：T02-database-foundation_plan.md（原本地路径 `../../.trae/documents/T02-database-foundation_plan.md` 未随公开发布副本提供）
- 状态：**实现与自测完成，待负责人验收；验证证据见第 7 节**

## 1. 范围

### 1.1 交付

1. SQLite + SQLAlchemy 2 + Alembic 工程基线；
2. `app_user`、`audit_log`、`idempotency_record` 三张基础表及初始迁移；
3. 工作区数据库路径配置、UTC 时间、随机 UUID、owner 外键和 SQLite PRAGMA；
4. 固定白名单、只允许一层标量的审计写入服务；
5. owner 范围内的幂等预留、完成、重放和键冲突处理；
6. 原子条件更新的通用乐观锁工具；
7. 迁移、约束、事务、审计、幂等、版本和小型并发测试。

### 1.2 不交付

- 原文、任务、授权、草稿、证据、档案、知识、删除清单、备份表；
- 登录、CSRF、会话、HTTP 权限和 owner 初始化流程；
- 任何业务 REST API、页面、Worker、模型或飞书调用；
- 完整响应正文缓存、幂等 TTL 清理、备份恢复、加密和 PostgreSQL；
- 完整 E02、Q11 性能达标、进程崩溃或租约恢复结论。

## 2. 输入与输出

### 2.1 配置

| 输入 | 规则 | 输出/行为 |
|---|---|---|
| `MEMORY_AGENT_DATABASE_PATH` | 可选文件系统路径；默认 `data/memory-agent.sqlite3` | `Settings.database_path`；不接受数据库 URL 或内嵌秘密 |
| Alembic `-x db_path=...` | 测试/命令显式传入工作区路径 | 只升级指定 SQLite 文件；未传时使用应用默认路径 |
| 测试数据库 | `data/test-dbs/` 下每次测试独立文件 | 不读取真实数据库，不使用 C 盘临时目录 |

`create_app()` 不连接数据库、不自动迁移；`/health/live` 响应不变。

### 2.2 审计输入与输出

输入：`owner_id?`、`actor_type`、`action`、`entity_type`、`entity_id?`、`request_id?`、`trace_id?`、白名单 `metadata`。`USER` 事件必须提供 owner；`SYSTEM/PLATFORM` 的身份建立前事件才可空 owner。

输出：持久化审计行及随机 `id`、`created_at`。不返回或保存正文、请求体、Token、密钥、旧正文或 diff。

### 2.3 幂等输入与输出

输入：`owner_id`、`idempotency_key`、`request_hash`（64 位 SHA-256 十六进制）、可选 `expires_at`。

输出：

- 预留成功：`IN_PROGRESS` 记录；
- 完成：`COMPLETED`，可带 `response_status` 与 `response_body_ref`；
- 同键同请求已完成：返回原状态和引用，不重复执行回调；
- 同键处理中：`IdempotencyInProgressError`；
- 同键不同请求：`IdempotencyKeyReusedError`；
- 跨 owner：不可读取、完成或复用对方记录。

### 2.4 乐观锁输入与输出

输入：ORM 模型、`owner_id`、`entity_id`、`expected_version`、允许更新的字段和值。

输出：版本恰好增加 1、`updated_at` 更新；条件不匹配时抛出 `VersionConflictError`，不覆盖当前行。

## 3. 业务、确定性与安全规则

1. 所有主键为随机 UUID 字符串；所有时间为 UTC 感知时间，数据库以统一格式保存；
2. `audit_log.owner_id` 可空，仅用于身份建立前的系统/安全事件；`idempotency_record.owner_id` 必须存在；
3. 外键为 `RESTRICT`，数据库强制 owner 归属和引用完整性；
4. 每个 SQLite 连接启用 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`；
5. 写操作使用明确事务；异常时回滚，不能把失败预留当成成功；
6. 幂等唯一约束为 `(owner_id, idempotency_key)`，查询和更新均带 owner；
7. 同一幂等键绑定请求哈希，不允许覆盖成另一请求；不同 owner 可使用相同键；
8. 幂等响应只保存状态码和资源/响应引用，不保存完整响应体、私密正文或带秘密的 URL；
9. 审计元数据使用固定键白名单，只允许一层 `str/int/float/bool` 或 `None`；拒绝未知键、嵌套 dict/list、过长字符串和疑似正文/秘密键；
10. 乐观锁的 `WHERE` 同时包含 `id`、`owner_id`、`version`，一条原子 UPDATE 完成版本递增；
11. 禁止更新 `id`、`owner_id`、`version`、`created_at`、`updated_at`；版本与更新时间只能由工具按契约推进；
12. 迁移只通过 Alembic 版本链执行，测试不得用 `create_all()` 代替迁移验收；
13. 不记录数据库 URL、文件内容、SQL 参数、异常堆栈或真实路径到审计元数据；
14. 所有测试使用合成 ID/文本和虚拟秘密，不访问外部服务。

## 4. 异常与边界

| 场景 | 预期行为 |
|---|---|
| 非法环境/端口等 T01 配置 | 维持原有拒绝行为，不回显秘密 |
| 数据库路径为 SQLite URL/含凭证 URL | 配置拒绝，不启动；错误不回显敏感字符串 |
| 非法 actor、状态、请求哈希、空白/超长幂等键 | 服务层拒绝；数据库 CHECK/唯一约束兜底 |
| 不存在的 owner 或跨 owner 引用 | 外键失败或找不到记录，不写入/更新成功 |
| 审计未知键、嵌套值、正文/秘密字段 | 抛出 `UnsafeAuditMetadataError`，该行不写入 |
| 同一幂等键不同请求体 | `IdempotencyKeyReusedError`，原记录不变 |
| 并发插入相同幂等键 | 只有一个预留成功；其他得到处理中/冲突，不重复执行业务 |
| 版本过期、ID 不存在、owner 不匹配 | `VersionConflictError`，受影响行数为 0，不覆盖 |
| 事务中异常 | 本次未提交写入回滚；已提交数据不受影响 |
| 空白迁移数据库 | 可升级到 head；重复 `upgrade head` 不重复建表 |
| 数据库锁等待 | 按初始 5000ms busy timeout 等待；超时如实记录，不无限重试 |
| 应用未执行迁移 | 不自动建表；不得宣称数据库可用 |

## 5. SpecDD 验收与 TDD 映射

| 编号 | Given-When-Then | 测试文件/证据 |
|---|---|---|
| T02-AC-01 | 空临时库执行 Alembic upgrade head，Then 三表、约束、索引、版本正确；重复升级无副作用 | `tests/db/test_migrations.py` |
| T02-AC-02 | 新连接的外键/WAL/busy timeout 生效；非法 owner 外键被拒绝 | `tests/db/test_sqlite_session.py` |
| T02-AC-03 | UTC 时间往返一致；事务异常回滚 | `tests/db/test_sqlite_session.py` |
| T02-AC-04 | 合法审计可追溯；未知/嵌套/正文/秘密元数据被拒绝且不落库 | `tests/db/test_audit.py` |
| T02-AC-05 | 同 owner、同键、同请求完成后重放，返回原引用且回调不重复执行 | `tests/db/test_idempotency.py` |
| T02-AC-06 | 同键不同哈希被拒绝，原请求与引用不变 | `tests/db/test_idempotency.py` |
| T02-AC-07 | 不同 owner 的相同键隔离；跨 owner 读取/完成/更新失败 | `tests/db/test_idempotency.py` |
| T02-AC-08 | 同版本两次条件更新恰一成功、一冲突，不静默覆盖 | `tests/db/test_versioning.py` |
| T02-AC-09 | 多线程竞争下无重复执行、无静默覆盖；记录成功/冲突/锁错误与耗时 | `tests/db/test_sqlite_concurrency.py` |
| T02-AC-10 | T01 与 T02 全量测试通过、无跳过；锁文件、隔离环境、诊断和真实迁移命令有证据 | 最终命令记录 |

补充：配置路径测试加入 `tests/test_config.py`；数据库文本扫描验证不保存虚拟正文/秘密；迁移命令只操作显式临时库。

## 6. 完成定义

- 实现前测试因缺少 T02 模块/迁移而失败的证据已记录；
- 所有 T02 测试和 T01 回归通过，无跳过；失败已分析而非删除/降低断言；
- 空白临时数据库真实执行 Alembic 升级和 current 核对；
- 小型并发探针结果如实记录，不冒充完整 E02 或性能达标；
- `uv.lock` 更新，隔离环境可重复运行；
- 未调用模型/飞书，无 API 费用，未访问真实数据；
- `progress.md`、开发计划状态、决策记录和本规格验证记录同步；
- 负责人验收后才进入 T03。

## 7. 实施与验证记录

记录日期：2026-12-12。以下为真实执行结果；“自测完成”不等于负责人已验收。

### 7.1 依赖与 TDD 红灯

1. `uv lock` 成功解析 **31 个包**，新增 SQLAlchemy 2.0.59、Alembic 1.20.1、greenlet 3.5.6、Mako 1.4.3、MarkupSafe 3.0.4。
2. 首次 `uv sync` 下载 SQLAlchemy 时超过 uv 默认 30 秒并出现网络超时，安装失败；随后以 `UV_HTTP_TIMEOUT=300`、单下载并发重试，5 个新增包安装成功。未更换选型或使用全局 pip。
3. 配置测试先运行：**5 failed、12 passed**。失败为 `Settings` 没有 `database_path`，以及空值/URL 未被拒绝。实现后同一文件 **17 passed**。
4. 数据库测试在实现前运行：pytest 退出码 4，`tests/db/conftest.py` 导入 `app.db.session` 时 `ModuleNotFoundError: No module named 'app.db'`，0 项执行，属于预期收集失败。

### 7.2 首轮故障与修正

首次实现后运行 `tests/db`：**2 failed、1 passed、37 errors**。共同关键异常为：

```text
UnicodeDecodeError: 'gbk' codec can't decode byte ...
```

定位为中文 Windows 上 Alembic 使用本地编码（GBK）读取含 UTF-8 中文注释的 `alembic.ini`。将该工具配置文件的注释改为 ASCII 英文后，迁移测试 **3 passed**，随后会话/审计 **16 passed**、幂等 **14 passed**、版本 **6 passed**。没有删除测试或绕过配置解析。

### 7.3 最终测试命令证据

| 命令/检查 | 真实结果 |
|---|---|
| `uv lock --check` | 通过；`Resolved 31 packages` |
| `uv sync --locked --group dev` | 通过；`Checked 30 packages`（项目本身不计入这 30 个安装包） |
| 最终 `python -m pytest -q` | **77 passed, 2 warnings in 9.39s**；0 failed、0 skipped |
| 最终 `uv run --isolated --locked --group dev python -m pytest -q` | 安装 30 个包后 **77 passed, 2 warnings in 10.63s** |
| `GetDiagnostics` | **0 files、0 diagnostics**；不等同于完整静态类型审计 |
| 空工作区临时库 `alembic upgrade head` + `alembic current` | 成功；输出 `0001_initial (head)`；未升级默认真实库 |
| `alembic check`（空临时库升级后） | `No new upgrade operations detected.`，迁移与 ORM 无检测到的漂移 |
| `alembic upgrade head --sql` | 成功生成三张表、索引、约束和版本插入 SQL；未连接真实数据 |

测试数量构成：T01 基线 25 项 + 配置新增 5 项 + `tests/db` 47 项 = 77 项。`tests/db` 的 47 项包括迁移 3、会话 5、审计 12、幂等 16、版本 7、并发 4；这里按 pytest 收集的测试用例计数。

两条警告仍是 T01 已登记的上游弃用项：`opentelemetry._logs` 和 Starlette TestClient/HTTPX 组合；本轮没有隐藏警告。

### 7.4 小型并发探针真实输出

强化后的测试先提交 `IN_PROGRESS`，再让 6 个线程竞争：

```text
SQLITE_IN_PROGRESS_PROBE workers=6 outcomes=[6 个均为 in_progress]
executions=1 lock_errors=0 elapsed_ms=69.4
```

首次同时插入场景：6 个线程中 **1 个 executed、5 个 in_progress**，最终仅 1 条幂等记录。

多线程审计：6 个线程各写 10 条，结果均为 `committed`，总计 **60 条**，无锁错误，输出耗时 **41.67ms**。

版本竞争：2 个线程以 `expected_version=1` 更新同一行，结果 **1 updated、1 version_conflict**，最终 `version=2`，输出耗时 **15.39ms**。

上述并发测试连续运行两次均通过，第二次 **4 passed in 0.68s**。耗时仅为当前 Windows 工作区、少量合成数据、特定实现下的测试输出，不是 Q11 性能指标，也不代表高负载或进程崩溃场景。

### 7.5 复核中补强的规则

- 幂等插入改为 SQLite `ON CONFLICT DO NOTHING`，避免“先查再插”的并发双执行；
- 并发测试区分“已完成重放”和“处理中竞争”，避免线程调度造成假覆盖；
- 审计未知键异常不回显键名；`USER` 审计强制 owner，系统事件才可空；
- 乐观锁保护 `updated_at`，并拒绝布尔值冒充版本号；
- 数据库唯一约束、状态 CHECK、owner 外键均有独立测试；
- 数据库正文扫描同时检查主库和 WAL，避免因 SQLite 写入位置造成假阴性；
- 数据库路径通过 SQLAlchemy `URL.create` 构造，拒绝 URL 形式；
- 移除未使用且事务边界不完整的 `session_scope` 死代码。

### 7.6 尚未验证/遗留

- 未进行完整 E02 的 1000/10000 条规模、长事务、多进程崩溃、Worker 租约、RPO/RTO 或延迟分布实验；
- 未建立任何记忆、任务、授权、档案、知识或删除业务表；
- 未实现认证、HTTP 权限、owner 初始化、幂等 HTTP 中间件或业务回调；
- 未实现幂等过期清理、崩溃后处理中记录恢复、响应正文缓存；
- 未执行备份恢复、静态加密、HTTPS、PostgreSQL 或另一台机器验证；
- `busy_timeout=5000` 是初始实验值，不是 Q11 已批准的性能保证；
- 测试会创建并清理 `data/test-dbs/` 下的合成 SQLite 文件及 WAL/SHM；未读取或导入真实记忆；
- 未调用模型或飞书，未产生 API 费用，未进行 Git 提交、推送或发布；当前工作区没有 `.git`，无法提供 `git diff/status` 证据，也未擅自初始化仓库。

