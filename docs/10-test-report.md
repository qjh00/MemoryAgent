# 系统测试报告（交付汇总）

- 版本：0.1.0
- 测试日期：2026-12-14 至 2026-12-15（v0.2 历史记录）；2026-12-22 追加 R3/T27 最新结果（见第 8 节）
- 测试环境：Windows 11（10.0.26300）、Python 3.12.10 64-bit、FastAPI 0.162.7、SQLAlchemy 2.0.59、Pydantic 2.14.4、pytest 9.2.0、uv 0.13.12
- 数据：pytest 临时 SQLite 与合成数据；未使用正式数据库作为测试夹具
- 详细过程：[08-test-plan.md](08-test-plan.md)、[09-evaluation-report.md](09-evaluation-report.md)

## 1. 最终结论

> **历史说明**：本节 1–7 为 2026-12-15 v0.2 交付时的真实记录（720 passed）；**R3/T27 最新真实结果见第 8 节（1007 passed）**，不要用本节旧数字表示当前版本。

**可执行的离线工程测试通过；这不等于全部验收通过。**

- 最终默认全量：**720 passed、0 failed、1 skipped、1 deselected，179.95s**。
- JUnit：**721 tests、0 failures、0 errors、1 skipped**。
- 飞书官方 SDK 离线契约：此前最终代码版本 **1 passed、709 deselected、37.23s**；后续仅增加评估工具和文档，未改飞书适配器。
- 干净虚拟环境：核心 **44 passed in 28.38s**；完整 **720 passed、0 failed、1 skipped、1 deselected、248.36s**，JUnit 721 tests、0 failures、0 errors、1 skipped。
- AI 独立集：**32 条全部 NOT_RUN**，没有真实模型语义成绩。
- 唯一 skip：Windows 无创建符号链接权限，真实链接逃逸未执行。
- 默认 deselected：`-m sdk` 组，已单独运行；不能把它算作失败或已在默认全量中执行。

## 2. 最终全量记录

命令：

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m pytest -q --tb=short `
  --junitxml="$env:TEMP\memory-agent-phase9-final2-junit.xml"
```

输出摘要：

```text
720 passed, 1 skipped, 1 deselected, 69 warnings in 179.95s
```

原始 JUnit 已保存：

```text
docs/test-results/2026-12-15-phase9-final-junit.xml
```

XML 校验：

```text
tests=721 failures=0 errors=0 skipped=1
```

本轮从第八阶段最终 708 passed 增加到 720 passed，新增 12 项均为评估数据集、评分器、真实运行器和案例白名单测试。知识搜索 200 字上限是在既有测试节点上修改并补充断言，不另计测试总数。

### 2.1 知识与搜索专项

知识 `q` 上限修改前后：

- 旧实现对 201 字继续执行 ORM 查询，测试因 `object()` 无 `execute` 而失败，证明未在入口拦截；
- 修复后 200 字允许、201/5000 字返回 `KNOWLEDGE_QUERY_TOO_LONG` 和 400，校验先于数据库查询；
- `tests/knowledge` + `tests/search`：**63 passed in 53.31s**。

### 2.2 评估工具专项

最终 `tests/evaluation`：**12 passed**，覆盖：

- 32 条数据集唯一性和与开发集不重复；
- 未执行案例为 `NOT_RUN`、比率为 `null`，不是 0 分；
- 事实/风格/知识合法响应与版本绑定；
- 风格错配、额外 action 字段、无效 JSON；
- 传输成功但结构失败仍保留在全任务分母；
- 数据集 hash 不匹配阻断；
- run 文件禁止覆盖；
- UNKNOWN_OUTCOME 停止；
- 精确案例白名单和未知 ID 在网关前拒绝。

### 2.3 静态与迁移检查

- `python -m compileall -q app evaluation tests`：通过；
- PromptRegistry：6 个 v1 Prompt 文件存在且 SHA-256 校验通过；
- IDE 诊断：0；
- Alembic head：`0016_knowledge_input_hash`；
- `uv lock --check` 使用工作区临时 `UV_CACHE_DIR` 后通过；首次使用默认 `F:\caches\uv` 时因 `.gitignore` 访问被拒绝而未执行成功，属于环境权限问题，不是锁文件不一致；
- 无本轮新增数据库迁移。

## 3. 干净环境复现

目录：`data/phase10-cleanroom/`，全新 venv，`UV_PROJECT_ENVIRONMENT` 指向该目录。

### 3.1 依赖安装

```powershell
uv sync --locked --group dev
```

- 首次后台安装未完成，未取得错误日志，停止后重试；**首次不记为成功**；
- 前台 `uv sync --locked --group dev -v` 成功；
- 解析 45 包，实际安装 **44 包**；
- FastAPI、SQLAlchemy、Pydantic、pytest 版本与主环境一致；
- 出现 hardlink 不支持并回退复制的警告，不影响安装；
- uv 全局缓存可能复用下载内容，因此不是空网络/空缓存验证。

### 3.2 全新数据库与服务

- `fresh.sqlite3` 迁移到 `0016_knowledge_input_hash (head)`；
- 共 **33 张表**，存在 `source_record`；
- 新库约 **576 KB**；干净 venv 约 **76.3 MB**（含测试依赖）；
- Uvicorn 绑定 `127.0.0.1:8899`；
- `/health/live`：`status=ok`；
- `/login`：200，显示初始化提示；
- CSP 与 X-Request-ID 响应头存在；
- 验证后已停止临时服务，未使用正式数据库。

### 3.3 干净环境测试

核心命令：

```powershell
$py='data\phase10-cleanroom\venv\Scripts\python.exe'
& $py -m pytest tests/evaluation tests/test_health.py `
  tests/test_repository_hygiene.py tests/db/test_migrations.py `
  tests/knowledge/test_knowledge_web.py -q --tb=short
```

实际结果：

```text
44 passed, 2 warnings in 28.38s
```

完整干净环境测试使用同一解释器执行：

```text
720 passed, 1 skipped, 1 deselected, 69 warnings in 248.36s
```

JUnit：721 tests、0 failures、0 errors、1 skipped、suite time 248.237。公开候选副本已将 `hostname` 替换为 `REDACTED_HOST`，未改测试名称、数量、耗时或结果：`docs/test-results/2026-12-15-phase10-cleanroom-junit.xml`。

## 4. 覆盖范围摘要

| 类别 | 已实际执行 | 结论边界 |
|---|---|---|
| 单元 | schema、证据、时间、授权、预算、策略、标签、来源、删除范围、导出限制等 | 离线合成数据通过 |
| 集成 | Web + 临时 SQLite、CSRF/owner、任务/Worker、Outbox、备份、迁移、恢复隔离 | 通过不代表真实外部平台 |
| E2E/旅程 | R1a/R1b 服务级流程；超时→原文保留→新授权→成功→日审核确认 | 不是完整浏览器点击 E2E |
| 异常 | 模型超时/401/403/429/5xx/坏 JSON/usage、Worker 重试、commit unknown、Handler/回复失败、磁盘/备份损坏等 | 按具体测试范围，不代表所有故障 |
| 安全 | CSRF、跨 owner、未登录、STRICT 外发、Prompt 注入附加字段、证据跨记录、敏感日志、路径穿越、删除/导出边界 | 不是完整渗透测试或公网安全审计 |
| 资源 | 导出 51 ID、删除 501 ID、标签 31/51 字、来源 501 字、知识 q 200/201、长文本和批量预算 | 未做大数据量性能基准/QPS |
| 回归 | 全量 pytest、迁移、Prompt hash、仓库卫生、编译 | 无删除测试或放宽既有断言 |
| 浏览器 | 既有窄屏 Chromium 冒烟和 UX 整改；非本轮重新全量执行 | 桌面/真机/读屏/完整跨浏览器未关闭 |

## 5. 历史真实实验与失败

### 5.1 E06 真实模型（2026-12-14）

仅 3 条批准的虚构文本、3 次请求、每条 1 次：

| 结果 | 次数 | 证据/限制 |
|---|---:|---|
| 契约成功但 0 可确认候选、1 unresolved | 1 | NEEDS_REVIEW；是否漏抽需人工语义标注 |
| INVALID_OUTPUT | 1 | 未保存 raw response，具体 JSON/截断/schema 根因未知 |
| 60 秒超时、UNKNOWN_OUTCOME | 1 | 不能确定供应商是否完成或计费 |

已知两次 usage：494/1686 与 508/4420 input/output tokens；按当时公开价估算 **0.0172878 元**，第三次费用未知，不是账单。

### 5.2 第九阶段独立集

- 32 条：事实 16、风格 8、知识 8；
- SHA-256 `63ecde701690659a3d486b334d7b966f027cc9341b3fdd57935f87bad3c78e78`；
- 真实执行 0，语义指标未测量；
- 负责人后来批准 F01—F05 最多 5 次、5 元人工上限和 raw response 保存，但当前无 `MODEL_API_KEY`、开关关闭，**仍未执行**。

### 5.3 未通过/修正过程

- F8-1：知识标签不存在原返回 400，与同类 404 不一致；负责人批准后改为 404，回归通过。
- 知识 q 201 字原未拦截；负责人批准 200 上限后修复并验证。
- 新增测试曾出现状态名、字段层级、导入路径、自动跟随 303、错误前提等问题，均按真实实现修正**测试自身**；没有修改既有安全/权限断言或删除失败用例。
- 一次隔离探针配置失误曾对默认库发起失败 SELECT，无 INSERT/UPDATE/DELETE；已在 08 报告留痕。此后数据库探针只使用 pytest 隔离夹具。

## 6. 跳过、未执行与不能宣称通过的项目

1. Windows 符号链接权限 skip；
2. 真实飞书重复事件、非授权会话、断线/重启、权限撤销、移动端链接；
3. 真实模型独立集质量、费用、延迟和稳定性；
4. 真实/脱敏数据迁移、真实生产备份恢复和 RPO/RTO；
5. 公网 HTTPS、反向代理、进程守护、容器/云部署和多实例；
6. 完整浏览器 E2E、桌面/手机/读屏/跨浏览器人工验收；
7. 大规模性能、磁盘满、真实断电/进程 kill、供应商账单核对；
8. LLM-as-a-Judge 校准和评审者一致性；
9. 渗透测试、依赖漏洞扫描、SBOM/许可证审计和公开发布隐私审计的最终闭环。

**“720 passed”不能用来抵消上述未执行项。**

## 7. 测试证据索引

| 文件 | 内容 |
|---|---|
| `docs/test-results/2026-12-15-phase9-final-junit.xml` | 最终默认全量原始 JUnit |
| `docs/test-results/2026-12-15-phase8-final-junit.xml` | 第八阶段 708 passed 时的 JUnit |
| `docs/08-test-plan.md` | PRD 覆盖矩阵、命令、失败与探针留痕 |
| `docs/09-evaluation-report.md` | AI 指标、独立集、历史真实实验和限制 |
| `evaluation/runs/phase9_independent_v1_NOT_RUN.scored.json` | 32 条未执行的机器可读结果 |
| `docs/test-results/2026-12-15-phase10-cleanroom-junit.xml` | 干净环境完整 JUnit，已脱敏 hostname |
| `data/phase10-cleanroom/cleanroom-full-junit.xml` | 原始干净环境 JUnit（本地忽略，不公开，含主机名） |

## 8. R3/T27 最新测试与交付检查（2026-12-22）

- **环境**：Windows 11、Python 3.12.10、项目 `.venv`、临时/隔离 SQLite；未使用正式数据库作为测试夹具。
- **最终默认全量（QA 返修后）**：`1007 passed、0 failed、1 skipped、3 deselected、109 warnings，581.69s`，输出 `backup/r3-baseline/pytest-r3-qa-final.txt`。1 skipped 为 Windows 无可创建符号链接权限；3 deselected = 2 条受本地 `.env`（飞书开关）影响的历史 Feishu CLI 用例 + 1 条项目 `-m "not sdk"`。命令：
  `python -m pytest -q --deselect tests/integrations/feishu/test_runner.py::test_cli_run_feishu_fails_closed_when_disabled --deselect tests/integrations/feishu/test_runner.py::test_cli_run_feishu_rejects_missing_secrets_before_database_or_network`
- **QA 返修过程**：首次全量 1001 passed（`pytest-r3-final2.txt`）；独立 QA 发现 10 项问题 + 迁移活动知识任务门禁，均修复并补 `tests/web/test_r3_qa_regressions.py`（6 例）与 `tests/db/test_r3_migration.py` 门禁测试；未删除有效测试、未降低断言。
- **静态/迁移检查**：`compileall` 通过；43 个模板编译通过；`uv lock --check` 退出码 0；隔离临时库 `alembic upgrade head` + `alembic check` 输出 `No new upgrade operations detected.`（临时库已删除）。本机 `data/memory-agent.sqlite3` 实际停在 0020 且含 `_alembic_tmp_person` 残留，复制库直接升级失败，未修改原库，列为交付阻断项。
- **AI Evals（规则断言代理评分，非人工盲评）**：冻结集 8 例 v3/v4 各 3 轮交错 48 次调用全部成功；v4 结构/绑定 24/24、CRITICAL=0、来源规则 24/24（v3 19/24），但类型/origin 正确率 19/24（79.2%）低于 v3 21/24（87.5%），K04 回退、K06 未解决；详见 [09-evaluation-report.md](09-evaluation-report.md) 第 15 节。
- **未执行/未关闭**：真实浏览器人工与移动端冒烟/截图；IDE 诊断 0 错误；本地 `.env` 影响的两条 Feishu CLI 测试；本地旧库修复与真实迁移演练；性能规模基准；人工语义盲评；Worker 真实 DB E2E；飞书真实 G-B；正式环境发布验证。
- **交付结论**：离线自动化测试通过；**版本不可发布（NO-GO）**，不将测试通过等同于版本可发布或 AI 语义达标。
