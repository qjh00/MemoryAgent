# 交付架构说明

> 本文描述当前工作区实现，2026-12-17 按 v0.2 增量复核，2026-12-22 同步 R3/T27；不替代包含候选方案与 ADR 的 [05-architecture.md](05-architecture.md)。
> 迁移基线：`0024_r3_ia_foundation`；架构形态：**模块化单体 + 单 Worker + SQLite + 外部适配器**。v0.2 历史复核见 05-architecture；R3 当前候选交付结论为**不可发布（NO-GO）**，尚未提交/发布，AI 质量（K04/K06）、真实浏览器验收、本地旧库迁移和生产恢复仍未验收。

## 1. 架构目标与约束

首版要解决的是“低负担记录，同时不把 AI 猜测直接变成用户事实”。因此架构优先保证：

1. 原文逐字保存和版本可追踪；
2. 每次模型调用有 owner、授权、动作、模型、记录版本和预算约束；
3. AI 输出是候选，不是正式档案；
4. 证据、来源和不确定性可核对；
5. 删除、备份和恢复不会因设计缺陷让已删数据无声复活；
6. 单用户可在本机运行，不引入无法运维的分布式组件。

非目标：高并发多租户、微服务、自动 Agent 工具链、语义检索平台、实时协同和多端同步。

## 2. 进程与部署视图

```text
┌──────────────────────┐       ┌──────────────────────┐
│ 浏览器 / 本机或局域网 │       │ 飞书用户（唯一白名单） │
└──────────┬───────────┘       └──────────┬───────────┘
           │ HTTP/HTML                    │ 官方 SDK 长连接
           ▼                              ▼
┌──────────────────────┐       ┌──────────────────────┐
│ Uvicorn / FastAPI    │       │ run-feishu 进程       │
│ Web + REST health    │       │ 事件适配、回复、Outbox│
└──────────┬───────────┘       └──────────┬───────────┘
           │                              │
           └──────────────┬───────────────┘
                          ▼
              ┌──────────────────────┐
              │ SQLAlchemy / SQLite  │
              │ 33 张业务/系统表      │
              └──────────┬───────────┘
                         │ 领取持久化任务
                         ▼
              ┌──────────────────────┐
              │ 显式 Worker 进程      │
              │ 授权/预算/状态机      │
              └──────────┬───────────┘
                         │
          ┌──────────────┼────────────────┐
          ▼              ▼                ▼
   PromptRegistry   ModelGateway     文件/备份/导出
   版本+SHA-256      Fake / Bailian   删除清单/manifest
```

- Web 不内置后台任务调度；必须单独运行 Worker。
- 飞书长连接也是独立进程，不应与 Web 多实例随意叠加。
- 本地文件和 SQLite 路径由同一负责人控制；当前没有对象存储、队列服务或集中式密钥管理。

## 3. 代码模块

| 目录 | 职责 |
|---|---|
| `app/web/` | HTML 路由、表单解析、CSRF、错误页、页面级 owner 约束 |
| `app/identity/` | Argon2、owner 初始化、登录失败锁定、会话与闲置锁 |
| `app/capture/` | 原文记录、编辑预览、类型/隐私/事件时间 |
| `app/search/`、`app/library/`、`app/calendar/` | 关键词查询、档案库、记录日与日历 |
| `app/grants/` | 数据外发授权、记录/动作/模型/版本范围、预览和撤销 |
| `app/jobs/` | 持久化任务、租约、尝试、预算、Worker 和恢复 |
| `app/model_gateway/` | ModelRequest/Response、错误分类、Fake/Demo、Bailian HTTP |
| `app/prompts/` | 注册表、SHA-256、变量白名单、模板渲染和输出契约 |
| `app/workflows/` | 事实提取、证据校验、候选生成和失败分类 |
| `app/styles/` | 四种风格任务、候选、采用和版本 |
| `app/knowledge/` | 知识条目、标签、来源、建议、相似提示和档案关联 |
| `app/review/`、`app/days/`、`app/people/` | 日审核、未解决项、人物候选和确认流程 |
| `app/archive/` | 当前正式档案、版本和来源回溯 |
| `app/exports/` | 范围预览、ZIP/Markdown/JSON、一次性下载 |
| `app/deletion/` | 删除范围、独立 tombstone/删除清单、备份联动 |
| `app/backup/` | SQLite 一致性备份、manifest、保留和隔离恢复 |
| `app/integrations/feishu/` | 事件适配、白名单、去重/处理器、回复和 Outbox |
| `app/observability/` | 请求 ID、JSON 日志、脱敏和安全事件元数据 |
| `evaluation/` | 冻结数据集、离线评分、真实运行器、盲评准备；不属于 Web 运行依赖 |

## 4. 核心数据流

### 4.1 记录到正式档案

```text
SourceRecord（当前原文 + content_hash + 版本）
   │ 显式授权 + 创建 AnalysisJob
   ▼
AnalysisJob / AnalysisItem（状态、尝试、错误、token/费用元数据）
   │ Worker 领取并再次校验
   ▼
PromptRegistry + ModelGateway（只发送当前授权字段）
   │ raw/结构化输出
   ▼
Pydantic schema + 额外字段拒绝 + record/hash 绑定
   │
   ├─ 失败：可重试/最终失败/UNKNOWN_OUTCOME，保留原文和错误
   ▼
FactCandidate / StyleCandidate / KnowledgeSuggestion
   │ 证据、时间、owner、状态、语义待人工核对
   ▼
ReviewService / 用户编辑与确认
   ▼
CurrentArchive（当前正式版本）+ 审计/事件元数据
```

`SourceRecord` 只保存当前正文，不保存所有历史正文版本。正文修改会改变哈希/版本，旧证据和关联进入过期核对，而不是静默沿用。

### 4.2 授权与预算不是装饰

Worker 在调用前检查：

- 任务和授权属于同一 owner；
- 授权包含该 record、action、provider/model；
- 授权未撤销、未过期；
- 当前内容哈希/版本仍匹配；
- 记录不是未授权的 STRICT；
- 批次、周期 token/调用/费用预留未超限；新派发检查 consumed+reserved 总额，实际 output 结算后超额会阻止后续项；
- 任务状态、版本、租约和尝试次数允许执行；
- v0.2 real 合成动作还必须有唯一精确外发审批，并逐项匹配实际工作流读取的 record ID/hash、policy、模型、动作和期限。

技术开关 `MODEL_CALLS_ENABLED` 只是进程级保险丝，不能替代上述用户授权；还必须显式设置 `MODEL_RUNTIME_MODE=real`（仅 dev）。人民币预算目前主要是预留和审批控制，不是供应商实时账单硬限额。

### 4.3 事实证据边界

每条证据包含 `record_id/start/end/quote`。确定性校验负责：

- 记录属于当前任务和 owner；
- 区间为非负、合法且不重叠异常；
- `quote` 与原文 `[start:end]` 完全一致；
- content_hash 与当前原文一致；
- 时间未知却带确定日期等可规则识别问题。

它**不能**判断引用是否足以支持整句语义，也不能证明外部事实真实。因此仍需人工评审和独立 AI 质量评估。

### 4.4 知识与相似

- `KnowledgeItem` 保存知识正文、类型、origin、当前来源和 input hash；
- 标签是 owner 内受控/去重名称，建议标签需确认；
- `KnowledgeEventLink` 连接知识与已确认档案，记录 archive version/hash；档案变化后提示重新确认；
- 相似扫描基于规范化文本/精确相似线索，不做自动语义合并；忽略决策需保留；
- 来源冲突、作者不详由用户核对，模型不得用名人或猜测补齐。

### 4.5 删除、备份与恢复

```text
高影响删除 ──► 删除前备份 + 第二副本校验 ──► 事务内删除
      │                                      │
      └──────────── 失败则阻断               └─► 独立 deletion manifest

旧备份恢复 ──► 复制到隔离目录 ──► 完整性/外键/迁移校验
           ──► 重放 deletion manifest ──► 生成报告，不直接切换生产
```

该设计针对“备份恢复让已删记录复活”。但它不是磁盘级安全擦除，也不能清除已有导出、平台副本或 SQLite 空闲页。

## 5. 数据与状态设计要点

- **身份与业务隔离**：owner_id 贯穿记录、候选、授权、知识、导出和删除；Web 资源不存在与他人资源通常统一为 404，减少存在性泄露。
- **当前与历史分离**：当前原文、候选、当前档案和任务运行证据不是同一张表；没有为了“可回查原文”而保留旧正文副本。
- **持久化任务**：任务、item、ModelCall、Outbox 和租约落库；进程重启后可按状态恢复，但 UNKNOWN_OUTCOME 不盲目重试。
- **审计最小化**：记录元数据、状态、错误码和 request_id；日志避免正文、query、Cookie、token 和密钥。
- **迁移单一 head**：Alembic 当前为 `0018_call_settlement`；隔离合成 0016 快照已验证 upgrade/downgrade/reupgrade、旧账目保留和旧任务续跑，全新库 `alembic check` 无漂移；真实个人/正式目标库升级仍未执行，不允许隐式 `create_all` 代替迁移。

## 6. 安全架构

| 边界 | 实现 | 仍需注意 |
|---|---|---|
| 身份 | Argon2、唯一 owner、失败锁定、会话绝对 TTL、闲置锁 | 无公开注册、无 MFA、无多用户 SSO |
| Web | CSRF、SameSite Cookie、CSP、Frame DENY、nosniff、referrer 策略 | 未做完整公网扫描/HSTS/代理验收 |
| 授权 | 记录/动作/模型/版本/有效期/预算；STRICT 排除 | 供应商是否留存/训练仍需 Q15 核实 |
| 输出 | JSON schema、额外字段拒绝、绑定和证据校验 | 不代表语义正确或真实模型稳定 |
| 外部回复 | 白名单用户/会话、非文字拒绝、Outbox 重试与脱敏 | 飞书平台重复事件/撤回/权限变更未完整验收 |
| 文件 | 导出一次性下载、owner 校验、备份 manifest/hash、删除清单 | ZIP/备份不加密；路径权限依赖 OS |
| 日志 | request_id、路径/状态/耗时、敏感字段脱敏 | 不能保证所有第三方 SDK 日志都无敏感信息 |

## 7. 性能与扩展边界

当前适合单用户、小数据量和人工审核节奏，主要限制：

1. SQLite 写入串行和备份/删除大事务窗口；
2. 单 Worker 轮询，没有队列集群、优先级和并发槽位管理；
3. 知识列表、建议、候选标签和档案下拉存在全量加载；
4. 关键词 `LIKE`/转义查询没有全文索引或向量索引；
5. 导出、备份和恢复在大数据量下的耗时/磁盘空间未做基准；
6. 飞书与 Web/Worker 多实例运行需要重新设计锁、租约和事件去重；
7. Q11 的目标数据规模、延迟、RPO/RTO 和并发尚未批准，不能给出 QPS 或可支撑用户数。

扩容顺序应是：先明确数据规模和测量基线，再优化查询/分页/索引与备份窗口；只有出现真实多用户或并发需求时，才评估 PostgreSQL、队列和对象存储，而不是提前堆技术。

## 8. 可测试性与可复现性

- 业务测试使用临时 SQLite 和合成 owner，不依赖正式数据；
- Fake/Demo 模型使授权、状态机和证据测试可重复；
- 官方 SDK 事件对象有离线契约测试，`-m sdk` 单独运行；
- 评估数据集冻结 SHA-256，运行记录绑定 Prompt 版本/hash；
- NOT_RUN 在评估报告中是 `null`，不会被写成 0 分；
- 干净环境使用 `uv.lock`，迁移和健康检查已实测；
- 默认全量通过不等于真实外部服务、浏览器、移动端、AI 语义质量或生产恢复通过。

## 9. 关键 ADR 索引

完整备选方案与决策见 [05-architecture.md](05-architecture.md)、[06-tech-selection.md](06-tech-selection.md) 和 [decision-log.md](decision-log.md)。交付版只强调已落地的选择：

- 模块化单体而非微服务；
- SQLite + SQLAlchemy/Alembic 而非独立数据库服务；
- 候选—审核—当前档案而非 AI 自动写入；
- 固定 Workflow + 无自主 tools 而非 Agent 自由规划；
- PromptRegistry + SHA-256 而非代码内联提示词；
- 独立删除清单 + 隔离恢复而非依赖备份时间点；
- 本地导出/备份优先而非云存储和公开分享。

## 10. R3 交付架构增量（2026-12-22）

- **数据层**：迁移 head `0024_r3_ia_foundation` 新增 `source_record.memory_category`（显式 `NOT NULL` CHECK）、知识枚举三类迁移（`BOOK_EXCERPT` / `LIFE_INSIGHT` / `COPYWRITING`）、`person` 六个档案列、`knowledge_tag_preset` 种子表；升级前门禁检查 `analysis_job` 存在活动 `KNOWLEDGE_ORGANIZE`（QUEUED/RUNNING）时拒绝升级；精确回滚依赖迁移前备份，`downgrade 0023` 仅近似。
- **应用层**：新增 `app/organize/query.py`、`app/display/query.py`、`app/biography/timeline.py` 与 Web 路由模块 `organize.py` / `display.py` / `manage.py`；`KnowledgeService` 限制来源仅书籍摘抄的书名/作者；`CaptureService` 分类写入 `memory_category` 并保留 `event_time_status` 候选状态；`IdentityService` 支持改密并撤销其他会话、默认闲置锁 10800 秒；`DeletionScope` 增加 `section` 范围隔离；导出升至 `memory-export-v2`（ZIP 新增 `persons/`，敏感）。
- **接口/安全**：五板块新路由；旧 GET 路由登录后 303 兼容，`/knowledge/backfill` 404；导出下载改 `POST /exports/{id}/download` + CSRF（旧 GET 405）；隐私 reveal 每次重验密码且正文仅本次响应返回；非静态响应加 `no-store`/`no-cache`；CSP 保持禁止内联脚本，新增 `app/static/knowledge-form.js`。
- **AI 层**：Prompt `memory.knowledge.organize.v5`（schema `knowledge-suggestion-v2`）active，v4/v3 deprecated 保留回滚；v5 真实配对复评类型/origin/来源 100%、新边界 42/42、CRITICAL=0，旧 K06 tags_any 词表差异经负责人接受且不继续优化；当前版本仍不可发布（NO-GO）；其他详情见 [05-architecture.md](05-architecture.md) 第十九节与 [R3 技术方案](specs/T27-r3-incremental-tech-design.md) 第八–九节。
- **未变更边界**：仍为单用户、SQLite、单 Worker、无新 Python 依赖/外部服务；展示与整理查询沿用 SQLAlchemy + 应用层分页，性能规模基准未测。
