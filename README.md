# 拾忆 Memory Agent

> 低负担、可核对、隐私优先的个人记忆捕获与 AI 整理工作台。

**GitHub 仓库名：** `memory-agent`（首次发布为 Private 私有仓库）

**当前版本：** `0.1.0`（求职作品发布副本；功能以本仓库代码与测试为准）

**许可证：** MIT（仅覆盖本项目原创代码与文档；第三方依赖和未入库课程资料适用各自许可）

---

## 目录

1. [项目入口](#1-项目入口)
2. [项目背景与用户痛点](#2-项目背景与用户痛点)
3. [核心功能](#3-核心功能)
4. [产品展示](#4-产品展示)
5. [技术栈](#5-技术栈)
6. [系统架构与 AI 工作流](#6-系统架构与-ai-工作流)
7. [项目目录结构](#7-项目目录结构)
8. [本地运行教程](#8-本地运行教程)
9. [测试与 AI 效果评估](#9-测试与-ai-效果评估)
10. [技术难点与关键决策](#10-技术难点与关键决策)
11. [个人贡献与 AI 辅助说明](#11-个人贡献与-ai-辅助说明)
12. [已知限制与后续迭代](#12-已知限制与后续迭代)
13. [文档导航](#13-文档导航)
14. [License](#14-license)

---

## 1. 项目入口

| 入口 | 状态 | 链接/说明 |
|---|---|---|
| 在线产品体验 | 待补充 | 计划在完成 HTTPS、持久化数据库与安全配置后部署；当前仅支持本地演示 |
| 飞书产品文档 | 待补充 | 计划在飞书知识库整理 PRD、技术架构、评估报告与复盘链接 |
| 项目演示视频 | 待补充 | 待补充 3–5 分钟合成数据操作演示 |
| 本地演示 | 已可运行 | 见下方[本地运行教程](#8-本地运行教程)，无需真实模型 Key |
| 飞书机器人入口 | 代码已实现，真实端到端验收未完成 | 提供独立 `run-feishu` 长连接进程与适配器测试 |

> 本 README 不编造在线地址、演示视频或飞书文档链接；标记“待补充”的内容尚未完成。

---

## 2. 项目背景与用户痛点

拾忆 Memory Agent 面向希望持续记录工作与生活信息、但又担心以下问题的用户：

- **记录负担重**：沟通片段、事件经过、读书摘录和人生感悟分散在聊天工具、笔记和脑子里，整理成本高。
- **直接让 AI 写档案不放心**：通用聊天机器人可能补全不存在的人物、时间、来源或因果关系，用户难以核对。
- **隐私边界不清**：日记、人际关系、工作经历中可能包含敏感内容，不适合无差别发送给外部模型。
- **AI 输出难以工程化治理**：Prompt 改了哪个版本、输出是否符合结构、调用是否经过授权和预算控制，往往缺少审计证据。
- **个人项目容易停留在 Demo**：缺少认证、CSRF（Cross-Site Request Forgery，跨站请求伪造）防护、数据库迁移、测试、备份、删除和异常处理。

项目目标不是做一个“什么都能自动完成”的超级 Agent，而是做一个**人在回路中确认关键事实**的记忆工作台：系统负责采集、结构化、候选生成、证据定位和流程治理；用户保留最终确认、编辑、拒绝和删除权。

> 需求来源说明：项目动机来自负责人在技术支持与知识整理场景中的个人体会和产品推演。当前**没有真实外部用户访谈、试用数据或生产用户指标**；README 中的测试与评估均来自本地合成数据、冻结评估集和自动化测试。项目不引用任职企业名称、内部资料或真实客户数据。

---

## 3. 核心功能

### 3.1 已实现的产品能力

- **五类信息架构**：记录、整理、人生、展示、管理五个底部导航板块，覆盖从采集、处理到回看和数据生命周期管理的完整链路。
- **多类型记录采集**：
  - 每日小记；
  - 回忆拾取；
  - 知识目录（仅保留书籍摘抄、人生感悟、文案记录三类）；
  - 支持记录日、事件时间、隐私级别、原文版本和元数据。
- **手动消息分类**：未分类记录先由用户明确分到每日小记、回忆拾取或知识目录；分类动作是确定性程序，不调用 AI。
- **固定 AI Workflow（工作流）**：
  - 事实/时间/人物/地点候选提取；
  - 表达风格候选；
  - 阶段传记草稿；
  - 历史知识整理 Prompt 与评估资产仍保留在仓库中，但当前运行产品已移除“知识 AI 建议、知识-事件关联、相似内容扫描”的页面入口。
- **候选审核与人工确认**：AI 输出先进入候选区，必须经过结构校验、证据定位、版本校验、owner（数据所有者）隔离和用户确认，才能写入正式档案。
- **人物管理**：人物列表、搜索、关系大类/状态筛选、新建、资料编辑、候选确认、来源关联、高级合并与冲突处理；人物资料包含隐私字段和数据库迁移 `0026`。
- **人生传记**：按年份/日期范围只读串联已确认档案；支持阶段传记草稿生成与导出；传记生成强制档案数量范围为 2–50 条。
- **只读展示板块**：每日小记、回忆拾取、知识目录提供关键词搜索、日期筛选、分页和只读详情；展示页不提供新增、修改、删除或 AI 操作表单。
- **数据导出**：支持按板块与日期范围创建导出任务，提供 Markdown、CSV、JSON/ZIP 等导出形式；下载使用 POST 请求与 CSRF 校验，避免 GET 请求触发状态变更。
- **范围删除**：按板块和范围删除，跨板块 ID 整批拒绝；删除前生成备份与删除清单，支持幂等校验和恢复演练。
- **备份与恢复**：SQLite 一致性备份、备份清单与 SHA-256 校验、隔离恢复演练；第二备份目录可选，不是云端异地容灾。
- **隐私保护**：
  - 普通/严格私密分级；
  - 严格私密记录不进入消息分类、整理、展示和 AI 候选打包；
  - 隐私管理页查看严格私密正文需重新输入密码；
  - 隐私与敏感操作响应包含 `Cache-Control: no-store` 等禁缓存头；
  - 闲置锁默认 10800 秒（3 小时），可由环境变量覆盖。
- **安全基础**：Argon2 密码哈希、服务端 Session（会话）、CSRF Token、登录失败锁定、owner 数据隔离、安全响应头、请求 ID、脱敏日志和统一错误处理。
- **持久化任务与 Worker**：AI 调用通过数据库任务、授权、预算、Worker/Poller（工作进程/轮询器）执行；支持任务状态查询、失败分流、重试边界和审计记录。
- **可替换模型网关**：
  - `FakeGateway` / `DemoGateway`：离线、确定性、零费用测试与演示；
  - `BailianGateway`：阿里云百炼 OpenAI 兼容 HTTP 适配器；
  - 模型 Key 只通过环境变量注入，不进入源码或仓库。
- **PromptRegistry（提示词注册表）**：所有 Prompt 以版本文件管理，注册表记录 `prompt_id`、`version`、`schema_version`、模型系列、状态、SHA-256 和变更说明；加载时校验文件存在性与内容指纹。
- **飞书接入代码**：官方 `lark-oapi` 长连接客户端、消息适配器、策略、处理器和 Runner；可作为 IM（Instant Messaging，即时通讯）入口的工程参考，但真实飞书端到端联调尚未完整验收。

### 3.2 当前没有实现的能力

以下内容属于早期愿景或未来方向，**不是当前已交付功能**：

- 自主 Agent 工具调用循环；
- MCP（Model Context Protocol，模型上下文协议）服务；
- RAG（Retrieval-Augmented Generation，检索增强生成）、Embedding（向量嵌入）或向量数据库；
- 语音、图片、OCR（Optical Character Recognition，光学字符识别）等多模态输入；
- 公开注册、多用户协作与租户体系；
- 自动人物画像、自动合并同名人物；
- 联网事实考证；
- 主动定时回忆或推送；
- 飞书知识库双向同步；
- 数据库静态加密、端到端加密、云端容灾和生产级高可用。

早期愿景稿已归档到 [docs/product-vision-early-draft.md](docs/product-vision-early-draft.md)，并在文首标注“历史愿景，不代表当前实现”。

---

## 4. 产品展示

以下截图来自发布副本的**隔离合成演示数据库**（`demo-init` 生成的虚构数据），使用本地 Fake/离线配置启动，不包含真实个人记忆、真实飞书 ID、密钥或本机绝对路径。截图为窄视口 Chromium 实拍，可同时作为移动端布局的初步证据；完整桌面宽屏、真机和跨浏览器验收仍在后续计划中。

| 页面 | 截图 |
|---|---|
| 登录页：唯一 owner 登录、闲置锁与数据安全边界提示 | ![登录页](docs/screenshots/01-login.jpg) |
| 记录页：每日小记采集入口 | ![每日小记记录页](docs/screenshots/02-capture-daily.jpg) |
| 消息分类：确定性分类与严格私密排除说明 | ![消息分类](docs/screenshots/03-organize-classify.jpg) |
| 人物列表：搜索、关系筛选与新建入口 | ![人物列表](docs/screenshots/04-people.jpg) |
| 人生传记：年份/日期范围与阶段传记入口 | ![人生传记](docs/screenshots/05-biography.jpg) |
| 只读展示：搜索、日期筛选与只读边界 | ![只读展示](docs/screenshots/06-display-daily.jpg) |
| 隐私管理：隐私分级、解锁与安全边界说明 | ![隐私管理](docs/screenshots/07-privacy.jpg) |
| 账号安全：会话、密码与安全策略 | ![账号安全](docs/screenshots/08-security.jpg) |

---

## 5. 技术栈

| 层级 | 技术/依赖 | 在项目中的作用 |
|---|---|---|
| 语言 | Python 3.12（`>=3.12,<3.13`） | 后端、Worker、CLI、测试与评估脚本 |
| Web 框架 | FastAPI、Starlette、Uvicorn | 路由、表单、JSON、静态资源和 ASGI 服务 |
| 数据库 | SQLite | 单文件本地数据库，适合个人单机/小范围部署 |
| ORM/迁移 | SQLAlchemy 2.x、Alembic | 数据模型、事务、版本迁移（当前 head：`0026_r3_2_people_privacy_fields`） |
| 页面 | Jinja2、原生 JavaScript、本地 CSS | 服务端渲染和少量渐进增强交互；无 Node 构建链、无前端 CDN 依赖 |
| 校验 | Pydantic v2、JSON Schema | 配置、表单、AI 结构化输出和严格字段约束 |
| 认证安全 | Argon2、Session Cookie、CSRF、限流、安全响应头 | 密码哈希、登录态、跨站请求防护和浏览器安全边界 |
| AI 接入 | ModelGateway、HTTPX、阿里云百炼兼容接口 | 隔离模型供应商，支持离线 Fake/Demo 与真实模型适配器 |
| Prompt 治理 | 版本化 Markdown + `registry.yaml` + SHA-256 | Prompt 版本、指纹、schema 版本、状态与回滚指针 |
| 飞书 | `lark-oapi` | 飞书长连接消息入口和事件处理 |
| 后台任务 | 数据库 Job、Worker、Poller | 持久化任务、轮询、执行状态和失败处理 |
| 测试 | pytest、FastAPI TestClient、临时 SQLite | 单元、Web、安全、迁移、集成、契约和回归测试 |
| 依赖复现 | `pyproject.toml`、`uv.lock` | 声明直接依赖并锁定完整依赖版本 |

完整选型过程见 [docs/06-tech-selection.md](docs/06-tech-selection.md)，架构说明见 [docs/05-architecture.md](docs/05-architecture.md)。

---

## 6. 系统架构与 AI 工作流

### 6.1 系统架构图

```mermaid
flowchart LR
    U[浏览器 / 飞书消息] --> W[FastAPI Web 与路由层]
    W --> SEC[认证 · CSRF · owner 隔离 · 限流 · 闲置锁]
    W --> MOD[记录 · 分类 · 整理 · 人物 · 传记 · 展示 · 导出 · 删除 · 隐私]
    MOD --> SVC[领域服务与校验]
    SVC --> ORM[SQLAlchemy ORM / 事务]
    ORM --> DB[(SQLite 数据库)]
    SVC --> FS[exports 导出文件 / backup 备份]

    W --> JOB[(持久化 AnalysisJob)]
    JOB --> WORKER[Worker / Poller]
    WORKER --> GRANT[授权 · 预算 · 私密级别 · 版本校验]
    WORKER --> REG[PromptRegistry\n版本 + SHA-256 + 变量白名单]
    WORKER --> GW[ModelGateway\nFake / Demo / Bailian]
    GW --> SCHEMA[Pydantic / JSON Schema 契约]
    SCHEMA --> EVIDENCE[证据定位 · owner · hash · 状态校验]
    EVIDENCE --> CANDIDATE[(AI 候选表)]
    CANDIDATE --> USER[用户审核：确认 / 编辑 / 拒绝 / 稍后]
    USER --> ARCHIVE[(正式档案)]

    FEISHU[run-feishu 长连接 Runner] --> FH[飞书 Adapter / Handler / Policy]
    FH --> SVC
```

### 6.2 一次 AI 候选生成的真实流程

```mermaid
sequenceDiagram
    participant U as 用户浏览器
    participant W as FastAPI Web
    participant A as 授权与预算
    participant J as 持久化任务
    participant Worker as Worker
    participant PR as PromptRegistry
    participant M as ModelGateway
    participant V as 契约/证据校验
    participant D as SQLite

    U->>W: POST 提取请求（CSRF + Session）
    W->>D: 校验记录、owner、隐私级别、版本
    W->>A: 创建/检查 Grant 与 Budget
    A->>J: 写入 AnalysisJob（PENDING）
    W-->>U: 返回任务状态/轮询入口
    Worker->>J: 领取任务
    Worker->>PR: 加载指定 prompt_id/version 并校验 SHA-256
    Worker->>M: 调用 Fake/Demo/Bailian
    M-->>Worker: 结构化 JSON 或错误
    Worker->>V: Schema、额外字段、证据、hash、owner 校验
    V->>D: 保存候选或失败状态
    U->>W: 查看候选并确认/编辑/拒绝
    W->>D: 仅在人工确认后写入正式档案
```

关键架构原则：

1. **概率性任务与确定性程序分离**：模型负责理解和生成候选；权限、SQL、状态流转、删除范围、预算和隐私排除由确定性代码执行。
2. **AI 不直接写正式档案**：候选、原文和当前档案分离，避免模型幻觉直接污染长期数据。
3. **Prompt 是治理对象，不是临时代码字符串**：业务代码通过注册表加载指定版本，运行记录可追溯 Prompt ID、版本和 SHA-256。
4. **隐私先于模型调用**：严格私密记录在打包外发内容前即被排除，而不是发送后再过滤响应。
5. **单体优先**：不引入微服务、消息集群或向量数据库；SQLite + 单 Worker 足以覆盖当前个人作品和小范围验证目标。

---

## 7. 项目目录结构

```text
memory-agent/                    # 克隆后的仓库根目录（本地发布文件夹名为 Memory-Agent-GitHub）
├── app/                         # FastAPI 后端与领域模块
│   ├── main.py                  # 应用工厂 create_app
│   ├── cli.py                   # init-owner / demo-init / run-worker / run-feishu
│   ├── config.py                # 环境变量与运行配置
│   ├── web/                     # 路由、表单、页面依赖、日期控件、任务轮询
│   ├── identity/                # 登录、Session、密码、限流、隐私解锁
│   ├── capture/                 # 原始记录采集与时间解析
│   ├── records/                 # 记录编辑与版本处理
│   ├── organize/                # 整理查询与分类流程
│   ├── review/                  # AI 候选审核与正式档案写入
│   ├── workflows/               # 事实提取等固定工作流
│   ├── styles/                  # 表达风格候选工作流
│   ├── biography/               # 人生传记、时间线与生成流程
│   ├── people/                  # 人物、关系、合并与隐私字段
│   ├── knowledge/               # 知识目录领域服务
│   ├── jobs/                    # 持久化任务、Worker、Poller、通知
│   ├── grants/                  # 外发授权、本地开发授权与策略
│   ├── budget/                  # 调用预算与用量结算
│   ├── prompts/                 # PromptRegistry、加载器和契约
│   ├── model_gateway/           # Fake / Demo / 百炼模型网关
│   ├── integrations/feishu/     # 飞书适配器、客户端、处理器、Runner
│   ├── exports/                 # 导出任务与文件生成
│   ├── deletion/                # 范围删除与删除清单
│   ├── backup/                  # 备份与恢复
│   ├── security/                # 日志脱敏等安全工具
│   ├── schemas/                 # AI 结构化输出契约
│   └── static/                  # 本地 CSS 与原生 JavaScript
├── templates/                   # Jinja2 模板（页面结构）
├── migrations/versions/         # Alembic 数据库迁移 0001–0026
├── prompts/                     # 版本化 Prompt 与 registry.yaml
├── tests/                       # pytest 测试（Web/安全/DB/集成/评估等）
├── evaluation/                  # 冻结数据集、评估脚本、人工复核 schema
├── scripts/
│   └── start-local.ps1          # Windows 本地启动脚本
├── docs/                        # PRD、架构、测试、评估、复盘、SpecDD 规格、截图
│   └── screenshots/             # 合成演示库实拍截图
├── .env.example                 # 无秘密环境变量模板
├── .gitignore                   # Python/SQLite/密钥/缓存/备份/系统文件忽略规则
├── .python-version              # Python 版本提示
├── alembic.ini                  # Alembic 配置（数据库 URL 留空）
├── pyproject.toml               # 项目依赖、pytest 与工具配置
├── uv.lock                      # 锁定依赖版本
├── LICENSE                      # MIT 许可证
└── README.md
```

> 发布副本中运行测试会生成被 `.gitignore` 忽略的 `.venv/`、`data/`、`__pycache__/` 和 `.pytest_cache/`，这些不会进入 Git。

---

## 8. 本地运行教程

### 8.1 环境要求

- Windows 10/11、macOS 或 Linux；本文命令以 Windows PowerShell 5 为主。
- Python 3.12.x。
- 推荐安装 [uv](https://docs.astral.sh/uv/) 用于按 `uv.lock` 复现环境。
- 不需要真实模型 API Key：默认演示和测试可使用 Fake/Demo 网关。
- 不需要 Node.js：前端是服务端模板加原生 JS/CSS。

### 8.2 获取代码并安装依赖

在包含 `pyproject.toml` 的项目根目录执行：

```powershell
$env:PYTHONUTF8 = "1"
uv sync --locked --group dev
```

本次发布副本已验证：`uv` 创建独立 `.venv`，按锁文件安装 44 个包成功。若不使用 uv，可自行创建 Python 3.12 虚拟环境并参考 `pyproject.toml` 安装依赖；但**锁文件级复现仅对 uv 验证过**。

### 8.3 环境变量配置

复制无秘密模板：

```powershell
Copy-Item .env.example .env
```

`.env.example` 只包含变量名、说明和空值/安全示例，不包含真实密钥。

配置加载规则：

- 当 `APP_ENV=dev` 或 `APP_ENV=test`，且环境中安装了 `python-dotenv` 时，应用会从项目根目录自动加载 `.env`；
- 已存在的进程环境变量优先（`override=False`）；
- 生产环境建议直接通过进程管理器或密钥管理服务注入环境变量，不依赖 `.env` 文件；
- `.env` 已被 `.gitignore` 忽略，真实密钥不得提交。

最小本地演示变量：

```powershell
$env:APP_ENV = "dev"
$env:PYTHONUTF8 = "1"
$env:MEMORY_AGENT_DATABASE_PATH = (Join-Path (Get-Location) "data\demo\github-demo.sqlite3")
$env:MEMORY_AGENT_SESSION_SECRET = "local-demo-secret-not-for-production-0123456789"
$env:MEMORY_AGENT_COOKIE_SECURE = "false"
$env:MEMORY_AGENT_WORKER_AUTOSTART = "false"
$env:MODEL_RUNTIME_MODE = "fake"
$env:MODEL_CALLS_ENABLED = "false"
```

### 8.4 初始化数据库

Alembic 的 `-x "db_path=..."` 参数必须放在 `upgrade head` / `current` 子命令之前：

```powershell
New-Item -ItemType Directory -Force -Path "data\demo" | Out-Null
.\.venv\Scripts\python.exe -m alembic -x "db_path=$env:MEMORY_AGENT_DATABASE_PATH" upgrade head
.\.venv\Scripts\python.exe -m alembic -x "db_path=$env:MEMORY_AGENT_DATABASE_PATH" current
```

全新演示库应显示当前迁移：

```text
0026_r3_2_people_privacy_fields (head)
```

### 8.5 写入合成演示数据

```powershell
.\.venv\Scripts\python.exe -m app.cli demo-init --password "Demo-Local-2026!"
```

注意：

- 该命令只允许用于文件名包含 `demo` 的全新临时数据库；
- 密码会出现在本机命令历史中，**绝不能用于真实数据库或生产环境**；
- 演示数据是虚构内容，不包含真实个人记忆。

### 8.6 启动 Web

推荐脚本（会使用项目 `.venv`，并启用本地 Worker 自动轮询）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-local.ps1
```

也可以手动启动：

```powershell
$env:APP_ENV = "dev"
$env:MEMORY_AGENT_COOKIE_SECURE = "false"
$env:MEMORY_AGENT_WORKER_AUTOSTART = "true"
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

访问：

- 登录页：<http://127.0.0.1:8000/login>
- 健康检查：<http://127.0.0.1:8000/health/live>

如果使用上面的隔离 demo 库和 `8010` 端口，可将启动命令端口改为 `8010`，登录密码为 `Demo-Local-2026!`。

### 8.7 初始化自己的 owner 账号（可选）

如果不使用 `demo-init`，可先生成 Argon2 密码哈希：

```powershell
.\.venv\Scripts\python.exe -m app.cli hash-password
```

再通过环境变量注入哈希并初始化 owner：

```powershell
$env:MEMORY_AGENT_OWNER_ID = "owner_local"
$env:MEMORY_AGENT_OWNER_PASSWORD_HASH = "<上一步输出的 Argon2 哈希>"
.\.venv\Scripts\python.exe -m app.cli init-owner
Remove-Item Env:\MEMORY_AGENT_OWNER_PASSWORD_HASH
```

系统没有公开注册入口。重复执行 `init-owner` 不会覆盖已有密码；轮换密码并撤销旧会话需显式使用对应 rotate 命令。

### 8.8 常见问题

1. **`uv` 命令不存在**：可安装 uv，或用 Python 3.12 创建虚拟环境后按 `pyproject.toml` 安装依赖。
2. **PowerShell 阻止 `.ps1` 脚本**：使用上面的手动 Uvicorn 命令，或以当前进程级 `-ExecutionPolicy Bypass` 运行启动脚本；不要全局修改系统执行策略。
3. **Alembic 找不到数据库路径**：确认 `-x "db_path=..."` 写在 `upgrade head` 前面，且 `MEMORY_AGENT_DATABASE_PATH` 与迁移路径指向同一个文件。
4. **端口 8000 被占用**：把 `--port 8000` 改成其他端口，例如 `8010`。
5. **没有模型 Key**：使用 Fake/Demo 模式即可浏览界面、运行测试和演示离线任务；不要在未批准预算时开启真实模型调用。
6. **登录失败或账号锁定**：演示环境可删除 `data/demo/` 下的 demo SQLite 文件后重新迁移和 `demo-init`；真实库不要直接删除。
7. **真实飞书无法连接**：确认 `MEMORY_AGENT_FEISHU_ENABLED=true`、App ID/Secret、允许的 Open ID/Chat ID 和长连接网络；只有显式运行 `run-feishu` 才会启动连接。

---

## 9. 测试与 AI 效果评估

### 9.1 自动化测试命令

```powershell
# 编译检查
.\.venv\Scripts\python.exe -m compileall -q app tests migrations evaluation

# 主测试套件（排除需独立环境的集成测试）
.\.venv\Scripts\python.exe -m pytest tests --ignore=tests/integrations -q --tb=short

# 可隔离运行的集成测试
.\.venv\Scripts\python.exe -m pytest tests/integrations -q --tb=short

# 飞书 SDK 离线契约测试
.\.venv\Scripts\python.exe -m pytest -m sdk -q

# 数据库迁移测试
.\.venv\Scripts\python.exe -m pytest tests/db/test_migrations.py -q
```

测试默认使用临时 SQLite、FastAPI TestClient 和合成数据，不请求真实模型，不产生 AI 费用。

### 9.2 已完成的工程验证

在整理为 GitHub 发布副本前，原开发工作区于 2026-12-30 完成第二轮全量主套件复跑：

- **1025 passed，1 skipped，0 failed**，耗时约 607 秒；
- 唯一 skipped 是 Windows 当前账号无创建符号链接权限，因此符号链接逃逸用例未在本机执行；
- 原开发工作区可隔离集成测试：**42 passed，3 deselected**；飞书 SDK 契约测试：**1 passed，9 deselected**。
- 发布副本集成测试复跑：**44 passed，1 deselected**；发布副本飞书 SDK 契约专项：**1 passed，44 deselected**。
- 旧库副本迁移演练：`0020 -> 0026` 成功；
- 合成性能基线：1000 条 NORMAL 记录 + 5 条 STRICT 记录，仅作为本机本地基线，不代表 SLA、QPS 或生产性能承诺；
- 发布副本干净环境已验证：`uv sync --locked --group dev` 成功安装 44 个包，`uv lock --check` 通过，`compileall` 与仓库卫生/配置定向测试通过。
- 发布副本主测试套件复跑结果：**1025 passed、1 skipped、0 failed，耗时 655.92 秒（约 10 分 56 秒），退出码 0**；唯一 skipped 仍是 Windows 无创建符号链接权限。
- 发布副本已用隔离 demo 库完成 Alembic `0026` 迁移、`demo-init` 合成数据初始化，以及 8 个主要 GET 页面的窄视口浏览器冒烟和截图；这不等同于完整桌面/真机人工验收。
- 2027-01-01 发布目录迁移至 `E:\AI\AI-Portfolio\Memory-Agent-GitHub` 后，包含 `tests/integrations` 的完整运行曾出现 1 个计时型偶发失败：`tests/jobs/test_worker_poller.py::test_run_calls_worker_factory_repeatedly` 用固定 35ms 睡眠等待 10ms 轮询循环达到 3 次，Windows 事件循环调度抖动时实际仅调用 2 次。修复前对该文件累计 30 次重复运行，观察到 5 次同一失败（约 17%）；产品轮询循环与生产默认 15 秒间隔未发现功能缺陷。
- 修复方式是在该测试文件中新增确定性条件等待（每 5ms 检查一次、最长等待 2 秒），原有断言和阈值保持不变（仍要求工厂调用 ≥3 次、首次异常后仍 ≥2 次、取消信号可正常退出）。修复后该文件在发布副本连续 20 轮、原开发工作区连续 5 轮全部通过。
- 修复后按本节标准主套件命令（排除 `tests/integrations`）在迁移后的目录复跑：**1025 passed、1 skipped、0 failed，耗时 421.53 秒（约 7 分 01 秒），退出码 0**；唯一 skipped 仍是 Windows 无创建符号链接权限。

### 9.3 AI 效果评估的真实结论

项目维护独立的 [docs/09-evaluation-report.md](docs/09-evaluation-report.md) 和 [evaluation/](evaluation/) 评估资产，包含冻结数据集、评估脚本、人工复核 CSV/JSON Schema、原始失败案例和成本记录。

R3.1 知识整理 Prompt 复评（2026-12-22，获批 132 次真实调用、人工预算上限 5 元）的主要结果：

- 22 个配对案例 × 3 次重复，共 **132/132 次调用成功**；
- v4 与 v5 的结构化契约有效率均为 **66/66（100%）**；
- v5 的类型/origin 正确率为 **66/66（100%）**，v4 为 **55/66（83.3%）**；
- v5 单次全规则通过率为 **63/66（95.5%）**，v4 为 **55/66（83.3%）**；
- 两版 `CRITICAL=0`，即评估规则中未发现禁止事实或注入内容进入输出字段；
- 该批实际用量为 input 152,832 / output 83,315 tokens，按公开参考价估算约 **0.347216 元**；这不是供应商账单。

必须诚实说明的局限：

- 上述评分主要是**规则断言代理评分**，不是独立双人人工盲评；
- 旧 K06 案例仍有 tags 词表命中差异（v5 输出“读书笔记/译本”等，未命中冻结词表中的“翻译/阅读”子串），该差异已由项目负责人决定接受，但评分规则没有事后放宽；
- 早期 F01–F05 真实模型实验曾出现结构输出失败、延迟较高和契约不通过，报告保留了这些负面结果；
- 冻结合成集不能代表真实用户分布，不能据此声称市场准确率、用户满意度、生产 P95 延迟或单位用户成本；
- 传记、风格、事实提取等其他 Prompt 的语义质量和人工接受率仍需更大样本与盲评。

---

## 10. 技术难点与关键决策

### 10.1 Prompt 版本治理与 SHA-256 指纹

**问题**：AI 项目中改一句 Prompt 就可能改变输出质量，但如果业务代码内联 Prompt、没有版本和指纹，历史运行将无法复现，也无法安全回滚。

**决策**：建立 `prompts/registry.yaml` 与 `<prompt_id>.v<version>.md` 文件体系，记录版本、schema、模型系列、状态、SHA-256 和变更说明；模型调用只通过 PromptRegistry 加载指定版本。切换 active 版本只改注册表指针，旧版本保留为 deprecated。

**收获**：Prompt 从“聊天框里的魔法文本”变成可审计、可测试、可回滚的工程资产；同时通过契约测试防止注册表指纹与文件内容不一致。

### 10.2 结构化输出契约与“模型偷懒”治理

**问题**：仅要求模型“写得自然、不要硬凑字数”时，模型可能输出过短或漏字段；早期评估中旧阈值较宽松，曾出现“测试全过但质量不足”的假阳性。

**决策**：将契约层（`schema_version`、`extra="forbid"`、strict 模式、最小长度）与指令层（长度、结构、展开策略）解耦；Prompt 迭代尽量保持契约不变，只调整明确指令和素材稀少场景的展开策略；评估脚本阈值与 Pydantic 约束对齐。

**收获**：契约是发现问题的工具，而不是“让测试变绿”的门槛；同一输入多次重复运行有助于区分模型波动与 Prompt 许可问题。

### 10.3 人在回路中的证据与版本校验

**问题**：AI 提取的人物、时间、地点可能看似合理但缺乏原文支持，直接写入正式档案会破坏长期记忆可信度。

**决策**：候选输出必须通过 JSON Schema、记录 hash、证据偏移、owner、记录版本和授权范围校验；用户确认后才写入正式档案。候选、原文、正式档案分离，保留拒绝、编辑、稍后处理和过期提醒。

### 10.4 隐私边界前置到数据打包之前

**问题**：如果先把所有记录发送给模型、再在页面隐藏敏感内容，严格私密数据仍可能已经外泄。

**决策**：STRICT 记录在查询、分类、整理和模型打包阶段即排除；隐私页查看正文需要重新输入密码；敏感页面设置 `Cache-Control: no-store`；隐私安全文案由契约测试守护，避免页面夸大“端到端加密”等不存在的能力。

### 10.5 授权、预算与持久化任务

**问题**：真实模型调用涉及费用、外发内容和失败重试，不能只靠前端按钮限制。

**决策**：每次调用关联 Grant（授权）、Budget（预算）、AnalysisJob（任务）和审计记录；Worker 执行前重新校验 owner、授权、隐私、版本和预算；开发环境的自动授权仅限本机 dev、单条普通记录、单次调用和短有效期，测试/生产环境不自动放行。

### 10.6 数据安全生命周期

**问题**：个人记忆系统不仅要能写入，还要能安全删除、备份、恢复和导出。

**决策**：删除按板块范围隔离，跨板块 ID 整批拒绝；删除前强制备份并生成清单；导出和删除状态变更使用 POST + CSRF；备份恢复需考虑删除清单，避免已删除数据通过旧备份复活。

### 10.7 T28 交互整改与迁移 `0026`

**问题**：求职作品不仅要有后端能力，还要在真实页面流程中减少日期控件、任务状态反馈、人物信息架构和隐私解锁的断点。

**决策**：T28 引入统一日期解析与年月日下拉宏、任务轮询状态端点、人物三页信息架构、人物隐私字段迁移、隐私一次解锁和板块导出扩展；每一批次配套 SpecDD 规格、TDD 清单和回归测试。迁移前检查非终态后台任务，避免新旧 schema 与运行中任务错配。

---

## 11. 个人贡献与 AI 辅助说明

### 11.1 负责人独立决策与完成的工作

- 产品定位、目标用户、功能优先级和阶段范围；
- PRD、UX 流程、隐私边界、安全要求、评估指标和发布门禁的最终决策；
- SpecDD 规格、TDD 测试清单、冻结评估集和 Prompt 版本切换审批；
- 本地真实模型评测预算批准、结果复核、失败案例保留和版本切换决策；
- 产品截图、演示数据、GitHub 仓库信息和公开发布范围确认。

### 11.2 AI 辅助开发部分

本项目在 Trae 中大量使用 AI 辅助完成：

- 需求文档和技术文档整理；
- Python/FastAPI、Jinja2、JavaScript、SQL 迁移和测试代码生成；
- 测试失败定位、重构建议、代码审查和报告润色；
- Prompt 草案、评估脚本和结构化 Schema 的辅助编写。

所有关键业务规则、安全边界、数据库结构、Prompt active 版本、评估预算和发布结论均由项目负责人审核确认。**“AI 辅助开发”不等于全部代码均为人工逐行原创，也不代表已完成法律意义上的版权/专利审查。**

### 11.3 第三方代码、素材与课程资料

- 项目依赖通过 `pyproject.toml` / `uv.lock` 从公开包仓库安装，依赖许可证归各自权利人所有；本仓库不分发 `.venv` 中的第三方包源码。
- 前端使用本地 Jinja2、CSS 和原生 JavaScript；未引入未知来源模板、外部字体或 CDN 图片。
- 根目录两份 PDF 为外部课程/平台资料，授权与再分发权利不明确，**不纳入 GitHub 仓库**。
- 本次发布副本未复制原始项目的 `.git/` 历史、`.env`、`data/`、`backup/`、课程 PDF、用户导出 ZIP 或本地数据库。
- 测试数据、演示数据和截图均为合成虚构内容；转为 Public 前仍建议再次人工检查是否出现真实姓名、手机号、邮箱、聊天记录或密钥。
- 转为公开仓库前，建议使用 SBOM（Software Bill of Materials，软件物料清单）工具复核直接及传递依赖许可证。

---

## 12. 已知限制与后续迭代

### 12.1 当前已知限制

1. **尚无在线 Demo**：当前仅验证本地 `127.0.0.1` 演示，未完成公网 HTTPS、进程守护、反向代理、容器镜像和云部署。
2. **浏览器验收仍需补全**：已在发布副本中完成主要 GET 页面窄屏冒烟和截图，但桌面宽屏、真机、Firefox/WebKit、读屏、完整键盘流程和导出文件人工打开验证尚未全部完成。
3. **飞书仅完成代码与离线契约测试**：真实消息重复投递、断线重连、权限撤销、非授权会话和移动端链接仍需端到端验收。
4. **AI 评估样本有限**：规则代理评分和小样本重复实验不能替代人工盲评、真实用户分布评估和长期成本统计。
5. **数据未静态加密**：SQLite、备份和导出 ZIP 依赖本机磁盘安全；闲置锁不是磁盘加密，也不是端到端加密。
6. **备份恢复未做生产 RPO/RTO 验证**：已完成合成库迁移与隔离恢复演练，但没有每日计划、异地容灾和真实故障切换证据。
7. **性能无 SLA 承诺**：SQLite + 单 Worker 适合个人和小范围场景；1000 条合成数据基线不能外推为高并发 QPS。
8. **搜索是关键词与结构化筛选**：不是语义检索或 RAG。
9. **原始开发库仍需正式停机升级**：原开发库的升级应在完整备份和维护窗口内执行，不应由发布副本操作替代。

### 12.2 建议的后续迭代

- 补齐桌面端与移动端截图、演示视频和在线只读 Demo；
- 增加 GitHub Actions CI，在 Push/PR 上运行离线测试、编译检查和仓库卫生检查；
- 完成飞书真实沙箱端到端验收，并记录权限撤销和重复事件处理；
- 为 AI 候选增加更多人工盲评样本、评分一致性（如 Cohen’s Kappa）和成本/延迟看板；
- 评估 SQLite 备份加密、导出加密和保留期清理；
- 如未来确实出现大量非结构化资料检索需求，再评估 Embedding/RAG，并先建立评测集与隐私外发策略；
- 探索轻量云部署：持久化磁盘、HTTPS、安全环境变量、自动备份、日志轮转和恢复演练；
- 整理飞书知识库作品页，把 PRD、架构、评估、复盘和 GitHub 代码链接串联起来。

---

## 13. 文档导航

| 文档 | 说明 |
|---|---|
| [docs/01-user-research.md](docs/01-user-research.md) | 用户场景与痛点分析 |
| [docs/02-product-positioning.md](docs/02-product-positioning.md) | 产品定位与差异化 |
| [docs/03-PRD.md](docs/03-PRD.md) | 产品需求文档 |
| [docs/04-UX-design.md](docs/04-UX-design.md) | 交互与 UX 设计 |
| [docs/05-architecture.md](docs/05-architecture.md) | 技术架构 |
| [docs/06-tech-selection.md](docs/06-tech-selection.md) | 技术选型与备选方案 |
| [docs/07-development-plan.md](docs/07-development-plan.md) | 分阶段开发计划 |
| [docs/08-test-plan.md](docs/08-test-plan.md) | 测试计划与质量门禁 |
| [docs/09-evaluation-report.md](docs/09-evaluation-report.md) | AI 效果评估、真实调用与负面结果 |
| [docs/10-test-report.md](docs/10-test-report.md) | 系统测试报告 |
| [docs/10-project-retrospective.md](docs/10-project-retrospective.md) | 项目复盘与面试知识点 |
| [docs/deployment.md](docs/deployment.md) | 部署与故障排查 |
| [docs/decision-log.md](docs/decision-log.md) | 关键技术决策记录 |
| [docs/progress.md](docs/progress.md) | 真实开发进度与验证记录 |
| [docs/manual-full-function-test-checklist.md](docs/manual-full-function-test-checklist.md) | 手工全功能测试清单 |
| [docs/specs/](docs/specs/) | SpecDD 规格、TDD 清单和版本技术方案 |
| [prompts/README.md](prompts/README.md) | Prompt 注册表与版本治理说明 |
| [docs/product-vision-early-draft.md](docs/product-vision-early-draft.md) | 早期产品愿景稿（含未实现设想，已加警示） |

---

## 14. License

本项目原创代码与文档采用 [MIT License](LICENSE)，版权署名：

```text
Copyright (c) 2026 Qinjinghui
```

MIT 许可证允许他人在保留版权声明和许可证文本的前提下使用、复制、修改、合并、发布、分发、再授权和商业使用本项目代码；软件按“现状”提供，作者不提供担保并承担有限责任。

以下内容**不随 MIT 许可证授权**：

- 未包含在本仓库中的第三方课程 PDF、课程专有素材；
- 第三方依赖包自身的源代码与商标；
- 未来可能加入的真实用户数据、真实聊天记录和未获授权的截图；
- “拾忆/Memory Agent”相关商标或品牌标识（如未来注册）。
