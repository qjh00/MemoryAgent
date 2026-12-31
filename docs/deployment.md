# 部署、运维与故障排查

- 适用版本：0.2 本地验收候选（未发布），`0018_call_settlement`（保留 0.1.0 历史部署记录）
- 更新日期：2026-12-17
- **已验证范围**：Windows 11 + Python 3.12.10 + uv 0.13.12，本机回环地址、SQLite、合成/演示数据；全新虚拟环境安装、全新库迁移、Web 健康检查和 pytest。r20 最终全量 880 passed/0 failed/1 skipped/1 deselected（Review 后专项 72 passed/1 skipped）；0016 合成快照的真实迁移往返、旧任务续跑和隔离备份恢复已验证；真实 WEB-SMOKE 的授权→Worker→供应商→结算→失败页链路已执行 1 次。
- **未验证范围**：真实 WEB-SMOKE 成功候选进入 PENDING_REVIEW、正式 Prompt v2 真实模型复测、AI 语义质量与可发布结构合格率、正式/真实个人库升级、真实个人备份恢复与生产切换、公网/云服务器、Linux/macOS、Docker、反向代理、HTTPS 证书、进程守护、多实例、真实飞书完整联调和生产灾难恢复。**Worker 当前固定事实 Prompt v1，改注册表 active 不会切换 Worker；v2 启用前需版本解析/重试一致性变更。**

## 1. 环境依赖

| 依赖 | 要求/说明 |
|---|---|
| Python | `>=3.12,<3.13`；实测 3.12.10 64-bit |
| 包管理 | 推荐 uv；实测 `uv 0.13.12`，使用 `uv.lock` 安装 44 个包 |
| 操作系统 | 本文命令为 Windows PowerShell 5；其他系统需改写路径和进程管理方式 |
| 数据库 | 本地 SQLite 文件，无需独立数据库服务 |
| 磁盘 | 代码和全新虚拟环境实测约 **76.3 MB**；全新迁移后 SQLite 约 **576 KB**，不含记录、备份和导出。实际占用随数据、WAL 和备份增长 |
| 内存/CPU | 未做正式资源基线，不编造最低配置；单用户小样本可本机运行，模型调用主要等待外部 API |
| 网络 | 仅真实模型/飞书需要访问对应外部服务；默认 Web、测试和 Fake Worker 不需要外网 |
| 时间 | 业务记录日按 UTC+8；服务器时区不替代该规则 |

## 2. 获取与安装

在项目根目录执行：

```powershell
$env:PYTHONUTF8='1'
uv sync --locked --group dev
```

生产式最小安装可研究 `uv sync --locked --no-dev`，但**该方式尚未单独做干净环境验证**。当前 lock 包含测试依赖，公开部署前应在目标平台重新解析并审核 SBOM。

应用不会自动读取 `.env`。推荐由进程管理器或本机安全环境注入变量；不要把真实密钥写进 `pyproject.toml`、README、PowerShell 历史中的明文参数或 Git。

## 3. 数据库初始化与迁移

### 3.1 路径约定

`MEMORY_AGENT_DATABASE_PATH` 只接受文件系统路径，不接受 `sqlite:///...` 或带凭证的数据库 URL。默认：

```text
data/memory-agent.sqlite3
```

Alembic 必须通过 `-x db_path=<同一路径>` 显式指定同一个文件：

```powershell
$env:APP_ENV='dev'
$db=(Join-Path (Get-Location) 'data\memory-agent.sqlite3')
$env:MEMORY_AGENT_DATABASE_PATH=$db
New-Item -ItemType Directory -Force -Path 'data' | Out-Null
.\.venv\Scripts\python.exe -m alembic -x "db_path=$db" upgrade head
.\.venv\Scripts\python.exe -m alembic -x "db_path=$db" current
```

预期 head：

```text
0018_call_settlement (head)
```

应用启动不会自动迁移。已有数据库升级前必须先备份，并确认磁盘空间、应用版本和回退方案。当前没有自动回滚旧版本应用的保证。

0017 新增外发审批两表及 grant 关联；0018 新增 ModelCall 的 output 预留、结算状态、结算时间和版本字段。SQLite 的 0017 需要重建被 `analysis_job` 引用的 `model_grant`，Alembic 迁移连接会在建连时临时关闭外键检查，并在迁移事务内执行 `PRAGMA foreign_key_check`（全库外键一致性检查）；发现违约即失败、不提交。应用 Web/Worker 的正常数据库连接仍为 `foreign_keys=ON`，不能把迁移连接参数当作运行时配置。

### 3.2 初始化 owner

```powershell
.\.venv\Scripts\python.exe -m app.cli hash-password
$env:MEMORY_AGENT_OWNER_ID='owner_local'
$env:MEMORY_AGENT_OWNER_PASSWORD_HASH='<Argon2 hash>'
.\.venv\Scripts\python.exe -m app.cli init-owner
Remove-Item Env:\MEMORY_AGENT_OWNER_PASSWORD_HASH
```

`init-owner --rotate-password` 会轮换密码并撤销已有会话。不要把密码哈希写入命令行参数或文档。

### 3.3 全新合成演示库

第一次验收建议使用独立的 `...-demo.sqlite3`，完整命令见 [README](../README.md)。`demo-init` 拒绝默认/真实数据库文件名；演示密码通过 `--password` 传入，可能进入命令历史，只能用于全新临时库，不得复用真实密码或用于正式环境。

## 4. 配置项

### 4.0 Worker 自动调度（v0.3 新增）

v0.3 在 Web lifespan 内新增轻量轮询器：`worker_autostart=true` 时，Web 启动后每 15 秒扫描 QUEUED job 并自动调用 SingleWorker.run_once()。不引入 Redis/Celery，与 CLI run-worker 通过租约 CAS 互斥。

| 变量 | 默认 | 说明 |
|---|---|---|
| `MEMORY_AGENT_WORKER_AUTOSTART` | false | dev/test 可显式开启；prod 默认关闭（防止多实例重复派发） |
| `MEMORY_AGENT_WORKER_POLL_INTERVAL_SECONDS` | 15 | 范围 5—300 |

### 4.1 Web 与认证

| 变量 | 默认 | 说明 |
|---|---|---|
| `APP_ENV` | dev | `dev/test/staging/prod`；test 强制 Fake 模型 |
| `MEMORY_AGENT_HOST` | 127.0.0.1 | CLI/部署参考；uvicorn 的 `--host` 需单独传 |
| `MEMORY_AGENT_PORT` | 8000 | 同上 |
| `MEMORY_AGENT_LOG_LEVEL` | INFO | 日志级别；日志不设计为保存正文/query |
| `MEMORY_AGENT_SESSION_SECRET` | dev/test 可随机 | staging/prod 必填且至少 32 字符 |
| `MEMORY_AGENT_SESSION_TTL_SECONDS` | 604800 | 绝对会话有效期，300—2592000 秒 |
| `MEMORY_AGENT_IDLE_LOCK_SECONDS` | 900 | 闲置锁，60—86400 秒；仅 GET/HEAD 续期 |
| `MEMORY_AGENT_COOKIE_SECURE` | 非生产 false；生产 true | staging/prod 显式 false 会拒绝启动 |
| `MEMORY_AGENT_LOGIN_MAX_FAILURES` | 5 | 3—20 |
| `MEMORY_AGENT_LOGIN_LOCK_SECONDS` | 900 | 60—86400，锁定状态存数据库 |
| `MEMORY_AGENT_RECORD_MAX_CHARS` | 20000 | 1—100000，不自动截断 |
| `MEMORY_AGENT_INBOX_PAGE_SIZE` | 50 | 1—100 |

Cookie 为 HttpOnly、SameSite=Lax、Path=/、无 Domain。SameSite 不能替代 CSRF 校验。安全响应头包括 CSP、X-Frame-Options=DENY、nosniff、no-referrer 和 Permissions-Policy；**尚未做完整公网安全扫描、HSTS 和 HTTPS 部署验收**。

### 4.2 备份与文件

| 变量/路径 | 说明 |
|---|---|
| `MEMORY_AGENT_BACKUP_SECONDARY_ROOT` | 可选第二备份目录；不得是 URL；不是云端或加密副本 |
| `backup/` | 默认主备份目录，含 SQLite 一致性副本和 JSON manifest |
| `data/deletion-log/deletions.jsonl` | 独立删除清单，恢复旧备份后必须重放 |
| `exports/` 或受控临时目录 | 导出 ZIP；下载 URL 15 分钟有效，需 owner 会话 |
| `logs/` | 如配置文件日志，应遵守 90 天保留策略；当前主要为 JSON 标准输出/路径访问日志 |

### 4.3 模型服务

当前环境映射：

- `dev` / `staging` / `prod`：`qwen3.8-flash`
- `test`：`fake-model`

| 变量 | 当前值/约束 |
|---|---|
| `MODEL_RUNTIME_MODE` | v0.3 默认 `fake`；`real` 仅允许 dev，test 强制 fake |
| `MODEL_NAME` | real 模式必填；Web/Worker 必须与审批和 grant 一致 |
| `MODEL_CALLS_ENABLED` | 默认 false；real 模式必须显式 true，但它只是技术开关，不是用户批次授权 |
| `MODEL_API_KEY` | 默认空；只从进程环境读取，不写入日志 |
| `MODEL_BASE_URL` | 必须 HTTPS；仅 `127.0.0.1/::1/localhost` 允许 HTTP；不得带账号密码、query 或 fragment |
| `MODEL_TIMEOUT_SECONDS` | 默认 90（v0.3 从 60 放宽，覆盖 phase9-heldout 3 案精确卡 60s 边界）；范围 1—120 |
| `MODEL_MAX_OUTPUT_TOKENS` | 默认 2000；属于 Q07 预算/请求配置，不是已验证的供应商实际总输出硬上限 |

#### 阿里云百炼 DashScope（OpenAI 兼容端点）

本项目真实网关 `BailianGateway` 使用阿里云百炼的 **OpenAI 兼容端点**。配置步骤：

1. **阿里云控制台**申请 API Key（会自动注入主机环境变量 `DASHSCOPE_API_KEY`）
2. **启动前**用 PowerShell 把主机环境变量映射到本项目期望的变量名（**不要写入 .env 文件**）：

```powershell
# 主机环境变量映射（每次开新终端都要重新执行）
$env:MODEL_API_KEY = $env:DASHSCOPE_API_KEY
$env:MODEL_BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
$env:MODEL_NAME = "qwen3.8-flash"      # 或 qwen3.7-plus 等百炼支持的模型名
$env:MODEL_RUNTIME_MODE = "real"
$env:MODEL_CALLS_ENABLED = "true"

# 验证配置（脱敏输出）
.\.venv\Scripts\python.exe -c "from app.config import Settings; s=Settings.from_env(); k=s.model_api_key.get_secret_value(); print(f'runtime={s.model_runtime_mode} calls={s.model_calls_enabled} model={s.model_name} key_len={len(k)} url={s.model_base_url}')"
```

3. **API Key 安全红线**：永远不要把真实 key 写入 `.env`、PowerShell 历史、文档或评测脚本输出。`BailianGateway` 构造函数会在启动时强制校验五个变量全部非空，缺失或不匹配直接拒绝发请求。

真实调用还要求数据库中的精确外发审批、provider/model、记录 ID/内容 hash、动作、期限、次数和预算匹配。STRICT 记录不会进入候选打包。`UNKNOWN_OUTCOME` 禁止盲目自动重试。审批和 policy 通过本地 CLI 显式创建；不要通过“取最新正式策略”绕过歧义。

v0.2 新增 0017 外发审批表与 grant 关联、0018 调用预留/结算字段，均为 additive migration（只新增表、列、索引和约束）。历史 call 为 `LEGACY`，不重算预算。代码回滚优先使用 `git revert` 并保留新表/列；旧代码可继续 INSERT（新结算列有默认值，预留 E 可为 NULL）。只有在备份、明确批准并确认没有新证据需要保留后，才可依次 `downgrade 0018 → 0017`。回滚代码不能撤回已发生的外部请求或费用。

**E06 真实试跑未通过**：3 次调用分别出现空候选/待审核、INVALID_OUTPUT 和 60 秒超时/UNKNOWN_OUTCOME；两次有 usage 的调用按公开价估算约 0.0172878 元，第三次费用未知。详见 [09-evaluation-report.md](09-evaluation-report.md)。

当前没有人民币实时计费闸门、供应商账单自动对账或周期累计费用硬限额；执行真实任务前必须人工设置保守调用量和费用上限。

### 4.4 飞书

| 变量 | 说明 |
|---|---|
| `MEMORY_AGENT_FEISHU_ENABLED` | 默认 false；只有显式运行 `run-feishu` 才连接 |
| `MEMORY_AGENT_FEISHU_APP_ID` / `APP_SECRET` | 专用测试应用凭证，不得写入文档或源码 |
| `MEMORY_AGENT_FEISHU_ALLOWED_OPEN_ID` | 唯一允许发送者 |
| `MEMORY_AGENT_FEISHU_ALLOWED_CHAT_ID` | 唯一允许私聊会话 |
| `MEMORY_AGENT_FEISHU_WORKSPACE_BASE_URL` | 默认 `http://127.0.0.1:8000`；不能带凭证/query/fragment |
| `MEMORY_AGENT_FEISHU_REPLY_ENABLED` | 默认 true；false 只关闭回复，不影响保存 |

只接受白名单用户在白名单 p2p 私聊中的文字消息。群聊、其他用户、机器人自身和非文字消息不保存。不要同时运行多个长连接实例；真实断线重连、权限撤销、重复事件和手机链接仍未完整验收。

## 5. 启动与进程

### 5.1 Web

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory `
  --host 127.0.0.1 --port 8000
```

### 5.2 Worker

```powershell
# 一次领取；Fake 仅限开发/测试
.\.venv\Scripts\python.exe -m app.cli run-worker --once --fake

# 持续循环；无系统服务守护和多实例保证
.\.venv\Scripts\python.exe -m app.cli run-worker --loop
```

只有 `MODEL_RUNTIME_MODE=real`（dev）且模型开关开启时，不带 `--fake` 的 Worker 才使用真实 Bailian；默认 fake 会拒绝非显式 fake 的 Worker，避免 Web 与 Worker 身份不一致。生产环境禁止 `--fake`，且 real 模式不允许 staging/prod。真实冒烟的隔离命令见 [USER-GUIDE.md](USER-GUIDE.md)。

### 5.3 飞书

```powershell
.\.venv\Scripts\python.exe -m app.cli run-feishu
```

三个进程必须使用同一个数据库路径和一致配置。当前没有经过验证的 systemd、Windows 服务、Supervisor、Docker Compose 或 Kubernetes 清单。

### 5.4 健康检查

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health/live' -UseBasicParsing
```

只返回 `{"status":"ok"}`。它**不检查**数据库迁移、owner、模型、飞书、磁盘空间或备份状态。

## 6. 备份、恢复与删除

### 6.1 手动备份与保留

```powershell
.\.venv\Scripts\python.exe -m app.cli backup-now --reason DAILY
.\.venv\Scripts\python.exe -m app.cli backup-retention
```

- SQLite 在线一致性副本 + SHA-256/manifest；
- 默认保留 7 天，只清理元数据有效、校验通过且过期的本系统备份；
- 损坏、无元数据或路径异常的文件保留并报错；
- 配置第二位置后会复制并核对数据库与 manifest；
- **没有安装每日计划任务或应用内调度**，需外部计划或手动执行；
- 备份未加密，同机第二块盘不是异地容灾。

### 6.2 隔离恢复

```powershell
.\.venv\Scripts\python.exe -m app.cli restore-isolated `
  --manifest "backup/<backup-id>.json" `
  --isolation-dir "backup/restore-drill" `
  --deletion-manifest "data/deletion-log/deletions.jsonl"
```

恢复会校验 hash、大小、SQLite integrity、外键和迁移 head，复制到隔离目录并重放删除清单。当前代码只接受 `0018_call_settlement` 的备份清单；旧 `0016` 备份仍按历史版本校验，不会自动升级或冒充新备份。报告中的 `production_switched=false` 表示**没有切换生产**。

### 6.3 删除注意事项

高影响 DAY/ALL 删除前自动创建并验证备份；主备份或第二副本失败会阻断删除。删除不保证擦除 WAL、SQLite 空闲页、旧备份、导出 ZIP、飞书或模型供应商副本。

### 6.4 v0.2 升级与回滚预案（仅在获批后执行）

**当前只是预案，未对正式/真实个人库执行，也不是生产发布批准。** real 模型仍仅限 dev；下列“发布验证”首先指获批的隔离 demo、目标库副本或本机验收环境。

#### A. 升级前

1. 由负责人批准目标数据库、停机/写入窗口和升级范围；核对 `alembic current`，不要凭默认路径猜测目标库。
2. 停止 Worker，暂停 Web 写入并保留现有数据库、WAL、日志和任务证据。使用现有 `backup-now` 创建升级前一致性备份，核对 manifest、SHA-256、SQLite integrity 和必要的第二副本；再做一次隔离恢复验证。未验证的备份不能作为回滚保障。
3. 确认磁盘空间足以容纳 0017 重建 `model_grant` 所需的临时表/复制开销。记录当前 head、应用提交和配置版本；不要在升级中同时改 Prompt、模型参数或业务功能。
4. 先在目标库的隔离副本执行 0016→0018、`alembic current`、`alembic check`、外键检查和关键旧任务只读核对。真实个人数据不因此自动获得外发批准。
5. 先固定 v0.2 源码提交/发布工件，并确认 `app/exports/` 等运行必需模块完整进入工件。2026-12-17 已将忽略规则收紧为根 `/exports/` 并放行 `/app/exports/**`（未提交）；旧 `b8271c1` Git 树仍缺少该目录，不能直接作为完整回滚包，也不得从未知来源补拷代码。白名单 r3 候选工件已验证 **437 文件 hash、0 错误，原始目录无额外/缺失文件；独立副本 Prompt/评估器/卫生/迁移/旧任务/备份专项 94 passed、1 skipped**，但不是 release commit，也未验证 Git clean clone。

#### B. 升级后验证

1. 执行 `alembic upgrade head`，确认实际版本为 `0018_call_settlement`、`alembic check` 无新增漂移；若迁移 `foreign_key_check` 失败，事务应失败且不得继续开放写入。
2. 用同一数据库路径和一致配置启动 Web/Worker。`/health/live` 只证明进程存活，还需检查登录、授权预览、任务详情、预算技术详情和审核入口。
3. 在独立合成 demo 上完成一次经批准的 WEB-SMOKE-01，核对真实 provider/model、调用次数、usage、预留/实际结算、任务状态和候选仍需人工确认；失败按原错误类别保留，不自动重试或换模型。
4. 核对旧 `LEGACY` ModelCall 未被重算、旧任务没有被无条件重放、历史候选/正文数量与升级前清单一致。具体数量核对只读取必要元数据，不在报告中导出私人正文。
5. 观察 SQLite busy、锁、磁盘、Worker 租约和预算异常；确认无误后才由负责人决定恢复写入。真实 RPO/RTO、备份窗口和性能仍需实测，不能从健康检查推断。

#### C. 回退与恢复

1. **立即止血**：停止 Worker，暂停 Web 新写入和新的外部调用；保留数据库、WAL、model_call/run、日志和评估证据。不要删除失败 run 或直接清空任务表。
2. **代码回退**：待 v0.2 release commit 经批准创建后，才可使用 `git revert <release-commit>` 或重新部署已验证的旧发布工件。当前 v0.2 尚未提交，不存在已验证的 release revert 点；不得用强制 reset 丢弃未提交工作。
3. **保留新表/列**：优先保留 0017/0018 schema，避免在未备份的库上直接 downgrade。**旧应用代码 + 0018 schema 的完整组合尚未作为发布配置回归**，因此必须先在隔离副本验证；不能承诺无缝回滚。
4. **数据库恢复**：若迁移或新版本已破坏数据一致性，保持停止写入。只有在明确批准后，才使用升级前已验证备份恢复到隔离目录，重放独立删除清单、校验 head/外键，再决定是否切换。不得用未验证备份覆盖现有库，也不得忽略升级后新产生的数据/证据可能随恢复丢失。
5. **不可逆项**：已发送给供应商的合成内容、可能已在远端完成的请求和已产生费用不能通过 revert、downgrade 或备份恢复撤回；只能停止后续调用、保存 request/usage 证据并核对供应商账单。
6. 回退后保留失败迁移、JUnit/run、哈希和操作时间线，按实际结果更新事故记录；不得把“已回退”写成“未发生外发或费用”。

## 7. 生产上线前必须补齐

1. 在目标操作系统和干净环境重新执行安装、迁移、全量测试和恢复演练；
2. 制定并验证 HTTPS、域名、可信访问、防火墙、反向代理、HSTS 和请求体限制；
3. 用系统服务守护 Web/Worker/飞书进程，验证崩溃重启、单实例和日志轮转；
4. 生成至少 32 字符随机会话密钥，通过安全密钥管理注入；验证 Secure Cookie 和生产配置；
5. 明确数据库/备份/导出加密、磁盘加密、操作系统账户保护和密钥托管；
6. 完成真实飞书 E01、模型 E06/E09、E10 数据迁移和 E04 恢复验收；
7. 配置经批准的备份计划、异地副本、删除清单保护和定期恢复演练；
8. 做目标数据规模的并发、磁盘、延迟和备份窗口测试；
9. 生成 SBOM 并复核许可证，确认 PDF/截图/素材/代码来源与公开授权；
10. 完成发布前隐私扫描和负责人审核，不把 `.env`、数据库、ZIP、备份、日志或内部过程文档直接公开。

## 8. 故障排查

| 现象/错误 | 优先检查 | 处理边界 |
|---|---|---|
| 启动提示数据库/表不存在 | 是否执行 `upgrade head`；Alembic `-x db_path` 与 Web 是否同一路径 | 不要让应用“自动建表”掩盖迁移遗漏；先备份再迁移 |
| `SESSION_SECRET_INVALID` | staging/prod 是否设置至少 32 字符 | 生成新的随机秘密；更换后旧登录前表单/会话可能失效 |
| `invalid cookie_secure` / prod 拒绝启动 | 是否在 prod 设置 `MEMORY_AGENT_COOKIE_SECURE=false` | 生产启用 HTTPS 和 Secure Cookie，不要绕过校验 |
| 登录页只显示初始化说明 | 数据库是否已 `init-owner` | 用 CLI 初始化；系统没有公开注册 |
| 登录失败被锁定 | 连续失败次数、数据库中的锁定截止时间 | 等待锁定结束或由负责人按安全流程处理；不要删除审计/数据库 |
| CSRF 403 | 会话 Cookie、CSRF token、Session Secret、反向代理域名/HTTPS 是否一致 | 不要关闭 CSRF；检查代理是否正确传递 Host/HTTPS |
| 闲置后频繁解锁 | 默认 900 秒；只有 GET/HEAD 续期，POST 不续期 | 按风险调整 `MEMORY_AGENT_IDLE_LOCK_SECONDS`，不要为方便直接设极大值 |
| 模型请求前失败 | `MODEL_CALLS_ENABLED`、API key、base URL、授权 provider/model、有效期和预算 | 开关不是外发批准；不要把密钥打印到日志或命令行 |
| 模型 `INVALID_OUTPUT` | 保存的原始返回、finish_reason、schema、额外字段、截断和 Prompt 版本 | 当前历史失败缺正文，不能猜根因；不得放宽 schema 或删除测试掩盖 |
| 模型超时/`UNKNOWN_OUTCOME` | 60 秒请求、供应商状态、是否已产生 usage | 禁止盲目自动重试；先核对任务、原文和供应商账单/请求状态 |
| 候选无法确认 | 原文是否变化、content_hash/证据偏移、未解决项和状态迁移 | 重新生成或人工修正，不要绕过版本校验 |
| Worker 不领取任务 | 是否启动 Worker、数据库是否一致、任务/授权状态、租约和预算 | 不要同时启动多实例或删除任务来“修复” |
| 飞书完全无响应 | 是否显式运行 `run-feishu`、凭证/白名单/私聊/p2p/事件权限、是否多实例 | 真实 E01 未完整验收；检查平台侧事件与本机进程，不回显正文到日志 |
| 手机打不开工作台链接 | `127.0.0.1` 指向手机自身；电脑防火墙/局域网/HTTPS/Host | 不要为了访问直接把服务暴露公网；先做可信网络与访问控制方案 |
| 备份失败 | 磁盘空间、路径权限、manifest、SQLite 完整性、第二副本一致性 | 高影响删除会被阻断；不要删除损坏备份或跳过校验 |
| 恢复后已删内容出现 | 是否重放独立删除清单、是否使用旧备份 | 按隔离恢复流程重放；未验证前不要覆盖当前生产库 |
| 磁盘空间快速下降 | SQLite/WAL、备份、导出、测试临时库和日志 | 先盘点再按保留策略处理；不要递归删除不认识的文件或备份 |

## 9. 资源与成本估算

### 9.1 已实测资源

- 干净 uv 虚拟环境：约 **76.3 MB**（含测试依赖，不等于生产最小镜像）；
- 全新迁移数据库：约 **576 KB**，33 张表；
- 安装依赖：44 个包；首次准备/安装约 77 秒（受网络、缓存和跨盘复制影响，不作为 SLA）；
- 2026-12-15 全量 pytest 约 **180 秒**，测试会创建/销毁多个临时 SQLite 库，磁盘峰值另计。

### 9.2 成本构成

| 项目 | 当前状态与估算方法 |
|---|---|
| 本机运行 | 无软件许可费；承担电费、磁盘和本机维护成本，未实测功耗 |
| 云服务器 | **未选型、未报价、未部署**；按目标 CPU/内存/磁盘/带宽向云厂商询价，不能编造月费 |
| SQLite 备份 | 成本约为数据库与保留副本大小之和；7 天主副本 + 可选第二位置，WAL/导出另计 |
| 模型 API | 按实际 input/output tokens、缓存/思考 tokens、调用次数和供应商账单计算；失败和 UNKNOWN 也可能计费 |
| 飞书 | 以企业当前版本、机器人权限和平台政策为准；未核实是否产生费用 |
| 域名/HTTPS/异地备份 | 未采购、未验证；按实际域名、证书、对象存储和网络报价 |
| 人工成本 | 审核候选、处理失败、备份巡检和安全维护是主要长期成本之一；尚无计时对照数据 |

模型单任务成本公式：

```text
费用 = Σ(实际 input tokens × 输入单价 + 实际 output/思考 tokens × 输出单价) / 1,000,000
```

单价必须记录**核对日期、地域、币种、模型 ID 和是否含缓存/思考 token**。历史公开价估算不是账单，当前也没有真实用户规模可推算月度成本。

## 10. 干净环境复现记录（2026-12-15）

- 目录：`data/phase10-cleanroom/`（被 `data/` 忽略，不属于公开源码）；
- 使用全新 `venv`，`UV_PROJECT_ENVIRONMENT` 指向该目录，`uv sync --locked --group dev`；
- 首次后台安装未完成且未取得错误日志，停止后以前台命令重试成功；**不把首次尝试记为成功**；
- 安装 44 包，FastAPI 0.162.7、SQLAlchemy 2.0.59、Pydantic 2.14.4、pytest 9.2.0，与基线一致；
- 当时全新 `fresh.sqlite3` 迁移至 `0016_knowledge_input_hash`，33 表；这是历史记录，不代表 v0.2 的 0018 结构；
- `127.0.0.1:8899` 启动成功，`/health/live` 返回 ok，`/login` 200 且显示初始化提示，CSP 与 X-Request-ID 存在；
- 核心测试 **44 passed in 28.38s**；完整干净环境结果见 [10-test-report.md](10-test-report.md)；
- 未使用真实模型、飞书、正式数据库或现有 `.venv` 中的包作为运行环境（uv 全局缓存可能复用下载包，因此不是“空网络/空缓存”验证）。

## 11. R3 部署/升级注意事项（2026-12-22）

- **数据库迁移**：部署前先按现有备份流程生成一致性备份，再执行 `alembic upgrade head` 升至 `0024_r3_ia_foundation`。迁移会回填 `source_record.memory_category`（旧 MEMORY 默认 DAILY_NOTE）、按批准映射把旧知识四类改为三类、创建 `person` 档案列和 `knowledge_tag_preset`。降级为近似（COPYWRITING 回退 QUOTE），精确回滚需依赖迁移前备份快照；不要在生产库直接试验 downgrade。
- **环境变量**：`MEMORY_AGENT_IDLE_LOCK_SECONDS` 默认已由 900 改为 10800（3 小时），可在 300—86400 内覆盖；部署时确认是否显式写了旧值 900。
- **路由与下载**：五板块新路由生效；旧 GET `/inbox`、`/calendar`、`/search`、`/styles`、`/knowledge`、`/people`、`/biography`、`/settings*` 需登录后 303 到新页；`/knowledge/backfill` 已移除返回 404。导出下载改为 `POST /exports/{id}/download` + CSRF，旧 GET 返回 405，外部脚本需同步调整。
- **备份/导出**：导出 schema 为 `memory-export-v2`，ZIP 新增 `persons/` 目录可能包含人物手机号等资料，按敏感文件保管。
- **本地 `.env` 注意**：若 `.env` 启用了飞书，测试中依赖清空环境变量的 CLI 用例可能尝试连接；跑测试前请用隔离环境或临时禁用 `.env` 中的飞书开关（本轮未修改用户 `.env`）。
- **Prompt 注册表**：经负责人批准，**v5 为 active**，v4 与 v3 为 deprecated（保留用于回滚）。v5 真实配对复评类型/origin/来源 100%、新边界 42/42、CRITICAL=0，但旧 K06 tags_any 0/3 词表差异已记录并接受；不得把规则断言通过表述为人工语义验收通过。回滚到 v4 仅改 registry 指针即可（同为 schema v2）；回滚到 v3 仍需同时确认旧枚举/workflow/schema 与迁移快照兼容，不能只改指针。

## 12. R3 发布验证与回滚步骤（2026-12-22，仅预案，未执行发布）

> **状态：当前 R3 候选交付结论为不可发布（NO-GO）**；本轮未获 commit/push/tag/部署授权，也未做任何生产环境变更。以下仅在负责人明确批准发布并关闭 QA/评测门禁后执行；容量/阈值仍以批准的 Q11 为准。

### 12.1 发布前验证清单

1. **授权与工件**：确认发布负责人、目标环境、数据库路径、备份目录、回滚窗口；固定源码提交/构建工件（不得用“工作区当前文件”含糊发布）；确认 `pyproject.toml` 版本号/ tag 策略；保留历史版本记录。
2. **迁移前备份与旧库检查**：按现有备份流程生成一致性备份并验证可读；先检查当前库实际 Alembic revision 与是否存在 `_alembic_tmp_person` 等残留（本机开发库实际停在 0020 且复制升级失败）；有旧残留时先在备份副本修复/恢复，不在原库直接试 `upgrade`。
3. **升级演练（副本）**：在副本执行 `alembic upgrade head` 到 `0024_r3_ia_foundation`，核对：`source_record.memory_category` 回填且为空被 CHECK 拒绝、旧知识四类映射正确、`person` 档案列存在、`knowledge_tag_preset` 种子存在、无活动 `KNOWLEDGE_ORGANIZE` 任务阻塞升级；执行 `alembic check` 应无待生成迁移。如需验证 `downgrade 0023` 只在副本进行并记录近似限制（`COPYWRITING→QUOTE`）。
4. **配置检查**：确认 `MEMORY_AGENT_IDLE_LOCK_SECONDS` 是否显式沿用旧值 900；确认 `MEMORY_AGENT_EXPLICIT_REAL_CALLS` 默认关闭、模型密钥只经进程环境注入；确认 `.env`/数据/备份/导出不在公开或打包范围；确认 Prompt active 决策（v4 保留或回退 v3）已由负责人书面确认。
5. **回归与冒烟**：在隔离环境运行全量测试并复验 2 条 Feishu CLI 用例；“记录/整理/人生/展示/管理”五板块页面走查与移动窄屏冒烟；检查旧 GET 路由 303、`/knowledge/backfill` 404、导出下载旧 GET 405 且 POST+CSRF 成功、隐私 reveal 每次验密、敏感响应 `Cache-Control: no-store`。
6. **发布后验证**：启动应用与 Worker，检查 `/health/live` 与日志无异常；登录后逐板块抽样验证读写与权限；抽检导出 ZIP `persons/` 含敏感资料需妥善保管；核对审计中 Prompt id/version/sha256；记录实际数据量、耗时与异常；若任何核心验证失败立即进入回滚。

### 12.2 回滚步骤与触发条件

- **触发条件**：升级失败或迁移数据异常；健康检查/登录/关键页面不可用；权限、私密或数据一致性缺陷；负责人决定不接受 v4 K04/K06 风险；发布后发现严重缺陷。
- **操作顺序**：
  1. 停止应用与 Worker（避免继续写入），保存日志、当前工件 ID 和备份信息；
  2. 优先用**迁移前备份快照**恢复数据库（精确回滚知识枚举与结构；恢复前校验备份和当前库路径）；
  3. 将代码回退到发布前基线（R3 基线 commit `8998a43` / 技术方案中 `v0.5-pre-r3` 基线，以实际存在的 git ref 为准）；如仅需临时止血，保持服务不可用比半回滚安全；
  4. 数据迁移 `downgrade 0023_r2_d_biography` 仅在无可用备份且经负责人批准时作为近似方案（`COPYWRITING→QUOTE`，旧 `EXTERNAL_EXPERIENCE` 区分不可恢复），不可作为首选；
  5. Prompt/注册表：不可在 R3 代码/新枚举数据上单独把 v4 指针切回 v3 作为完整回滚；须与代码、schema、数据库备份/降级协同；
  6. 将升级后生成的 `memory-export-v2` ZIP、备份和日志按敏感数据隔离保存，不公开、不混入旧版本数据；
  7. 回滚后复验 `/health/live`、登录与数据抽样，记录事件、根因、纠正措施并更新 [progress.md](progress.md) 与 [decision-log.md](decision-log.md)。
- **当前状态**：上述发布验证与回滚步骤均未实际执行；无生产/上线数据，**实际用户价值标记为待验证**。
