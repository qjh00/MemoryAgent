# T07 PromptRegistry、模型网关与结构化输出契约 SpecDD

- 日期：2026-12-13
- 状态：**规格已按负责人批准的实施方案建立；实现与验证待完成**
- 实施方案：T07-prompt-model-gateway_plan.md（原本地路径 `../../.trae/documents/T07-prompt-model-gateway_plan.md` 未随公开发布副本提供）
- 需求：SEC-002、SEC-003、SEC-004、OPS-001、OPS-003、NFR-005；支撑 FACT-004、STY、KNW
- 上游约束：AGENTS.md 第八节；架构 6.1—6.5、8.2、10.4；TS-08—TS-11；D23、D30；E05/E06

## 1. 适用范围

T07 建立后续 AI Workflow 共用的提示词加载、结构化输出、模型适配和调用溯源基础能力，不交付具体 AI 业务功能。

本轮完成：

1. 文件注册表、版本与 active 指针、原始字节 SHA-256、UTF-8、路径边界和简单变量契约；
2. 精确 `schema_version` 匹配和通用 Pydantic 输出校验；
3. 可脚本化 `FakeModelGateway`、一次调用编排、错误分类和不可变调用元数据；
4. 百炼兼容 Chat Completions 的最小 HTTP 适配器，仅用 `httpx.MockTransport` 验证；
5. D23 模型映射的延续、真实适配器安全配置和默认关闭；
6. 内存元数据 Sink，供测试和本轮模拟调用演示。

本轮不做：正式事实/风格/知识提示词及质量调优、黄金问题集、批次授权、STRICT 两次过滤、预算、任务表、Worker、自动重试、来源偏移校验、草稿/证据/档案、Web 页面、真实模型调用。

## 2. 输入、输出与接口边界

### 2.1 PromptRegistry

输入为 `prompts/registry.yaml` 和同目录版本 Markdown。生产注册表初始 `registry_version=1`、`prompts=[]`；测试只使用 pytest 临时目录中的合成条目。

每个版本包含：

- `prompt_id/version/file`；
- `schema_version/model_family/status/sha256/changelog/updated_at`；
- `allowed_variables`。

`status ∈ {active, deprecated}`；同一 `prompt_id` 最多一个 active，也可全部 deprecated；版本从 v1 连续且唯一。`file` 必须严格等于 `<prompt_id>.<version>.md`，不含目录、绝对路径、`..` 或链接越界。

输出 `LoadedPrompt`，包含登记项、经验证的模板正文和实际哈希。模板正文在对象 `repr()` 中隐藏。

### 2.2 模板变量

模板只允许纯文本和 `{{ variable_name }}`；拒绝 include、extends、宏、过滤器、属性访问、下标、调用、条件、循环和其他表达式。

- 模板变量集合、注册表 `allowed_variables` 和调用方提供的变量名集合必须完全一致；
- `allowed_variables` 不得重复，且按名称升序；
- `record_text/user_text/source_text/input_data/records/record` 等用户数据名称不得作为系统指令变量；
- 指令变量值只能是长度 1—64 的受控 ASCII 标记，匹配 `[A-Za-z0-9][A-Za-z0-9_.:-]*`；空白、换行、中文叙述和“忽略规则”类自然语言指令不能进入该位置；
- 用户数据只能放在独立 `input_data`，序列化为 user/data 消息；本轮不定义业务字段白名单，T08/T10 必须按动作进一步最小化。

这些规则不能识别“藏在合法受控字段中的所有恶意语义”，因此真正安全边界仍是：Workflow 只传程序常量到指令变量、用户正文只进数据区、模型无工具无权限，以及后续授权/私密/版本/来源检查。

### 2.3 StructuredOutputContract

测试自定义合成 Pydantic 模型，必须：

- 禁止额外字段；
- 声明 `schema_version`；
- 与注册表项的 `schema_version` 精确相等。

解析顺序：JSON 对象 → `schema_version` → Pydantic 字段、类型和枚举。任何失败均为 `INVALID_OUTPUT`，异常不包含原始 JSON、输入值、额外字段名或 Pydantic 原始错误文本。

结构合法不代表事实真实、来源有效、已获授权或可成为正式档案。

### 2.4 ModelGateway

统一请求包含：已加载提示词元数据、渲染后的 system instruction、JSON 对象 `input_data`、trace ID。请求不能覆盖 provider/model/base URL/api key。

网关一次 `generate()` 最多发出一次请求，不自动重试、不故障转移。

错误分类：

| 类别 | 含义与本轮处理 |
|---|---|
| `TRANSIENT` | 连接失败/连接超时、429、可重试 5xx；只记录，不重试 |
| `INVALID_OUTPUT` | JSON、schema、字段、枚举或成功响应信封无效 |
| `POLICY_REFUSAL` | 明确拒答、内容过滤或输出长度截断导致无法形成完整结果 |
| `AUTH_ERROR` | 401/403 或凭证/权限失败 |
| `UNKNOWN_OUTCOME` | 请求可能已发出但结果不明，例如读取超时；禁止盲目重试 |
| `REQUEST_REJECTED` | 经负责人批准新增：其他明确 4xx、非跟随重定向等不可自动重试的请求拒绝，不等同于用户违规 |
| `BUDGET_BLOCKED` / `SECURITY_BLOCKED` | 仅保留分类；真实闸门由 T08 及后续模块实现 |

HTTP 适配器：HTTPS base URL，测试允许 loopback HTTP；拒绝用户信息、query、fragment；不跟随重定向；非流式、无工具、不发送 `response_format/json_schema`；只读取固定响应字段；不保存或外抛响应正文和底层异常字符串。

### 2.5 调用元数据

每次实际网关尝试后追加一条不可变记录：

`call_id/trace_id/provider/model/prompt_id/prompt_version/prompt_sha256/schema_version/status/error_class/input_tokens/output_tokens/estimated_cost/currency/latency_ms/started_at/finished_at`。

- `status ∈ {SUCCEEDED, FAILED, UNKNOWN}`；
- Token 缺失为 `None`，不能写成 0；负数、布尔值等非法用量按无效响应处理；
- 没有经批准和核对的价格表，`estimated_cost/currency=None`，表示未估算而非免费；
- 不含提示词正文、用户数据、模型输出、header、key、原始供应商响应或内部路径；
- 预检（注册表、schema、变量、JSON 可序列化）失败时，没有实际模型尝试，因此不生成 model_call 元数据，网关调用次数为 0；
- `InMemoryModelCallMetadataSink` 只追加、返回不可变记录，不提供数据库持久化、预算汇总或跨进程溯源。

## 3. 配置规则

保留 D23：

- dev：`qwen3.8-flash`；
- test：`fake-model`；
- staging/prod：`qwen3.7-plus`。

新增配置：

| 环境变量 | 默认 | 规则 |
|---|---|---|
| `MODEL_CALLS_ENABLED` | `false` | 只是技术开关，不是授权、预算或 Q15 批准 |
| `MODEL_API_KEY` | 空 | `SecretStr`；不得进入异常、repr、日志、注册表或提示词 |
| `MODEL_BASE_URL` | 空 | 真实适配器要求显式提供；HTTPS，loopback HTTP 仅供测试 |
| `MODEL_TIMEOUT_SECONDS` | `30` | 数值范围 1—120 秒 |
| `MODEL_MAX_OUTPUT_TOKENS` | `2000` | 范围 1—32768；只是技术上限，不是 Q07 成本/批次额度 |

`test` 环境始终使用 Fake，即使误设 `MODEL_CALLS_ENABLED=true` 或提供 key。真实构造器在开关关闭、key/base URL 缺失或配置非法时于发请求前失败。当前没有业务 Workflow 调用工厂，因此默认 Web 启动不需要模型配置。

## 4. 安全与异常边界

1. 所有注册表/模板/契约错误使用固定错误码；不得拼接 YAML、Jinja、Pydantic、HTTPX 或供应商原始错误。
2. 文件读取以一次 `read_bytes()` 的结果计算 SHA-256，再严格 UTF-8 解码；不做换行转换或 strip。
3. 路径先做文件名字段白名单，再检查解析后的真实位置位于 prompts 根目录；拒绝越界符号链接。
4. `ModelRequest` 的指令和数据字段、`ModelResponse.content/refusal`、API key 均不出现在 `repr()`。
5. 不捕获并伪装所有程序缺陷；只把明确的供应商/输出异常分类。实现错误不能被当成“模型拒答”或“未知结果”隐藏。
6. 不自动重试。`UNKNOWN_OUTCOME` 与普通超时分开，避免重复外部请求和费用。
7. 不创建数据库表或迁移；不把普通 `audit_log` 当作长期模型调用溯源。

## 5. 验收矩阵与测试设计

### 5.1 Prompt 与契约

| 编号 | Given-When-Then / 通过条件 |
|---|---|
| T07-P01 | 空生产注册表和合法临时 v1/v2 注册表可加载；字段、日期、变量和哈希正确 |
| T07-P02 | 注册表缺失、YAML 语法/危险标签/重复键、未知字段、重复版本、非法状态/日期/哈希均安全失败 |
| T07-P03 | 文件缺失、非 UTF-8、哈希错误、未登记版本、版本不连续、无 active 均在调用前失败 |
| T07-P04 | 绝对路径、子目录、`..`、仿冒文件名和越界链接被拒绝，错误不暴露绝对路径 |
| T07-P05 | active 与显式历史版本加载正确；切换/回滚只改注册表，文件字节和哈希不变 |
| T07-P06 | 未声明、缺失、额外变量、重复/乱序白名单、非法变量名和 Jinja 语法错误失败 |
| T07-P07 | include/extends/filter/getattr/call/if 等被拒绝；简单变量正确渲染 |
| T07-P08 | 注入文本作为数据时只进入独立 user/data；作为指令数据名或受控字段非法值时失败且零调用 |
| T07-P09 | schema 不兼容时零调用；历史元数据保持原 prompt/version/hash/schema |

### 5.2 网关与元数据

| 编号 | Given-When-Then / 通过条件 |
|---|---|
| T07-M01 | Fake 成功返回合成 JSON/Token；模型来自配置，调用方不能覆盖，只调用一次 |
| T07-M02 | 无效 JSON、缺字段、类型错误、额外字段、错误 schema 均为 INVALID_OUTPUT |
| T07-M03 | Fake 超时、拒答、未知结果分别分类；均只调用一次，不切换模型 |
| T07-M04 | 401/403→AUTH_ERROR；429/5xx→TRANSIENT；其他 4xx→REQUEST_REJECTED；不跟随重定向 |
| T07-M05 | 连接超时→TRANSIENT；读取超时→UNKNOWN_OUTCOME；畸形信封、缺 choices、refusal/content_filter、缺失/非法 Token 行为确定 |
| T07-M06 | 异常、repr、元数据和日志不含 key、Authorization、正文、原始输出、响应体或路径 |
| T07-M07 | 成功和每类失败恰好一条元数据，溯源字段、状态、错误、Token、时间和耗时完整 |
| T07-M08 | Token 缺失为 None、非法值被拒绝；cost/currency 为 None；时间为 UTC，耗时非负 |
| T07-M09 | 元数据不可变、Sink 只追加；v2 不改变 v1 记录；明确非数据库/非预算实现 |
| T07-M10 | 默认配置不真实调用；test 强制 Fake；真实构造缺少配置即失败；开关本身不发请求 |

### 5.3 回归与交付

- 先运行新增测试，确认因 `app.prompts`/`app.model_gateway` 不存在而失败并记录；
- 最终默认全量和含 SDK 全量通过，T01—T06 不退化；
- `uv lock --check`、依赖同步、诊断、迁移测试和 `alembic check` 通过；head 仍为 `0004_feishu`；
- 无真实模型 API 请求、无 API 费用；依赖下载不属于模型调用；
- 真实模型 ID、Q15、价格、结构化输出能力、连通性和质量仍待 E06；T08 授权/STRICT、T09 数据库任务溯源不在本轮验收内。

## 6. 真实验证记录

### 6.1 TDD 红灯

- 命令：`.venv\Scripts\python.exe -m pytest tests/prompts tests/model_gateway -q`；
- 结果：退出码 2，**5 个收集错误**，分别为 `app.prompts.contracts/loader/registry`、`app.model_gateway.base` 等模块不存在；没有测试被计为通过。

### 6.2 实现过程中的失败与纠正

1. 首次实现后定向测试出现大量 `PROMPT_TEMPLATE_INVALID`。探针确认 `{{ var }}` 所在 `Output` 同时包含 `TemplateData` 和 `Name`，第一版误把普通文字节点拒绝；允许 `TemplateData` 后仍失败，再确认当前 Jinja 没有 `nodes.Text`，顶层判断触发的 `AttributeError` 被固定异常包装。改为只接受 `Output` 中的 `TemplateData` 与简单 `Name`，复杂表达式仍拒绝。
2. 第二次定向测试剩 3 项失败：两项是测试把服务直接返回的 Pydantic 结果多取了 `.value`，一项把注册表字典当对象访问。只修正测试取值，未改变业务断言。随后相关定向测试首次达到 165 passed。
3. 最终复查补充 `content_filter` 拒答、test 环境禁止直接构造真实网关、内存 Sink 追加只读、未注册查询不回显自由文本、未加引号 YAML 日期和 Jinja 注释拒绝等边界。
4. Windows 当前创建符号链接返回 `OSError 1314`。原测试在无权限时直接返回会被计为通过，已改为明确 `pytest.skip`，并新增 monkeypatch 模拟解析后路径越界的测试。**真实符号链接逃逸未在本机执行**，不能宣称该攻击场景已实测。
5. 全量通过后的额外审查发现 `LoadedPrompt.text` 仍可被修改，且正则替换未覆盖 `{{- var -}}` 空白控制写法。已将加载对象设为不可变，并在同一 AST 白名单前提下改用 Jinja 严格未定义渲染；新增两项回归。最终测试以最后一版代码重新运行，不沿用旧结果。

### 6.3 已执行结果

- 最后一版 T07 定向（`tests/prompts`、`tests/model_gateway`、`tests/test_config.py`）：**176 passed，1 skipped，2 warnings in 9.55s**；跳过项为无符号链接权限的真实链接测试。
- `uv lock`：解析 45 个包，新增 `pyyaml v6.0.4`；`uv sync --locked --group dev` 成功安装。
- `uv lock --check`：在早期实现版本通过，最终依赖声明未再改变。
- 临时全新 SQLite 数据库：`alembic upgrade head` 到 `0004_feishu (head)`；`alembic check` 输出 `No new upgrade operations detected.`。T07 无 ORM 模型或迁移。
- 编辑器诊断：0。
- 依赖本机元数据：PyYAML 6.0.4 为 MIT；HTTPX 0.28.1 为 BSD-3-Clause。
- 真实模型请求：0；真实模型费用：0。所有 HTTP 成功/失败场景均使用 `httpx.MockTransport`，所有生成场景使用 Fake 或合成响应。

### 6.4 最终全量

最后一版含 SDK 命令 `.venv\Scripts\python.exe -m pytest -q -m "sdk or not sdk" --tb=short`：**433 passed，1 skipped，0 failed，4 warnings in 368.96s**。跳过项仅为 `test_symlink_escaping_prompts_directory_is_rejected`，原因是当前 Windows 无创建符号链接权限；不是失败，也不能把该攻击场景记为已实测。

最后一版默认命令 `.venv\Scripts\python.exe -m pytest -q --tb=short`：**432 passed，1 skipped，1 deselected，0 failed，2 warnings in 114.05s**；deselected 为 SDK 契约组，已由上述含 SDK 全量覆盖。此前旧版本的 429 passed 已被本次最终结果取代。

**当前状态：实现、定向自测和含 SDK 全量回归完成；T07 尚待负责人验收。**
