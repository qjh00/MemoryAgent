# T03：单用户身份、会话允许列表与 Web 外壳 SpecDD

- 版本：v1.0（按负责人批准的 T03 方案形成）
- 日期：2026-12-13
- 状态：**负责人已于 2026-12-13 验收通过（仅 Web 范围；飞书允许列表仍属 T05）**
- 对应需求：SEC-001、SEC-002、SEC-003、ACC-001（Web 部分）、ACC-002、NFR-005；支撑 SEC-005、OPS-003
- 批准方案：T03-identity-web-shell_plan.md（原本地路径 `../../.trae/documents/T03-identity-web-shell_plan.md` 未随公开发布副本提供）

## 1. 范围

交付唯一 Web owner 的初始化、Argon2id 密码校验、服务端会话、7 天绝对过期、注销撤销、登录前/登录后 CSRF、全局登录失败锁定、基础 Web 导航与占位页。

不包含飞书允许列表、注册/找回密码、多用户、修改密码 UI、应用锁、HTTPS/CSP/E09、真实记忆业务、Worker、导出、删除、备份和模型调用。

## 2. 配置与初始化契约

| 项目 | 契约 |
|---|---|
| owner ID | CLI 读取 `MEMORY_AGENT_OWNER_ID`，默认 `owner_local`；仅允许 1—36 位字母数字 `_.:-` |
| 密码哈希 | CLI 从 `MEMORY_AGENT_OWNER_PASSWORD_HASH` 读取 Argon2 编码哈希；不进入 `Settings`、命令行参数、日志或审计 |
| 密码生成 | `python -m app.cli hash-password` 交互式输入两次，至少 12、最多 1024 字符；不回显，不写文件 |
| 初始化 | `python -m app.cli init-owner`；必须先迁移；无绑定时创建唯一 owner 和凭证；同 owner 默认不覆盖；其他 owner 拒绝 |
| 轮换 | 仅显式 `--rotate-password` 覆盖同 owner 凭证并撤销其全部会话；不提供 HTTP 轮换入口 |
| 会话时长 | `MEMORY_AGENT_SESSION_TTL_SECONDS` 默认 604800，范围 300—2592000；绝对过期，访问不续期 |
| Cookie Secure | `MEMORY_AGENT_COOKIE_SECURE` 可显式 true/false；默认 dev/test=false、staging/prod=true；生产显式 false 拒绝启动 |
| 登录限速 | 默认连续 5 次失败锁定 900 秒；阈值 3—20，锁定 60—86400 秒；成功清零；数据库持久化、全局生效、不保存 IP |

`SESSION_SECRET` 在 staging/prod 至少 32 字符；用于登录前 CSRF Cookie 的 HMAC。dev/test 未提供时由应用工厂生成进程内随机密钥。

## 3. 数据契约 `0002_identity_security`

1. `owner_binding`：单行 `id=1`，`owner_id` 唯一非空外键，RESTRICT；
2. `owner_credential`：`owner_id` 主键兼外键，Argon2 `password_hash` 非空，`updated_at`；
3. `auth_session`：UUID 主键、owner 外键、唯一 `token_hash`、`csrf_token_hash`、创建/过期/撤销/最后活动时间；过期晚于创建；
4. `login_attempt_state`：单行 `id=1`、非负连续失败数、可空锁定截止时间、更新时间；
5. `0001` 不原地修改；所有时间为 UTC，owner 外键 RESTRICT。

数据库只保存随机会话 token 和 CSRF token 的 SHA-256 哈希，不保存其原文。

## 4. HTTP 行为

### 4.1 公开路由

- `GET /health/live`：保持 `{"status":"ok"}`，无需登录；
- `GET /login`：未初始化显示初始化说明；已初始化显示表单；已登录跳转 `/`；
- `POST /login`：校验登录前 CSRF、锁定状态、owner 密码；成功创建新会话并 303 跳转安全 next；
- `/static/*`：仅公开 CSS 等静态资源，不含用户数据。

### 4.2 受保护页面

`GET /`、`/inbox`、`/calendar`、`/knowledge`、`/settings` 需有效会话、ACTIVE owner 且与唯一绑定一致。

未登录页面请求 303 到 `/login?next=...`；已存在且受保护的 `/api/auth/check` 未认证返回统一 401 JSON（本轮无业务 API）。未知 `/api/**` 不改变 T01 的 404 JSON 契约。

`POST /logout` 需有效会话 CSRF；成功撤销当前会话、清 Cookie并 303 到 `/login`。

### 4.3 Cookie

`memory_session`：HttpOnly、SameSite=Lax、Path=/、Max-Age=会话 TTL、不设置 Domain；Secure 按配置。  
`memory_login_csrf`：短期、HttpOnly、SameSite=Lax、同 Secure 规则；登录成功/失败后按流程轮换或清除。

### 4.4 状态码

- 未认证页面：303；未认证的已存在受保护 API `/api/auth/check`：401；未知 `/api/**`：404；
- 已认证但 owner 失效/绑定不一致：403 或清除会话后跳转登录，不得显示业务数据；
- CSRF 失败：403；
- 第 1—4 次错误密码：401；第 5 次失败：401 并开始锁定；锁定期后续请求（包括正确密码）：429；
- 登录成功、注销：303；
- 未知 `/api/**`：保持 T01 统一 JSON 404；未知浏览器路径：安全 HTML 404；
- 未处理异常：API 保持安全 JSON 500，HTML 不暴露堆栈、内部路径或秘密。

### 4.5 站内 next

只允许单个 `/` 开头、非 `//`、无反斜杠、无控制字符的站内路径；拒绝 scheme/host 形式。非法值回退 `/`，不得跳转到外部站点。

## 5. 安全与审计规则

1. 不开放注册；未初始化不创建公开 owner 表单；
2. 密码校验使用 Argon2id；无 owner 时执行虚拟哈希校验，避免明显跳过；
3. 登录成功必须生成全新随机会话 token，不接受预置会话；
4. 每次受保护请求校验 token 哈希、撤销时间、过期时间、owner 状态和绑定；不延长过期时间；
5. 登录前 CSRF 使用 HMAC 签名 Cookie 与表单值比较；会话 CSRF 使用随机 token 与当前会话哈希比较；
6. 所有已认证 POST 必须校验 CSRF；GET 不要求；SameSite 不是替代品；
7. 登录失败计数和锁定存数据库，重启不丢失；测试注入时钟，不真实等待；
8. 审计仅使用 T02 白名单元数据：`LOGIN_SUCCEEDED`、`LOGIN_FAILED`、`LOGIN_LOCKED`、`LOGOUT_SUCCEEDED`、`SESSION_EXPIRED`、`PASSWORD_ROTATED` 等；
9. 审计、日志和错误不得包含密码、密码哈希、会话/CSRF 原文、Cookie、表单正文、next query 或异常秘密；
10. 不记录 IP；`last_seen_at` 不用于滑动续期；
11. 测试仅使用虚拟密码、合成 owner 和工作区临时数据库，不初始化真实账号。

## 6. 验收与 TDD 映射

| 编号 | Given-When-Then |
|---|---|
| T03-AC-01 | 空库升级到 0002；重复初始化不建第二 owner；跨 owner 绑定被数据库拒绝；0001 可升级到 0002 |
| T03-AC-02 | 哈希/校验正确；错误密码、非法哈希、过短密码被拒绝；CLI 参数不含密码；输出不泄露哈希到审计/日志 |
| T03-AC-03 | 未初始化仅显示说明；初始化后错误密码返回统一失败，不开放注册 |
| T03-AC-04 | 登录成功设置正确 Cookie；数据库只存哈希；过期为 7 天；后续访问不延长 |
| T03-AC-05 | 注销/伪造/过期/撤销会话均拒绝；旧 Cookie 清除或跳转；会话固定不可用 |
| T03-AC-06 | 登录和已认证 POST 的 CSRF 缺失/错误/跨会话复用均 403，且不执行密码校验或退出等状态变更 |
| T03-AC-07 | 5 次失败触发锁定，第 6 次正确密码仍 429；时钟前进后可重试；成功清零；重启应用锁定仍有效 |
| T03-AC-08 | 受保护页面跳登录；合法 next 登录后返回；外部/协议相对/反斜杠/控制字符 next 不造成开放重定向 |
| T03-AC-09 | 禁用 owner、绑定不一致、会话 owner 不匹配均拒绝；不同 owner 不可互用会话 |
| T03-AC-10 | 健康检查公开；API 401/404/500 JSON 契约保持；浏览器错误页安全 |
| T03-AC-11 | 登录与各占位页可渲染；四个移动导航、知识库入口、退出表单、焦点/跳过链接和无 CDN；隐私能力标为未提供 |
| T03-AC-12 | T01/T02/T03 全量无失败/跳过；锁文件、隔离环境、迁移、诊断及浏览器验证（如执行）有真实证据 |

## 7. 异常处理

- 数据库未迁移：启动不因健康检查崩溃；访问认证页面时记录安全异常并显示通用“服务暂不可用”，不泄露 SQL/路径；
- 未初始化时提交登录：CSRF 通过后返回 409 初始化说明，不执行密码校验、不累计失败次数、不创建会话；
- 数据库不可用：不得误判为未初始化而开放注册；
- 非法 Cookie/CSRF：按未认证或 403 处理，不回显 token；
- 登录表单缺失字段：按失败/422 安全响应，不记录字段值；
- owner 已禁用：拒绝认证并撤销/清除当前会话；
- 锁定截止时间已过：允许重新尝试，成功清零，失败开始新一轮计数。

## 8. 完成定义

实现前红灯、最终真实结果、失败分析、文件清单、遗留和负责人验收状态记录于第 9 节。未通过安全测试不得宣称完成；未做真实浏览器验证必须明确标注。

## 9. 实施与验证记录

记录日期：2026-12-13。以下均为本地实际执行结果；未执行真实 owner 初始化、未读取真实隐私数据、未调用模型或飞书。

### 9.1 TDD 与失败分析

- 配置测试先出现 **8 failed、17 passed**，实现后配置相关测试通过；身份服务与 CLI 首轮 **2 failed、7 passed**，分别是初始化异常类型与三元组解包契约不一致，已明确异常继承 `ValueError` 并修正测试解包。
- Web 首轮失败包含测试辅助正则要求的隐藏字段属性顺序不一致、`next` 编码断言、未登录/已登录测试状态及 API 路径契约歧义。没有删除“无注册、CSRF、开放重定向、401/404”断言；无注册检查改为确认不存在 `/register` 表单或链接，`next` 保持百分号编码。
- 第二轮 **35 passed、7 failed**。真实实现缺口包括：注销未同时核对 CSRF Cookie、禁用 owner 后撤销记录随回滚丢失、占位页缺少明确未接入提示、锁定提示不含“稍后”；均已修复。其余为测试构造/预期问题：登录后未清会话便循环测试外部 next、预置 Cookie 作用域不真实、限速用例把“第 5 次错误密码”写成正确密码、测试期望锁定文案不一致。修正后身份定向测试 **42 passed**。
- 追加“未初始化提交不得计数”和“浏览器 500 安全 HTML”两项边界测试，先得到 **2 failed**；实现未初始化 409 分支与 HTML 500 后 **2 passed**。
- 迁移测试更新为分别验证 `0001_initial` 基础表、`0001 → 0002_identity` 身份表、重复升级及 downgrade base；配置与迁移定向结果 **29 passed**。

### 9.2 最终自动化与迁移证据

| 命令/检查 | 真实结果 |
|---|---|
| `python -m compileall -q app migrations tests` | 通过，无语法错误 |
| `.venv\Scripts\python.exe -m pytest -q` | **130 passed，0 failed，0 skipped**；仅 FastAPI/Starlette 依赖自身 2 条弃用警告 |
| `uv lock --check` | 通过；Resolved 37 packages |
| `uv sync --locked --group dev` | 通过；Checked 36 packages |
| `uv run --isolated --locked --group dev python -m pytest -q` | **130 passed，0 failed，0 skipped**，2 条依赖弃用警告 |
| 临时库 `alembic upgrade head` / `current` | `0002_identity (head)` |
| `alembic check` | `No new upgrade operations detected.` |
| CLI 非法 Argon2 哈希占位值 | 退出码 2，仅输出 `OWNER_INIT_FAILED: ValueError: invalid Argon2 password hash`，未回显敏感占位值；该失败是预期负向验证 |

自动化覆盖了错误密码、Argon2 校验、owner 单行绑定、跨 owner 拒绝、会话 token/CSRF 仅存 SHA-256 哈希、7 天绝对过期、注销/伪造/固定会话、禁用 owner、登录与注销 CSRF、5 次失败锁定/到期/重启持久化、安全 next、API JSON 401/404/500、浏览器 HTML 404/500、审计与日志隐私、移动导航及无 CDN。

### 9.3 真实浏览器验证

使用本机 `127.0.0.1:8765`、独立临时 SQLite 库和仅用于验证的合成 owner/虚拟密码，在 Chromium 浏览器实际操作：

1. 未初始化登录页显示 CLI 说明、无密码输入框、CSS 已加载、跳过链接存在；578px 视口无横向溢出。
2. `/inbox?sensitive_query=1` 未登录跳转到 `/login?next=%2Finbox`，未保留敏感 query。
3. 未知浏览器路径返回安全 HTML 404，不显示敏感路径或 Traceback。
4. 通过真实表单登录后进入 `/`，显示“业务功能尚未接入”、四项移动导航和退出表单，无横向溢出。
5. `/settings` 明确显示应用锁、数据库静态加密、通知内容隐藏未提供，知识库入口存在。
6. 点击退出后回到 `/login`，会话 Cookie 被清除；再次访问 `/settings` 被重新带到登录页。

未覆盖 Safari、Firefox、真实手机、屏幕阅读器完整走查和 HTTPS 部署场景。浏览器环境附加的 `/@vite/client` 请求返回 404，与本项目功能无关；项目模板未引用该资源或外部 CDN。临时服务已停止，临时数据库及 WAL/SHM 文件已清理。

### 9.4 遗留与边界

- 未创建真实 owner，也未迁移默认真实数据库；负责人实际使用前需按 README 显式迁移并初始化。
- 未实现飞书允许列表，因此 **ACC-001 只能标记 Web 部分完成，不能整体宣称完成**；飞书部分留给 T05。
- 未实现密码修改 UI、找回密码、多用户、应用锁、静态加密、通知隐藏、HTTPS/CSP/E09、会话清理后台任务和分布式/IP 风控。
- `last_seen_at` 仅为后续审计保留，当前不更新、不用于续期；过期会话记录暂不自动清理。
- 登录锁定为当前 SQLite 单库的连续失败计数与截止时间；未做并发登录竞争实验，不能外推为多实例安全限流。
- 当前仅完成开发自测与浏览器基本兼容性检查，最终验收由负责人确认；未确认前不进入 T04。
