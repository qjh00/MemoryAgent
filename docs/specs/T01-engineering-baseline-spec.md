# T01：工程骨架、配置与安全启动基线 SpecDD

- 任务编号：T01
- 版本：v1.0（实施方案批准后形成）
- 日期：2026-12-12
- 对应 PRD：ACC-003、SEC-005、NFR-005；AC-ACC-003-1、AC-SEC-005-1、AC-NFR-005-1（工程结构部分）
- 对应计划：[07-development-plan.md](../07-development-plan.md) T01
- 状态：实现与自测完成，待负责人验收；自测证据见第 7 节

## 1. 范围

### 1.1 本任务交付

1. Python 3.12 项目、依赖声明和锁文件；
2. `dev/test/staging/prod` 环境配置；
3. D23 模型环境映射和默认关闭的模型调用开关；
4. FastAPI 应用工厂、`/health/live`、统一错误响应；
5. request_id、结构化 JSON 访问日志和敏感字段最小化；
6. `.gitignore`、无秘密 `.env.example` 和最小 README；
7. 配置、健康、错误、日志和仓库卫生测试。

### 1.2 明确不做

- 登录、会话认证、CSRF、允许列表（T03）；
- 数据库、迁移、审计和幂等业务表（T02）；
- 飞书、模型 SDK、PromptRegistry、实际 AI 调用；
- 日记页面、知识库、前端框架和静态资源；
- 数据备份、导出和删除业务；
- HTTPS、反向代理、云部署和公网发布。

## 2. 输入与输出

### 2.1 配置输入

| 变量 | 必需性 | 规则 |
|---|---|---|
| `APP_ENV` | 否 | `dev` 默认；仅允许 `dev/test/staging/prod` |
| `MEMORY_AGENT_HOST` | 否 | 默认 `127.0.0.1` |
| `MEMORY_AGENT_PORT` | 否 | 默认 8000，范围 1—65535 |
| `MEMORY_AGENT_LOG_LEVEL` | 否 | 默认 INFO；允许 DEBUG/INFO/WARNING/ERROR/CRITICAL |
| `MODEL_CALLS_ENABLED` | 否 | 默认 false；只是配置契约，T01 不实现调用 |
| `MEMORY_AGENT_SESSION_SECRET` | staging/prod 必需 | 至少 32 字符；dev/test 可使用测试值或为空 |

模型名不允许通过普通环境变量临时改写，固定映射：

- `dev` → `qwen3.8-flash`；
- `staging/prod` → `qwen3.7-plus`；
- `test` → `fake-model`（测试不访问网络）。

### 2.2 HTTP 输出

- `GET /health/live`：200，响应体严格为 `{"status":"ok"}`；
- 所有响应包含 `X-Request-ID`；
- 404、422、500 等错误使用统一 `error` 结构；
- 生产类环境（staging/prod）关闭文档和 OpenAPI 端点；
- 错误响应不包含堆栈、SQL、内部路径、请求正文、Header 或密钥。

## 3. 业务与安全规则

1. 配置读取不加载真实 `.env` 文件，只读取进程环境和测试显式参数，避免测试或启动意外读取开发者秘密；
2. Pydantic 错误隐藏输入值，防止短密钥在校验异常中回显；
3. 访问日志只记录 request_id、方法、不含 query 的路径、状态码、耗时和错误类别；
4. 不记录 Authorization、Cookie、查询字符串、请求体、异常消息正文和堆栈；
5. request_id 只接受安全字符和长度，否则重新生成，避免响应头注入；
6. 未处理异常只返回通用提示，异常类型可用于排障，异常消息不记录；
7. 请求校验错误只返回字段位置、错误类型和安全说明，不回显用户输入；
8. 健康检查不返回模型、数据库、路径、环境变量或秘密；
9. `.env`、虚拟环境、数据、日志、备份、导出和本地数据库必须被 Git 忽略；
10. 测试使用虚拟秘密和合成文本，不访问网络、不调用模型、不读取真实记忆。

## 4. 异常与边界

| 场景 | 预期行为 |
|---|---|
| 非法 `APP_ENV` | 配置校验失败，不启动 |
| 非法端口/日志级别 | 配置校验失败，不启动 |
| staging/prod 缺少会话密钥 | 拒绝启动 |
| staging/prod 会话密钥过短 | 拒绝启动，异常不回显密钥 |
| 未知路径 | 统一 404，不泄露路由内部信息 |
| 请求参数校验失败 | 统一 422，不回显输入 |
| 未处理异常 | 统一 500；响应和普通日志无敏感消息/堆栈 |
| 请求自带恶意/超长 request_id | 忽略并生成新 ID |
| 测试环境无真实 API Key | 可运行全部测试 |

## 5. SpecDD 验收与测试映射

| 验收编号 | Given-When-Then 摘要 | 测试文件 |
|---|---|---|
| T01-AC-01 | Given 各环境，When 读取模型配置，Then 符合 D23 且默认禁止模型调用 | `test_config.py` |
| T01-AC-02 | Given 非法环境/端口/日志级别，When 创建配置，Then 拒绝且不启动 | `test_config.py` |
| T01-AC-03 | Given staging/prod 无有效会话密钥，When 创建配置，Then 拒绝；短密钥不回显 | `test_config.py` |
| T01-AC-04 | Given 运行中的应用，When 请求健康检查，Then 只得最小 status 和 request ID | `test_health.py` |
| T01-AC-05 | Given staging/prod，When 请求文档端点，Then 默认关闭 | `test_health.py` |
| T01-AC-06 | Given 404/422/500，When 检查响应，Then 使用统一结构且无堆栈、路径或输入回显 | `test_errors.py` |
| T01-AC-07 | Given 带虚拟秘密的 query/Header/正文和异常，When 检查日志，Then 不出现秘密、query、Header 或正文 | `test_logging.py` |
| T01-AC-08 | Given 仓库配置，When 检查忽略规则和示例，Then 秘密/数据/备份目录被忽略，示例无真实秘密 | `test_repository_hygiene.py` |
| T01-AC-09 | Given 干净虚拟环境，When 安装并运行 pytest，Then 全部测试可重复通过 | 实现后命令证据 |
| T01-AC-10 | Given Uvicorn 本机启动，When 请求健康检查，Then 实际 HTTP 200 后可停止 | 实现后启动冒烟证据 |

## 6. 完成定义

- 已记录未实现时的预期失败；
- 实现后所有 T01 测试通过，无跳过；
- 必要全量回归通过（当前只有 T01 测试）；
- 实际启动冒烟通过；
- `uv.lock` 生成，虚拟环境位于工作区；
- 未创建真实 `.env`、未调用外部服务；
- `progress.md` 记录真实结果、修改文件和遗留项；
- 负责人最终验收后才进入 T02。

## 7. 实施与验证记录

记录日期：2026-12-12。以下为实际执行结果，不代表负责人已完成验收。

### 7.1 TDD 与修正记录

1. 应用实现前执行 `python -m pytest -q`：退出码 4，收集 `tests/conftest.py` 时出现 `ModuleNotFoundError: No module named 'app'`，当时 0 个测试被执行，符合尚未实现时的预期失败。
2. 首次实现后执行 `python -m pytest -q`：结果为 2 failed、23 passed。两项失败来自测试输入 `req-test-0001`、`req-log-test-0001` 不符合已定义的 `req_` 加安全后缀契约；实现按契约重新生成 ID。测试数据随后分别修正为 `req_test_0001`、`req_log_test_0001`，未删除安全断言，也未放宽实现规则。
3. 收尾核对时移除了计划外的 `GET /` 重复状态端点；T01 仅保留规格要求的 `/health/live`，未知路径继续走统一 404。该调整未改变既定验收标准。

### 7.2 最终命令证据

| 检查 | 实际结果 |
|---|---|
| `uv lock --check` | 通过；`Resolved 26 packages` |
| `uv sync --locked --group dev --reinstall` | 退出码 0；按锁文件重装 25 个包。出现 uv 跨文件系统无法硬链接、改用完整复制的性能提示，不是安装失败 |
| 最终代码 `uv run python -m pytest -q` | **25 passed, 2 warnings in 0.13s**；0 failed、0 skipped |
| 最终代码 `uv run --isolated --locked --group dev python -m pytest -q` | 退出码 0；安装 25 个包后 **25 passed, 2 warnings in 0.10s**；使用 uv 隔离虚拟环境 |
| 编辑器诊断 `GetDiagnostics` | 0 files、0 diagnostics |
| `.env` 检查 | 未发现真实 `.env` |
| 外部服务 | 未调用模型或飞书，未产生 API 费用 |

主要实测版本：FastAPI 0.162.7、Pydantic 2.14.4、pydantic-settings 2.16.4、Uvicorn 0.54.0、Starlette 1.10.0、HTTPX 0.28.1、pytest 9.2.0。

### 7.3 真实启动冒烟

首次冒烟脚本因 PowerShell 向 `python -c` 传递多行引号内容失败，Python 报 `SyntaxError`，服务未启动；该次不计为通过。

修正传参后曾在端口 21660 通过冒烟。最终代码补齐 `Request` 类型导入后，又在 `127.0.0.1:48385` 复验：

- `/health/live` 返回 HTTP 200，响应体为 `{"status":"ok"}`；
- `X-Request-ID` 以 `req_` 开头；
- `GET /` 返回统一 404，确认计划外重复端点已移除；
- 输出 `UVICORN_FINAL_SMOKE=PASS`；
- 验证后进程已终止。

此前还在随机端口 53380 完成过一次同类冒烟，结果为 HTTP 200。

### 7.4 未决警告与验证边界

测试保留两条上游弃用警告，未通过忽略警告隐藏：

1. FastAPI 遥测依赖的 `opentelemetry._logs` 已弃用，未来需关注 FastAPI/OpenTelemetry 升级；
2. Starlette TestClient 与当前 HTTPX 组合提示未来安装 `httpx2`，需在依赖升级时复核。

本轮在当前 Windows 工作区完成锁文件校验、强制重装、uv 隔离虚拟环境测试和真实端口启动冒烟；尚未在另一台机器或全新克隆目录验证。生产密钥预检不代表登录、CSRF、HTTPS 或部署安全已经完成。
