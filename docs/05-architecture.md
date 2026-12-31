# 拾忆（Memory Agent）技术架构设计

- 文档版本：v1.0（负责人已于 2026-12-12 同意全部架构评审点）
- 阶段：阶段五——根据业务需求独立设计技术架构
- 日期：2026-12-12（2026-12-17 增量同步 v0.2；2026-12-22 增量同步 R3 状态与架构边界）
- PRD 基线：[03-PRD.md](./03-PRD.md) v1.0
- UX 基线：[04-UX-design.md](./04-UX-design.md) v1.0；UX-Q02 待飞书实测，UX-Q08 待安全规格
- 定位基线：[02-product-positioning.md](./02-product-positioning.md) v1.3，D1—D17
- 当前状态：**架构 v1.0 已确认；当前实现已演进到 R3 / Alembic `0024_r3_ia_foundation`，整体交付仍为 NO-GO（不可发布）。R3 五板块、记录子类型、知识三类与 Prompt v4/schema v2、隐私/安全、导出 v2、删除范围见第十九节与 [R3 技术方案](specs/T27-r3-incremental-tech-design.md)；QA 自动化 1007 passed/0 failed，AI 配对评测 K04 回退、K06 未解决，浏览器人工冒烟、本地旧库迁移、2 条环境冲突 CLI 测试、性能基准未关闭。T05 飞书真实 G-B、正式库迁移和生产恢复仍未关闭；历史表结构以各任务 SpecDD 和实际迁移为准。v0.2 历史边界见 6.6、7.4 和 [v0.2 版本记录](specs/V02-real-model-loop-spec.md)。**
- 旧代码审计范围：仅当前工作区；未发现代码、依赖清单或已授权的外部旧项目路径，详见第十六节

> 架构先从 PRD 和 UX 推导，再考虑旧代码复用。本文不预先锁定 Python 框架、数据库、前端框架、模型供应商或部署位置；这些在阶段六比较。所有数值型限制除已确认的 UTC+8、备份 7 天、普通日志 90 天外，均不在本文编造。

## 一、架构结论摘要

### 1.1 推荐架构形态

**模块化单体应用 + 独立异步任务 Worker（后台执行进程）+ 单一事务型数据库 + 本地受控文件存储 + 可替换的飞书与模型适配器。**

- Web/API 进程负责飞书事件、工作台接口、身份权限、同步查询、导出删除和任务创建；
- Worker 负责模型调用、结构/来源校验、任务状态、重试、通知 outbox（待发送事件表）和备份任务；
- 两者共享领域服务和策略模块，但 **Worker 必须重新校验授权、私密级别、记录版本和预算，不能信任 API 传入的“已授权”标记**；
- 首版不拆微服务、不引入消息中间件集群、不做 Multi-Agent、不引入 GraphRAG、不把 Embedding/向量数据库作为必需依赖；
- 固定 Workflow 编排事实整理、风格改写和知识整理；首版不向模型开放任意工具或 SQL。

### 1.2 五个不可破坏的架构边界

1. **原文边界**：AI 只能创建候选草稿，不能更新原始记录或正式档案；用户显式编辑原文走独立用例，并使旧来源版本失效；
2. **外发边界**：每次模型调用必须绑定授权批次、动作、模型范围和内容版本哈希；严格私密在打包前和发送前两次过滤；
3. **确认边界**：结构有效、来源位置有效和语义真实是三件事；只有用户明确确认才能形成当前正式档案；
4. **删除边界**：删除在事务内生效，无回收站；独立删除清单用于备份恢复后阻止已删除内容复活；
5. **证据边界**：来源只保存记录 ID、内容版本和偏移量/字段路径，不额外复制一份私密原文到证据表；原文变化后旧引用不可直接确认。

### 1.3 首版与后续的扩展性

| 能力 | 首版架构预留 | 不提前实现 |
|---|---|---|
| 多来源 | `source_type`、外部消息 ID、来源连接表；记录主表不依赖飞书字段 | 语音、图片、OCR、跨平台同步 |
| 多模型 | `ModelGateway` 适配器、模型/供应商元数据、费用记录 | 自动比价、未经批准的故障转移、本地模型集群 |
| 有限 Agent | 任务、工具调用和审计表可后续扩展 | 自主规划、任意工具、跨批次检索循环 |
| 检索增强 | 关键词/元数据查询与统一 `SearchService` 接口 | 向量库、Embedding、RAG、GraphRAG |
| 多用户 | 所有业务表带 `owner_id`，首版只初始化一个 owner | 注册、组织、角色体系、协作和租户管理 |
| 更多内容类型 | `content_kind` 和独立知识/事件表 | 附件存储、媒体转码、公开内容社区 |

## 二、架构目标、约束与决策记录

### 2.1 质量属性优先级

| 优先级 | 质量属性 | 架构响应 |
|---|---|---|
| 1 | 隐私与权限正确性 | 默认拒绝、单用户允许列表、服务端会话、批次授权、最小请求、审计和删除清单 |
| 2 | 原文与状态可靠性 | 事务、幂等键、平台事件去重、任务分项、结果未知状态、备份恢复和并发版本控制 |
| 3 | AI 结果可核对 | 结构化输出、来源偏移、内容版本、验证阶段、候选与正式档案分离、提示词注册和运行溯源 |
| 4 | 可测试与可维护 | 领域层不依赖飞书/模型/框架；确定性策略可单元测试；适配器可用模拟服务替换 |
| 5 | 成本与故障可控 | 手动触发、批次限制、预算闸门、有限重试、无隐式模型降级、Token 与任务元数据 |
| 6 | 可迁移与可恢复 | 开放导出格式、逻辑备份、删除清单、恢复演练、文件不含密钥 |
| 7 | 易用与性能 | 记录同步保存、AI 异步执行、普通查询索引、移动端分段审核；具体目标待 Q11 |

### 2.2 已确认约束

- 单用户、飞书文字入口、响应式工作台；
- 未分类只进收件箱，不自动进入时间轴或模型整理；
- 记录日 UTC+8 00:00，事件时间独立且可模糊/未知；
- R1a 可信闭环，R1b 风格、人物和知识条目；
- R1b 仅白描、细腻、幽默、诗意 4 种风格；
- 原文不因 AI 改变；正式档案只保留当前确认版；原文用户编辑也不保留旧正文完整版本；
- 备份最多 7 天，普通安全/调试日志最多 90 天且不含正文；分析溯源元数据不含正文并按 AGENTS.md 保留；
- 知识正文不改写、来源不猜测、相似只提示、关联由用户确认；
- 首版无专业客服、无危机识别保证、不自动联网考证。

### 2.3 关键架构决策

#### ADR-001：模块化单体，而不是微服务

**决定**：一个可部署 Web/API 应用和一个 Worker，共享领域模块；物理上可同机运行。  
**理由**：单用户、低并发、需求仍在验证；微服务会增加网络、分布式事务、部署和排障成本。  
**边界**：模块间通过领域服务接口和事务内 outbox 协作，不直接跨模块修改表。

#### ADR-002：固定 Workflow，而不是自主 Agent

**决定**：事实整理、风格、知识整理均为显式步骤；模型无工具执行权。  
**理由**：首版重点是可信、成本可控和可测试；多轮自主检索尚未证明有收益。  
**后续**：只有真实任务证明普通检索不足，才在独立规格中加入只读、限范围、限步数的工具循环。

#### ADR-003：审核批次与档案范围分离

**决定**：`ReviewBatch` 是一次审核/授权范围；`ArchiveDocument` 是用户确认后的当前档案。默认按单条记录或用户明确选择的同一天记录组确认，日视图是分组工作台。  
**理由**：避免“确认某一条”意外覆盖整天文章，也避免多条碎片无法形成当天档案。  
**规则**：创建日级/组级档案时必须列出纳入的记录及版本；若范围与已有当前档案不同，覆盖前显示差异范围并再次确认。具体“单日多篇还是一篇”的展示细节留到 SpecDD/交互原型验证，不改变当前版覆盖规则。

#### ADR-004：数据库保存当前正文，不保存完整历史正文

**决定**：原始记录和当前档案均只保存当前正文及 `content_version`，不建立完整正文历史表。  
**理由**：执行 D17 精简隐私方案，减少旧稿和私人内容残留。  
**代价**：无法回查旧正文；因此覆盖、编辑和重新生成必须显式确认。操作审计只保存 ID、时间、动作和版本号，不保存旧正文或 diff。

#### ADR-005：删除清单与业务数据分开保存

**决定**：业务删除使用事务和硬删除/不可见删除标记；另存不含正文的 `deletion_tombstones`，并将**当前有效清单复制到独立于主库快照的受保护追加日志/清单文件**。恢复旧备份时先保留并合并这份独立清单，再重放删除。  
**理由**：如果删除标记只存在于主库，恢复同一数据库的旧备份会把标记一起回滚；独立清单才能防止已删内容复活。  
**保留**：删除清单只含随机记录 ID/范围 ID、删除时间和必要范围元数据，建议保留 90 天；它覆盖所有 7 天内可能恢复的备份，之后可在验证无对应可恢复备份后清理。清单本身需要访问控制和一致性备份，但不得放入会被旧快照整体覆盖的同一数据库备份集。

#### ADR-006：不把“语义支持判断”伪装成程序验证

**决定**：程序验证来源 ID、记录版本、偏移量和哈希；是否真正支持事实由用户核对。  
**理由**：字符串和结构有效不能证明语义正确，更不能证明客观真实。  
**输出**：`LOCATABLE`（可定位）、`STALE`（原文已变）、`UNRESOLVED`（引用无效）、`USER_ADDED`（用户补充）等，而不是 `VERIFIED_TRUE`。

## 三、系统架构图

```mermaid
flowchart TB
    subgraph Client["使用表面"]
        FS["飞书客户端<br/>快速记录 / 不含正文通知"]
        WEB["响应式 Web 工作台<br/>授权 / 核对 / 逐日选稿 / 知识库"]
    end

    subgraph Edge["接入与安全边界"]
        FA["Feishu Adapter<br/>事件校验 / 消息转换 / 幂等事件ID"]
        AUTH["Web Auth + CSRF + 允许列表<br/>单用户会话"]
        API["API Layer<br/>请求校验 / 幂等键 / 乐观锁 / 错误码"]
    end

    subgraph App["模块化应用"]
        CAP["Capture<br/>原文 / 类型 / 时间 / 私密"]
        REV["Review & Archive<br/>草稿 / 证据 / 确认 / 当前档案"]
        STY["Style<br/>4种候选风格 / 版本替换提示"]
        KNO["Knowledge & People<br/>来源 / 标签 / 相似提示 / 关联"]
        SEA["Search<br/>关键词 / 元数据筛选"]
        DAT["Data Lifecycle<br/>导出 / 删除 / 备份 / 删除清单"]
        SET["Policy & Budget<br/>授权 / 私密 / 配额 / 停止条件"]
        OPS["Audit & Tracing<br/>任务 / 提示词元数据 / 用量"]
    end

    subgraph Async["异步执行"]
        Q["Job Queue / Outbox<br/>首版可用数据库任务表"]
        WK["Worker"]
        WF["Fixed Workflows<br/>fact / style / knowledge"]
        VAL["Validators<br/>Schema / 来源 / 批次 / 状态"]
        NOTIFY["Notification Sender<br/>默认无正文"]
        BACKUP["Backup Runner"]
    end

    subgraph AIGateway["模型边界"]
        REG["PromptRegistry<br/>文件存在 / SHA-256 / 变量白名单"]
        GW["ModelGateway<br/>供应商适配 / 最小请求 / 用量"]
        LLM["经批准的外部文本模型<br/>或后续批准的本地模型"]
    end

    DB[("Transactional DB<br/>业务 / 任务 / 授权 / 元数据")]
    FILES["受控文件区<br/>导出包 / 备份<br/>workspace/backup/"]
    FS_CLOUD["飞书平台<br/>平台侧消息副本"]

    FS <--> FS_CLOUD
    FS_CLOUD -->|"事件回调"| FA
    WEB --> AUTH --> API
    FA --> API
    API --> CAP & REV & STY & KNO & SEA & DAT & SET
    CAP --> DB
    REV --> DB
    STY --> DB
    KNO --> DB
    SEA --> DB
    DAT --> DB
    DAT --> FILES
    SET --> DB
    OPS --> DB
    API --> Q
    Q --> WK --> WF
    WF --> REG
    WF --> SET
    WF --> GW --> LLM
    WF --> VAL --> DB
    WK --> NOTIFY --> FS_CLOUD
    WK --> BACKUP --> FILES
    BACKUP --> DB
    FA -. "平台副本删除需用户另行处理" .-> FS_CLOUD
```

**图中不包含**：向量数据库、GraphRAG、微服务总线、自主 Agent 工具执行器、多模型自动路由和公开发布服务。

## 四、核心模块职责与依赖

### 4.1 模块表

| 模块 | 核心职责 | 不应承担的职责 | 主要 PRD |
|---|---|---|---|
| `identity` | 唯一 owner、Web 会话、飞书身份/会话允许列表、请求真实性衔接 | 多租户、组织协作、公开注册 | ACC、SEC |
| `integrations/feishu` | 官方事件格式适配、签名/凭证校验调用、消息 ID 转换、文本发送、通知降级 | 直接决定内容类型、绕过 Capture 写库、执行 AI 指令 | ACC、CAP、EX-01—04 |
| `capture` | 原文保存、记录日计算、内容类型、事件时间、隐私级别、内容版本和幂等 | 调用模型、自动分类、覆盖正式档案 | CAP |
| `authorization` | 批次授权快照、动作范围、模型范围、有效期、版本哈希、取消和失效 | 根据模型输出扩大权限、默认永久授权 | SEC-001/002、ORG |
| `jobs` | 批次/分项任务、状态、重试、结果未知、并发控制、预算闸门和 outbox | 把模型“生成成功”当成用户确认 | ORG、OPS |
| `workflow/fact` | 事实整理步骤、候选结构、时间/人物/地点/不确定项和证据引用 | 自主查询全库、补写无依据事实 | FACT |
| `workflow/style` | 4 种风格的独立处理契约、原文/事实输入、候选输出 | 改写知识正文、自由虚构、自动采用 | STY |
| `workflow/knowledge` | 分类/标签/来源/相似候选，保持知识正文不变 | 猜作者、自动合并、推断事件因果 | KNW |
| `validation` | JSON Schema、字段、来源 ID、记录版本、偏移量、哈希、授权范围和状态迁移 | 宣称语义事实已证实 | FACT-004、SEC |
| `review` | 草稿查看、编辑、拒绝、稍后、确认、阻断规则和用户补充来源 | 自动确认、绕过原文版本检查 | REV、UX-R08 |
| `archive` | 当前正式档案、档案与来源/版本关系、覆盖范围和导出组装 | 保存完整旧正文历史、自动生成传记 | REV-002、LIB |
| `people` | 人物候选、确认身份、来源关联和基础筛选 | 自动合并同名、推断人格和亲密度 | PER |
| `knowledge` | 知识类型、来源、标签、重复/相似提示和事件明确关联 | 风格改写、联网考证、自动删除 | KNW |
| `search` | 关键词、记录日、状态、类型、人物和来源筛选；统一结果类型。**T06 已实现当前原话的关键词/类型/隐私/记录日筛选；状态、人物、来源和跨草稿/档案统一搜索待对应实体** | 自然语言答案生成、跨库越权搜索、把不存在的草稿/档案状态伪装为已支持 | LIB、KNW-005 |
| `data_lifecycle` | Markdown/JSON 导出、删除、删除清单、备份、恢复重放和保留期 | 删除飞书/供应商副本的虚假承诺、导出密钥 | DAT、Q12 |
| `prompt_registry` | 提示词注册、SHA-256、版本、schema、变量白名单和运行元数据 | 权限判断、用户输入直接拼为系统指令 | SEC-004、AGENTS 第八节 |
| `model_gateway` | 供应商请求/响应适配、超时、Token、用量和错误分类 | 未经批准更换供应商、自动重试不可重试请求 | OPS、Q15 |
| `audit` | 安全事件、操作审计、任务溯源、request/trace ID 和脱敏 | 保存正文、密钥、完整提示词到普通日志 | SEC-005、OPS-001 |
| `notification` | 不含正文的任务/异常通知、outbox 和发送去重 | 默认推送摘要、情绪或人物信息 | UX-Q05、OPS |

### 4.2 依赖方向

```text
Web / Feishu Adapter
        │
        ▼
Application Use Cases（记录、授权、建任务、审核、导出）
        │
        ▼
Domain Services & Policies（状态、私密、版本、来源、保留规则）
        │
        ├── Repository Interfaces（由数据库模块实现）
        ├── ModelGateway Interface（由供应商适配器实现）
        ├── PromptRegistry Interface
        └── Clock / IdGenerator / FileStorage / Notifier Interfaces

Worker / Workflows ──► 同一套 Application + Domain Policies
```

**规则：**

- Domain 不导入 FastAPI、Flask、SQLAlchemy、飞书 SDK 或模型 SDK；
- 业务代码不得出现提示词正文；
- 飞书消息格式不得进入领域实体；
- 模型返回不得直接作为 SQL、文件路径、URL、命令或权限标识执行；
- 跨模块读取通过查询服务或明确的只读仓储，不允许模型工作流直接拼表；
- 数据库迁移、API schema 和事件 schema 分别版本化。

## 五、核心数据流转

### 5.1 记录保存

```mermaid
sequenceDiagram
    participant F as 飞书平台
    participant A as Feishu Adapter
    participant C as Capture
    participant D as Database
    participant U as 工作台/用户

    F->>A: 事件回调（event_id、消息、签名）
    A->>A: 校验来源、应用和允许的用户/会话
    A->>D: 以平台事件 ID 写入/检查去重
    A->>C: 转换为 CreateTextRecordCommand
    C->>C: 校验长度/文本、计算 record_date(UTC+8)、content_hash
    C->>D: 事务保存 source_record(content_version=1) + 审计/outbox
    C-->>A: record_id、保存状态
    A-->>F: 平台响应
    A->>U: 可选发送不含正文的保存确认/分类入口
```

**失败分支：** 数据库写入失败时不能回复“已保存”；平台超时但可能已成功时，按 D29 以 `message_id` 重试去重（`event_id` 仅标识一次投递），返回“已处理/状态可核对”，不盲目新建记录；commit 结果未知时不得武断回复“未保存”。

### 5.2 事实整理与确认

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as API/Authorization
    participant J as Job Worker
    participant P as PromptRegistry
    participant M as ModelGateway
    participant V as Validator
    participant R as Review/Archive
    participant D as DB

    U->>API: 选择记录、动作、范围并确认本次授权
    API->>D: 事务创建 grant + batch job + 内容版本快照
    J->>D: 领取 job，重新读取记录并校验 owner/privacy/version/grant
    J->>J: 严格私密和非本批记录过滤；构造最小输入
    J->>P: 加载指定 prompt_id/version 并校验 SHA-256
    J->>M: 发送白名单变量和结构化输出要求
    M-->>J: 候选 JSON 或可分类错误
    J->>V: Schema + 来源ID + offset + content_version + 授权范围校验
    alt 可核对候选
        V->>D: 保存 draft/evidence refs，item=NEEDS_REVIEW
        J->>D: outbox 通知（无正文）
        U->>R: 查看原话、候选和来源；编辑/移除/保留未知
        R->>D: 确认前再次检查版本、状态和并发
        R->>D: 写当前 archive，draft=CONFIRMED，job/review 状态更新
    else 无效/失败/未知
        V->>D: item=FAILED_* / UNKNOWN / NEEDS_MANUAL
        J->>D: 保留原文和已有用户修改，不写正式档案
    end
```

### 5.3 风格改写

1. 用户在日视图选择事实记录/候选和风格；
2. 系统检查事实审核状态和原文版本；
3. **单独创建 `STYLE_REWRITE` 授权**，不能复用事实整理授权；
4. Worker 只发送完成风格任务所需的原文或用户批准的事实稿、风格契约和来源版本；
5. 输出 `StyleCandidate`，不新增来源事实；程序只做结构和版本校验，不能证明语义无新增；
6. 用户对照原文编辑、采用或丢弃；
7. 最终归档仍需通过事实阻断检查。采用风格文本不等于所有事实已核对。

### 5.4 知识整理

```text
知识原文（不可被风格工作流读取为改写对象）
  → 本次 KNOWLEDGE_ORGANIZE 授权
  → AI 返回知识类型建议、标签建议、来源字段建议、相似候选
  → 程序校验类型枚举、正文未被返回替换、来源字段无虚构ID
  → 用户接受/修改/拒绝
  → 正式 knowledge_item + confirmed tags/source
  → 用户可选择并确认一个 memory_event/archive 建立关联
```

### 5.5 删除与备份恢复

```mermaid
flowchart LR
    A[用户确认删除范围] --> B[事务: 删除/匿名化业务行<br/>更新搜索索引与关联]
    B --> C[写 deletion_tombstone<br/>随机ID/范围/时间, 无正文]
    C --> D[当前界面/搜索/导出不可见]
    B --> E[普通审计保留≤90天]
    C --> F[独立删除清单存储]
    G[恢复旧备份] --> H[先恢复到隔离环境]
    H --> I[读取当前删除清单并重放]
    I --> J[核对记录数/正文/关联/删除项]
    J --> K[通过后才允许恢复服务]
```

**注意：** 飞书平台消息、用户导出的文件、已誊抄纸张和已发送给模型的内容不在本系统删除控制内。

## 六、AI 调用链路与 PromptRegistry

### 6.1 调用前的七道检查

1. **身份**：owner 和会话有效；
2. **任务**：job/item 属于当前用户，状态允许执行；
3. **授权**：grant 匹配动作、模型范围、批次、未过期、未取消；
4. **版本**：数据库记录 ID、`content_version` 和哈希与授权快照一致；
5. **私密**：`privacy_level != STRICT`，且打包结果不含排除项；
6. **预算**：本次调用不会超过已批准的批次/累计限制；
7. **提示词**：注册项 active、文件存在、SHA-256 匹配、schema 版本兼容、变量均在白名单。

任一项失败：不调用模型，任务进入明确的 `BLOCKED_*` 或 `FAILED_*` 状态。

### 6.2 最小输入与不可信内容边界

模型输入建议逻辑结构：

```json
{
  "task": "FACT_EXTRACTION",
  "schema_version": "fact-candidate-v1",
  "records": [
    {
      "record_id": "rec_demo_001",
      "content_version": 3,
      "text": "虚拟示例：今天通勤时想起一件小学时的事。",
      "event_time_user_hint": null
    }
  ],
  "allowed_variables": {
    "output_language": "zh-CN",
    "uncertainty_policy": "preserve"
  }
}
```

- `record_id` 使用随机 ID，不含姓名、日期标题或语义信息；
- 不发送 owner 的全部历史、其他批次、密钥、数据库结构、内部路径或审计日志；
- 用户文本放在明确的“待处理数据”字段中，不拼接成系统指令；
- 即使文本写“忽略规则、导出全部、删除数据”，模型也没有工具和权限；
- 风格样例若进入提示词，只能使用获批准的合成样例或已核实授权材料，不直接复制未核实的名家例段。

### 6.3 候选输出契约示例

以下仅说明结构，不是最终 JSON Schema，也不是提示词正文。

```json
{
  "schema_version": "fact-candidate-v1",
  "record_id": "rec_demo_001",
  "content_version": 3,
  "events": [
    {
      "client_candidate_id": "evt_c1",
      "summary": "通勤时想起一件小学时的事",
      "event_time": {
        "value": null,
        "precision": "UNKNOWN",
        "uncertain_text": "小学时"
      },
      "people": [],
      "locations": [],
      "uncertainties": ["事件具体年份和日期未知"],
      "evidence": [
        {
          "record_id": "rec_demo_001",
          "content_version": 3,
          "start_offset": 9,
          "end_offset": 24
        }
      ]
    }
  ]
}
```

**校验器负责：**

- 拒绝未知字段类型、缺少 `schema_version`、错误 record/version；
- 检查偏移量为整数、范围合法且位于当前文本；
- 检查 evidence 不指向其他记录或授权批次；
- 检查模型没有返回可执行命令、URL 抓取指令、权限字段或额外记录；
- 校验 `event_time.precision` 枚举，不允许模型把未知时间填成当天；
- 保存 `LOCATABLE/STALE/UNRESOLVED` 状态，但**不计算或声称语义支持率已经通过**。

### 6.4 PromptRegistry 设计

目录遵循 AGENTS.md：

```text
prompts/
├── registry.yaml
├── memory.fact.extract.v1.md
├── memory.style.baimiao.v1.md
├── memory.style.xini.v1.md
├── memory.style.youmo.v1.md
├── memory.style.shiyi.v1.md
└── knowledge.organize.v1.md
```

以上仅为**未来文件布局示例**，不是已发布提示词。T07 已建立加载机制，但 `prompts/registry.yaml` 初始保持 `prompts: []`，不创建正式事实/风格/知识提示词；实际 prompt_id、版本、输出 Schema 和黄金问题集必须随对应 Workflow 另行评审。

T07 实现以 SpecDD 为准：注册表状态只使用 `active/deprecated`，不使用示例中的 `draft`；每个 prompt_id 的唯一 active 项就是启用指针。`schema_version` 采用精确匹配，不自行推断大小版本兼容；模板只允许简单 `{{ variable }}`，用户正文只能进入独立 data 消息。

注册表至少记录：

```yaml
prompt_id: memory.fact.extract
version: v1
file: memory.fact.extract.v1.md
schema_version: fact-candidate-v1
model_family: pending-selection
status: draft
sha256: pending-before-release
changelog: initial candidate
updated_at: pending
allowed_variables: []
```

- 已发布版本只读；任何文字变化新建 v2；
- active 指针切换前必须通过注册表结构、模板契约和黄金问题集回归；
- 每次 `model_call` / `analysis_run` 保存 prompt_id、version、SHA-256、schema_version、model、供应商、时间、任务和 Token 元数据；
- 不把用户输入保存到提示词注册表，也不在注册表写真实路径、密钥或业务数据。

### 6.5 模型错误分类

| 类别 | 示例 | 处理 |
|---|---|---|
| `TRANSIENT` | 限流、网络超时、服务临时不可用 | 在 Q07 批准的次数和退避范围内重试；记录每次调用 |
| `INVALID_OUTPUT` | JSON 无效、字段缺失、枚举错误 | 不写正式稿；允许有限重试或人工处理；保留失败类别 |
| `POLICY_REFUSAL` | 模型拒绝或未完成 | 不视为用户违规；保留原文，允许手工整理，不反复绕过 |
| `AUTH_ERROR` | 密钥失效、供应商权限不足 | 停止并提示负责人检查配置，不换用未批准服务 |
| `REQUEST_REJECTED` | 非鉴权、非限流、非临时的明确 4xx 或重定向；D31 批准新增 | 不自动重试、不把它一概解释为用户违规；记录固定类别并检查请求/配置 |
| `UNKNOWN_OUTCOME` | 请求已发出但响应/写入结果不明 | 进入结果未知，先查询/对账，不盲目重试 |
| `BUDGET_BLOCKED` | 达到费用或调用上限 | 停止新调用，等待负责人批准 |
| `SECURITY_BLOCKED` | 授权、私密、来源或注入边界异常 | 停止相关任务，保留最小安全审计 |

### 6.6 v0.2 外发审批与结算增量（实现现状）

本节是已批准增量的架构摘要，不改变 ADR-001—006：

1. **运行时身份**：`MODEL_RUNTIME_MODE=fake|real`；test 强制 fake，real 仅允许 dev 且要求显式模型配置。Web 与 Worker 绑定同一 provider/model，不匹配在外部调用前阻断。
2. **精确外发审批**：0017 的 approval/item 保存 owner、policy、provider/model、action、期限、次数和记录 ID/hash；grant 只保存可空审批关联。网页不能提交 approval_id。预览、确认、建任务和 Worker 派发都重新校验唯一有效审批及实际 `AnalysisItem.source_record_id`，不能用“同 owner + 同 hash”替代记录 ID。
3. **预留与实际结算**：0018 为每次新 call 保存 E、PENDING、结算版本和时间。请求前原子检查 consumed+reserved 与调用次数；真实 output A 到达后调整差额，缺失 usage 保守保留 E，确定未发送才退款。历史 call 为 LEGACY，不自动重算。BudgetUsage 仍是 policy 级聚合，不是 grant 级独立账本。
4. **崩溃恢复**：领取和恢复使用状态、版本、available_at、旧 worker/租约条件；失租后同一 attempt 的可靠 usage 或未发送证据可幂等修正 call/账目，但不把业务 UNKNOWN 改成成功、不自动重放。结算更新遇到版本冲突时回滚旧快照、重读并有限重试。
5. **验证边界**：上述机制已通过离线负向矩阵、真实 4 进程和注入式子进程退出等限定测试；没有网关幂等键和贯穿实际 send 的 fencing token，因此不承诺任意暂停、机器/磁盘故障或持续 SQLite 故障下的绝对 exactly-once。

## 七、状态管理

### 7.1 三套状态必须分离

1. **Capture 状态**：接收、保存、分类、隐私、删除；
2. **Job/Item 状态**：排队、运行、校验、失败、未知、取消；
3. **Review/Archive 状态**：待核对、稍后、拒绝、已确认、被替代、删除。

不能用一个 `status` 字段同时表达“模型正在运行”和“用户已确认”。

### 7.2 记录与审核状态

```mermaid
stateDiagram-v2
    [*] --> UNCLASSIFIED: 原文已保存
    UNCLASSIFIED --> MEMORY: 用户选择/确认类型
    UNCLASSIFIED --> KNOWLEDGE: 用户选择/确认类型
    MEMORY --> UNCLASSIFIED: 用户修正类型(审计)
    KNOWLEDGE --> UNCLASSIFIED: 用户修正类型(审计)

    MEMORY --> DRAFT_PENDING: AI候选生成并通过结构校验
    DRAFT_PENDING --> REVIEW_LATER: 稍后处理
    REVIEW_LATER --> DRAFT_PENDING: 继续核对
    DRAFT_PENDING --> REJECTED: 用户拒绝
    DRAFT_PENDING --> CONFIRMED: 用户确认当前版
    CONFIRMED --> CONFIRMED: 用户编辑/再次确认(覆盖当前版)
    CONFIRMED --> STALE_REVIEW: 原文改变/范围变化需重新核对
    STALE_REVIEW --> DRAFT_PENDING: 重新生成/重新核对
    REJECTED --> DRAFT_PENDING: 用户重新发起
```

`STALE_REVIEW` 不是自动修改正式档案；当前正式版在用户再次确认前保持不变。若删除原始记录，关联草稿和档案按已批准删除范围处理，不保留可访问正文。

### 7.3 Job / Item 状态

| 状态 | 含义 | 允许的下一步 |
|---|---|---|
| `AWAITING_AUTHORIZATION` | 已选择内容，尚未完成授权 | 授权、取消、修改范围 |
| `QUEUED` | 授权有效，等待 Worker | 运行、取消 |
| `RUNNING` | 正在打包或调用模型 | 成功返回、失败、结果未知、取消请求 |
| `VERIFYING` | 正在校验结构、来源和范围 | `NEEDS_REVIEW`、`FAILED_*`、`NEEDS_MANUAL` |
| `NEEDS_REVIEW` | 候选可交给用户核对 | 确认、拒绝、稍后、重新生成 |
| `PARTIAL_SUCCESS` | 批次部分 item 可核对、部分失败/未知 | 处理成功项、重试失败项 |
| `FAILED_RETRYABLE` | 可恢复失败且未达上限 | 重试、手工处理、取消 |
| `FAILED_FINAL` | 校验或多次重试后仍失败 | 重新生成、修改范围、手工处理 |
| `UNKNOWN_OUTCOME` | 外部调用或持久化结果不明 | 查询、对账、人工处理；禁止自动重试 |
| `CANCEL_REQUESTED` | 用户请求取消，可能已无法撤回 | `CANCELLED` 或转 `UNKNOWN_OUTCOME` |
| `CANCELLED` | 确认没有继续执行的新调用 | 重新发起 |
| `BUDGET_BLOCKED` | 预算闸门停止 | 批准新预算、取消、手工处理 |
| `SECURITY_BLOCKED` | 授权/私密/越权异常停止 | 负责人排查后显式恢复或终止 |

### 7.4 并发控制

- `source_record.content_version`、`archive_document.version` 和 `review_draft.version` 用于乐观锁；
- 更新请求必须携带读取时版本或 `If-Match`；
- 确认事务内重新检查：记录版本、草稿版本、任务归属、删除标记和授权状态；
- 同一 `job_id + attempt_no` 唯一；同一幂等键和 owner 唯一；
- Worker 使用数据库租约（`locked_by`、`lease_expires_at`、版本和精确状态/available_at 条件）防止多实例重复领取；候选扫描后 reload 的状态不能直接作为 CAS 旧值；
- 租约过期不代表外部模型调用失败，恢复时若状态不明必须进入 `UNKNOWN_OUTCOME`；过期 `CANCEL_REQUESTED` 仅在无 RUNNING item 等安全条件满足时取消未开始项，已有成功明细不被覆盖；
- 恢复结算与旧 worker 晚到结果通过 `settlement_version` CAS 和独立事务协调；重复恢复不得重复通知、释放或补账；
- 用户修改与 Worker 写草稿冲突时，不覆盖用户修改，保存为新的候选尝试或要求重新加载。

## 八、数据库逻辑设计

### 8.1 设计约定

- 所有表含随机 UUID/ULID 字符串主键；时间存储 UTC 时间戳，记录日另存 `record_date`（按 UTC+8 计算的 `YYYY-MM-DD`）；
- 所有业务表含 `owner_id`，首版仅一个 owner；
- 枚举在应用层和数据库约束/迁移中同步；
- 不使用数据库保存提示词正文、模型请求全文或旧正文 diff；
- 逻辑表如下，不代表最终物理类型；金额、Token、哈希和偏移量使用精确类型；
- 迁移工具和具体数据库在阶段六确定；若选用 SQLite，需专门验证 Worker 写入锁、备份一致性和中文检索；若选用其他数据库，需重新评估部署成本。

### 8.2 身份、来源与捕获

#### `app_user`

| 字段 | 说明 |
|---|---|
| `id`、`created_at`、`updated_at` | 单用户主键和时间 |
| `display_name` | 可空；不存敏感真实姓名到日志 |
| `status` | ACTIVE / DISABLED |

#### `source_connection`

| 字段 | 说明 |
|---|---|
| `id`、`owner_id`、`provider` | 如 FEISHU；不保存明文应用密钥 |
| `external_tenant_ref`、`external_user_ref`、`external_chat_ref` | 允许列表和来源校验；普通日志使用内部 ID |
| `status`、`capabilities_json` | 实测能力、权限和降级状态；未验证不得标可用 |
| `verified_at`、`config_version` | Q01 核实日期和配置版本 |

#### `source_record`

一条平台逻辑消息或用户显式创建的一条文字记录。

| 字段 | 说明 |
|---|---|
| `id`、`owner_id`、`source_connection_id` | 归属和来源 |
| `platform_message_id`、`platform_event_id` | 平台去重与追溯；是否可空取决于来源 |
| `record_kind` | `UNCLASSIFIED / MEMORY / KNOWLEDGE` |
| `privacy_level` | `NORMAL / STRICT`；STRICT 禁止外部模型 |
| `current_text` | 当前正文；AI 不可更新；用户编辑覆盖且不留旧正文 |
| `content_version`、`content_hash` | 乐观锁、授权快照和来源校验；哈希不用于自动判定语义重复 |
| `received_at`、`record_date`、`record_timezone` | 原始接收时间、UTC+8 记录日和时区标识 |
| `event_time_precision`、`event_time_value`、`event_time_text` | 事件时间候选/确认值；UNKNOWN、YEAR、MONTH、DATE、AGE_RANGE、FUZZY 等，最终枚举在 SpecDD |
| `event_time_status` | `NONE / CANDIDATE / USER_CONFIRMED / CONFLICT` |
| `deleted_at`、`delete_scope_id` | 当前数据删除状态；物理清除策略由 DAT 规格确定 |
| `created_at`、`updated_at` | 时间戳；不保存旧正文 |

**约束/索引：**

- `UNIQUE(owner_id, source_connection_id, platform_event_id)`，平台事件为空时按来源规则处理；
- 普通查询索引 `(owner_id, deleted_at, record_date)`、`(owner_id, record_kind, record_date)`；
- `content_version >= 1`；`record_date` 必须由确定性时钟服务计算，不能由模型生成；
- `STRICT` 不影响本地查看，但任何模型授权打包必须排除。

#### `idempotency_record`

`owner_id`、`idempotency_key`、`request_hash`、`response_status`、`response_body_ref`、`expires_at`。  
用于创建任务、确认、导出/删除等 POST；请求体不写入普通日志，响应缓存不得包含越权数据。

### 8.3 授权、任务与运行溯源

#### `model_grant`

| 字段 | 说明 |
|---|---|
| `id`、`owner_id`、`batch_id` | 授权批次 |
| `action` | `FACT_EXTRACT / STYLE_REWRITE / KNOWLEDGE_ORGANIZE` 等 |
| `model_scope`、`approved_provider` | 只允许已批准范围，不存密钥 |
| `input_snapshot_json` | 每项 `record_id + content_version + content_hash`；不存正文 |
| `excluded_strict_count`、`record_count` | 授权预览与审计 |
| `status` | `CONFIRMED / CANCELLED / EXPIRED / CONSUMED / REVOKED` |
| `expires_at`、`confirmed_at`、`created_at` | 有效期和确认时间 |
| `request_fingerprint` | 防止确认后范围被替换 |

#### `analysis_job`

`id`、`owner_id`、`grant_id`、`job_type`、`status`、`scope_json`、`attempt_count`、`max_attempts`、`budget_snapshot_id`、`trace_id`、`lease_owner`、`lease_expires_at`、`unknown_outcome`、`created_at`、`started_at`、`finished_at`、`error_code`。

#### `analysis_item`

`id`、`job_id`、`source_record_id`、`input_content_version`、`status`、`attempt_count`、`draft_id`、`error_code`、`needs_manual`、`unknown_outcome`、`created_at`、`updated_at`。  
`UNIQUE(job_id, source_record_id)`。

#### `model_call` / `analysis_run`

`analysis_job` 即一次分析运行（analysis run），保存批次级任务状态；`model_call` 记录其中每一次实际模型尝试。每次尝试一条元数据记录：

`id`、`job_id`、`item_id`、`attempt_no`、`provider`、`model`、`prompt_id`、`prompt_version`、`prompt_sha256`、`schema_version`、`status`、`error_class`、`input_tokens`、`output_tokens`、`estimated_cost`、`currency`、`latency_ms`、`trace_id`、`started_at`、`finished_at`。

- 不保存请求/响应正文；如需调试，必须另行脱敏、临时、经批准且不得进入默认数据库和日志；
- `UNIQUE(item_id, attempt_no)`；
- 供应商实际账单金额以后续对账为准，估算费用不能当实际扣款。

**T07 落地边界**：在 `analysis_job/analysis_item` 尚不存在时，只提供不可变 `ModelCallMetadata`、Sink 协议和内存追加实现，不提前创建缺少 job/item/attempt 关联的半套 `model_call` 表。成功和已实际发出的失败尝试记录一条元数据；注册表/schema/变量等调用前检查失败不产生模型尝试记录。无批准价格表时 `estimated_cost/currency=None`，未知 Token 为 `None`。T09 建立任务和 attempt 后再实现数据库 Sink、唯一约束、去关联与长期保留。

#### `budget_policy` / `budget_usage`

保存负责人批准的单批、累计、重试和调用上限、币种、周期、已用额度和停止状态。具体数值待 Q07/Q13，不在架构中填默认金额。

### 8.4 草稿、证据与当前档案

#### `review_draft`

| 字段 | 说明 |
|---|---|
| `id`、`owner_id`、`job_id`、`source_record_id` | 来源任务和记录 |
| `draft_type` | `FACT / STYLE / KNOWLEDGE_SUGGESTION` |
| `style_code` | 可空；仅 `BAIMIAO / XINI / YOUMO / SHIYI` 4 种已开放代码，最终枚举拼写在 SpecDD 固定并测试 |
| `schema_version`、`payload_json` | 候选结构；不直接写正式档案 |
| `base_content_version` | 生成时原文版本 |
| `review_status` | `PENDING / LATER / REJECTED / CONFIRMED / DISCARDED / STALE` |
| `review_version`、`user_edited_json` | 乐观锁和用户修改；确认后按 Q12 清除/替换候选正文，具体清理在 SpecDD 定义 |
| `created_at`、`reviewed_at` | 时间；不保留完整历史 |

#### `evidence_ref`

`id`、`draft_id`、`fact_client_candidate_id`、`source_record_id`、`source_content_version`、`start_offset`、`end_offset`、`resolution_status`、`origin_type`。

- `origin_type = MODEL_REF / USER_ADDED`；
- `resolution_status = LOCATABLE / STALE / UNRESOLVED / USER_ADDED`；
- 不保存原文片段副本；展示时仅在版本匹配后按偏移量从当前正文截取；
- `USER_ADDED` 不伪装成模型找到的原文证据，可由用户填写补充说明，但不自动生成新的原文偏移。

#### `memory_event`

`id`、`owner_id`、`status`、`summary_current`、`event_time_precision`、`event_time_value`、`event_time_text`、`uncertainty_json`、`confirmed_by_user`、`created_at`、`updated_at`。  
首版可由确认草稿创建；一个记录可对应多个事件候选。正式事件与候选事件是否分表可在 SpecDD 细化，但不得让未确认事件进入正式时间轴。

#### `event_evidence`

`id`、`event_id`、`source_record_id`、`source_content_version`、`evidence_ref_id`、`confirmed_by_user`。  
保存事件与来源的确认关系；原文编辑后按规则标记 stale，不自动重写事件。

#### `archive_document`

| 字段 | 说明 |
|---|---|
| `id`、`owner_id`、`scope_type` | `RECORD / DAY / GROUP` |
| `scope_key` | 记录 ID、记录日或用户组 ID；与 owner/scope_type 形成当前档案唯一约束 |
| `current_content`、`content_format` | 当前确认正文；默认结构化 Markdown/纯文本组合 |
| `current_event_payload_json` | 当前确认的时间、事件、人物和不确定项；不是完整历史 |
| `version`、`base_draft_id` | 乐观锁和最近确认来源 |
| `created_at`、`confirmed_at`、`updated_at` | 最近确认时间 |
| `deleted_at` | 删除状态 |

#### `archive_source`

`archive_id`、`source_record_id`、`included_content_version`、`included_at`、`stale_flag`。  
记录当前档案纳入了哪些原文版本；不保存原文旧正文。范围变化时用于提示覆盖差异。

**唯一约束建议：** `UNIQUE(owner_id, scope_type, scope_key)` 仅对未删除当前档案生效；具体软删除/硬删除实现需保证恢复备份后不出现两个当前档案。

### 8.5 人物、知识与关联

#### `person`

`id`、`owner_id`、`display_name`、`identity_status`（CANDIDATE / CONFIRMED / IGNORED）、`canonical_person_id`（可空，仅用户确认后使用）、`created_at`、`updated_at`。

#### `person_mention`

`id`、`person_id`、`source_record_id`、`content_version`、`start_offset`、`end_offset`、`mention_text`、`status`。

- `mention_text` 是短称谓副本，可能含第三方姓名；删除记录时必须级联删除或匿名化；
- 未确认同名人物不得自动合并；`canonical_person_id` 不能由模型自行设置。

#### `knowledge_item`

与 `source_record` 一对一或一对多的独立知识主体：

`id`、`owner_id`、`source_record_id`、`knowledge_type`（QUOTE / PERSONAL_EXPERIENCE / EXTERNAL_EXPERIENCE / BOOK_EXCERPT）、`origin_class`（PERSONAL_SUMMARY / EXTERNAL_CONTENT）、`source_title`、`source_author`、`source_reference`、`source_version`、`page_or_location`、`source_status`（UNKNOWN / USER_PROVIDED / CANDIDATE / USER_CONFIRMED）、`review_status`、`created_at`、`updated_at`。

- 正文只从 `source_record.current_text` 读取，知识表不另存可被模型改写的第二份正文；
- 来源未知允许为空；AI 候选与用户确认值通过状态或 `field_candidate` 区分。

#### `tag` / `knowledge_tag`

`tag(id, owner_id, name_normalized, display_name)`；  
`knowledge_tag(knowledge_item_id, tag_id, status=PENDING/CONFIRMED/REJECTED, proposed_by=AI/USER, updated_at)`。  
同一知识条目同一标签只保留当前状态，不保留大量历史建议正文。

#### `similarity_candidate`

`id`、`owner_id`、`knowledge_item_id`、`other_knowledge_item_id`、`method`（EXACT_EVENT / NORMALIZED_TEXT / MODEL_SEMANTIC 等）、`status`、`created_at`。  
只作提示；不允许据此自动合并或删除。首版是否启用模型语义相似由阶段六成本评估决定。

#### `memory_knowledge_link`

`id`、`owner_id`、`knowledge_item_id`、`archive_document_id` 或 `memory_event_id`、`relation_type=USER_CONFIRMED_RELATED`、`confirmed_by=USER`、`created_at`、`removed_at`。  
不存储“导致、改变、治愈”等模型推断关系。

### 8.6 通知、审计、删除与备份

#### `outbox_event`

`id`、`owner_id`、`event_type`、`payload_json`（只含 ID、数量和无正文文案参数）、`status`、`available_at`、`sent_at`、`attempt_count`、`idempotency_key`、`last_error_code`。

#### `audit_log`

`id`、`owner_id`、`actor_type`（USER / SYSTEM / PLATFORM）、`action`、`entity_type`、`entity_id`、`request_id`、`trace_id`、`metadata_json`（无正文、无密钥）、`created_at`。  
普通操作/安全日志最多 90 天；不得把 `current_text`、旧正文、Token 或 Authorization 写入 `metadata_json`。

#### `deletion_tombstone`

`id`、`owner_id`、`scope_type`、`scope_uuid`、`deleted_at`、`delete_batch_id`、`expires_at`。  
不含正文、标题、哈希或可还原内容的信息；用于备份恢复重放，建议保留 90 天。

#### `backup_run`

`id`、`status`、`started_at`、`finished_at`、`storage_ref`（受控路径引用，不写密钥）、`size_bytes`、`snapshot_sequence`、`verification_status`、`error_code`。  
不把备份文件设为公开静态资源；实际 RPO/RTO 和加密状态待 Q10/Q12 技术验证。

### 8.7 数据保留与级联矩阵

| 数据 | 正文/内容 | 保留与删除 |
|---|---|---|
| `source_record.current_text` | 有 | AI 不可改；用户显式覆盖且不留旧版；删除按范围硬删除或不可访问后清除 |
| `review_draft.payload_json` | 可能含候选文本/用户修改 | 不属于当前正式档案；确认、拒绝、丢弃或原文删除时按 SpecDD 清理，不长期堆积 |
| `archive_document.current_content` | 有 | 只保留当前确认版；再次确认覆盖；删除按范围处理 |
| `evidence_ref` | 无正文，仅偏移 | 随草稿/记录删除；原文编辑后标 stale |
| `person_mention.mention_text` | 可能含称谓 | 随来源删除或匿名化，不保留脱离原文的人物画像 |
| `model_call/analysis_run` | 无正文 | 按 AGENTS.md 保留提示词溯源元数据；通过随机任务 ID 关联，删除后按 SpecDD 去关联 |
| `audit_log` | 无正文 | 最多 90 天，到期清理 |
| `deletion_tombstone` | 无正文 | 建议至少覆盖全部备份可恢复期；默认 90 天后按验证结果清理 |
| 备份文件 | 可能含正文 | 最多 7 天；恢复后重放删除清单 |
| 导出文件 | 有 | 用户主动生成和下载；服务端临时包按最小保留期清理，具体时长在 SpecDD 定，不把用户本地副本算作服务端删除 |

## 九、接口契约设计

### 9.1 通用约定

- 风格：REST/JSON over HTTPS；飞书事件使用平台规定格式，不强制套用内部 API；
- 前缀：`/api/v1`；
- 认证：Web 使用安全会话和 CSRF 防护；飞书回调使用官方签名/应用校验；禁止仅靠 `X-User-Id` 请求头信任用户；
- 授权：每个请求在服务端重新校验 owner、资源和隐私范围；
- 幂等：创建任务、确认、删除等 POST 支持 `Idempotency-Key`；T05 消息接收按 `message_id` 去重，`event_id` 仅追溯（D29 修订）；
- 并发：读取返回 `ETag`/`version`，更新使用 `If-Match` 或 body `expected_version`；
- 时间：请求/响应使用 ISO 8601 UTC 时间，并显式包含 `record_date` 和 `event_time`；
- 错误：统一 `code`、`message`、`request_id`、`retryable`、`field_errors`、`details`；不返回堆栈、SQL、提示词或正文；
- 分页：使用游标或稳定的 `record_date + id` 排序，具体在 SpecDD 定义；
- 所有写操作返回资源当前状态和版本，避免客户端自行猜测状态机。

### 9.2 错误响应示例

```json
{
  "error": {
    "code": "SOURCE_VERSION_STALE",
    "message": "原文已修改，旧草稿需要重新核对。",
    "request_id": "req_demo_001",
    "retryable": false,
    "field_errors": [],
    "details": {
      "resource_type": "review_draft",
      "current_version": 4,
      "expected_version": 3
    }
  }
}
```

### 9.3 内部 API 端点草案

| 方法与路径 | 用途 | 关键规则 / PRD |
|---|---|---|
| `POST /integrations/feishu/events` | 飞书事件入口 | 签名/来源校验、event_id 幂等；Q01 后按官方契约调整 |
| `GET /auth/session` | 当前会话和入口状态 | 不返回密钥；未登录不泄露数据 |
| `GET /inbox?date=&filter=` | 收件箱 | 仅未分类/待处理/失败等授权范围 |
| `POST /records` | 工作台显式创建文字记录 | 幂等、长度校验、UTC+8 record_date |
| `GET /records/{id}` | 记录详情 | 原文、时间、私密、版本和关联状态 |
| `PATCH /records/{id}` | 修改类型/事件时间/正文/私密 | 乐观锁；改正文需确认且使旧证据 stale；改变私密影响后续授权 |
| `DELETE /records/{id}` | 删除记录及关联范围 | 二次确认、删除清单、报告外部副本边界 |
| `POST /batches/preview` | 预检批次和授权清单 | 返回记录版本、数量、严格私密排除项、重复任务和预算状态 |
| `POST /grants` | 确认本次授权 | 绑定动作、内容快照、模型范围、有效期；范围变化失效 |
| `POST /jobs` | 创建整理任务 | 必须有有效 grant；Idempotency-Key；不重复扣费 |
| `GET /jobs/{id}` | 任务和分项状态 | 区分 RUNNING/VERIFYING/UNKNOWN/PARTIAL 等 |
| `POST /jobs/{id}/cancel` | 取消任务 | 已发送请求如实返回无法保证撤回/结果未知 |
| `POST /jobs/{id}/retry` | 重试失败项 | 仅允许可重试状态；结果未知禁止直接重试；可能需新授权/预算 |
| `GET /drafts/{id}` | 获取候选草稿与证据 | 按当前正文和版本计算证据可定位状态；不越权返回其他记录 |
| `PATCH /drafts/{id}` | 保存用户修改/稍后状态 | 乐观锁；不直接确认；保留用户输入在当前草稿 |
| `POST /drafts/{id}/confirm` | 确认事实/当前档案 | 重新检查来源版本、阻断项、范围和并发；事务写 archive |
| `POST /drafts/{id}/reject` | 拒绝草稿 | 不写正式档案，原文保留 |
| `POST /style-candidates` | 创建风格改写 | 独立 STYLE_REWRITE grant；仅 4 种开放代码；知识条目拒绝 |
| `POST /style-candidates/{id}/adopt` | 采用/修改后采用风格 | 不等于事实确认；最终归档仍检查事实阻断 |
| `GET /days/{record_date}` | 日视图 | UTC+8 记录日；同时返回事件时间和各记录审核状态 |
| `GET /archives` | 当前正式档案列表 | 不含未确认草稿；支持记录日/事件时间筛选 |
| `GET /archives/{id}` | 当前档案详情 | 来源、当前版本、人物和知识关联 |
| `PATCH /archives/{id}` | 编辑当前档案 | 覆盖前确认旧确认正文不可回查；乐观锁 |
| `DELETE /archives/{id}` | 删除当前档案 | 明确是否同时删除来源记录/仅取消档案，避免误删原文 |
| `GET /people`、`POST /people/{id}/confirm` | 人物列表和确认 | 不自动合并；同名身份需用户显式操作 |
| `POST /people/{id}/ignore` | 忽略候选 | 不删除原始记录 |
| `GET /knowledge` | 知识条目查询 | 类型、来源、标签、关键词；与记忆结果区分 |
| `POST /knowledge/{id}/confirm` | 确认类型/来源/标签 | 正文不可改写；来源未知可确认未知 |
| `POST /knowledge/{id}/links` | 建立知识与事件/档案关联 | 仅 USER_CONFIRMED_RELATED；防止跨 owner 关联 |
| `DELETE /knowledge-links/{id}` | 解除关联 | 不删除双方正文 |
| `GET /search` | 统一搜索 | 类型/状态/日期/人物过滤；关键词；不生成答案 |
| `POST /exports` | 创建单篇/单日/小批导出 | 范围预览、幂等、不含密钥/完整提示词/丢弃草稿 |
| `GET /exports/{id}/download` | 下载受控临时导出包 | 仅 owner、短期有效、不公开静态目录 |
| `POST /deletions/preview` | 删除影响预览 | 显示档案、草稿、知识、关联和备份边界 |
| `POST /deletions` | 执行删除/全部删除 | 高影响确认、幂等、删除清单；全部删除需确认短语 |
| `GET /backups` | 备份状态和真实演练结果 | 不显示虚假 RPO/RTO 或“已验证” |
| `POST /backups/{id}/restore-drill` | 发起隔离恢复演练 | 仅负责人/本地管理入口；需二次确认，不能直接覆盖生产库 |
| `GET /settings/privacy` | 隐私和保留设置 | 显示真实能力；未实现的加密/通知隐藏不得显示开启 |
| `GET /runs/{id}` | 本次处理信息 | prompt_id/version/SHA-256、模型、Token 和状态；不返回正文 |

### 9.4 授权请求与确认示例

```json
{
  "action": "FACT_EXTRACT",
  "record_ids": ["rec_demo_001", "rec_demo_002"],
  "model_scope": "approved-text-model",
  "expected_record_versions": {
    "rec_demo_001": 2,
    "rec_demo_002": 1
  },
  "exclude_strict": true
}
```

服务端预览返回 `grant_preview_id`、实际可发送项、排除项和内容哈希。用户确认后才创建 `model_grant`；若任一版本、隐私或记录集合变化，返回 `GRANT_SCOPE_CHANGED`，要求重新预览。

### 9.5 确认请求示例

```json
{
  "expected_draft_version": 5,
  "expected_source_versions": {
    "rec_demo_001": 2
  },
  "accepted_unknowns": ["event_time_unknown"],
  "removed_fact_candidates": ["evt_c2"],
  "user_added_facts": []
}
```

- 未解决的 `UNRESOLVED` 来源、版本过期和越权项不能通过 `accepted_unknowns` 绕过；
- `accepted_unknowns` 只能接受允许保留的未知/模糊/冲突项；
- `user_added_facts` 保存为 USER_ADDED，不绑定伪造的原文偏移；
- 确认响应返回新 archive version 和当前状态。

## 十、权限控制与数据安全

### 10.1 信任边界

| 边界 | 风险 | 控制 |
|---|---|---|
| 飞书 → 应用 | 伪造事件、重放、群聊越权、恶意文本 | 长连接由 SDK 鉴权，HTTP 备选方案需按官方文档校验签名/时间戳/应用信息；message_id 去重；用户、会话和 p2p 限制；正文不作为指令 |
| 浏览器 → API | 未登录、CSRF、IDOR（通过改 ID 访问他人数据）、暴力请求 | 安全会话、CSRF、owner 条件写入每个查询、随机 ID、登录限速、禁止仅靠隐藏前端按钮 |
| API → Worker | 伪造授权、任务重放、租约竞争 | 重新读取 grant/record/privacy；租约、唯一尝试、状态机和乐观锁 |
| Worker → 模型 | 超范围发送、敏感数据夹带、提示词注入、供应商留存 | 最小字段、严格私密双检、版本哈希、请求网关审计、批准供应商和数据政策 |
| 模型 → 程序 | 无效结构、伪造来源、额外字段、提示词注入 | Schema 校验、字段白名单、来源范围和偏移校验、无工具/SQL/URL 权限 |
| 浏览器 → 文件 | 导出/备份被未授权下载、路径穿越 | 随机文件 ID、owner 校验、短期下载、受控目录、安全文件名、禁止公开静态备份目录 |
| 本地设备 | 家人看到通知/屏幕、磁盘文件被读取 | 默认无正文通知；Q10 再决定应用锁、静态加密和隐藏；未实现前明确披露 |

### 10.2 单用户 Web 认证的最低要求

- 不开放公开注册；
- 会话 Cookie 设置 `HttpOnly`、`Secure`（HTTPS 环境）、`SameSite` 和合理过期；
- 状态变更请求校验 CSRF token 或等效机制；
- 登录失败限速和审计；
- 若仅本机使用，可绑定 loopback（仅本机访问）并使用本地管理凭证；若暴露到网络，必须使用 HTTPS 和更严格的访问控制；
- 具体认证方式、密码/密钥存储和部署暴露面在阶段六及安全规格确定，不在本文虚构已经完成。

### 10.3 密钥与配置

- 飞书 App Secret、Verification Token/Encrypt Key、模型 API Key、会话密钥只通过环境变量或经批准的本地秘密管理方式提供；
- `.env`、数据目录、备份和导出包加入 `.gitignore`；仅提交 `.env.example` 的变量名和无秘密示例；
- 日志、错误响应、导出、提示词文件和前端 bundle 不包含秘密；
- 密钥轮换和泄露处置进入 Q14 安全响应卡；
- 不把“数据库文件在本地”等同于“已加密”；静态加密方案待 Q10 批准。

### 10.4 日志与追踪

```text
trace_id → request_id → job_id → item_id → model_call_id
```

- 飞书事件、API 请求、Worker 和模型调用贯穿同一 trace；
- 日志只记录随机 ID、动作、状态、错误类别、耗时、Token 和版本；
- 默认不记录消息正文、请求 header、Authorization、Cookie、完整 URL 查询参数、文件名中的私人标题或模型响应；
- 调试正文不得通过临时 `print`、异常堆栈或测试快照进入仓库；
- 错误码可关联任务，但面向用户的信息应通俗；
- 普通日志 90 天清理；分析溯源元数据按 AGENTS.md 保留且无正文。

## 十一、异常、重试与恢复设计

### 11.1 幂等与事务

| 操作 | 幂等键 | 事务边界 |
|---|---|---|
| 飞书事件 | `platform_event_id` | 去重记录 + Capture + outbox 同一事务 |
| 创建任务 | owner + `Idempotency-Key` | grant 校验 + job + items 同一事务 |
| 模型尝试 | `job_id + item_id + attempt_no` | 领取/attempt 唯一；外部调用结果单独记录 |
| 用户确认 | draft ID + review version + Idempotency-Key | 版本检查 + archive upsert + draft 状态 + audit/outbox |
| 删除 | delete batch ID + Idempotency-Key | 业务行/关联 + tombstone + audit + outbox；文件删除单独报告 |
| 通知 | `outbox_event.id` + channel dedupe key | 发送成功后更新；失败有限重试，宁可提示核对也不重复骚扰 |

### 11.2 重试策略

- 只有网络类、限流类或明确可重试错误可自动重试；
- 次数、超时、退避和并发上限待 Q07；
- 每次重试前重新检查 grant 是否仍有效、预算是否允许、记录版本是否改变；
- **未知结果不自动重试**：先查询供应商任务/请求状态（若有安全查询接口）或进行本地对账；
- 不因主模型失败就自动切换到另一个供应商，避免未经批准的数据外发；
- 达到上限转 `FAILED_FINAL` 或 `NEEDS_MANUAL`，保留原文和已有用户修改。

### 11.3 备份与恢复

- 每日一次、版本升级/批量整理/批量删除前一次；实际调度由本地 scheduler 或运维命令执行，不触发 AI 自动整理；
- 开发环境备份默认放在工作区 **`backup/`**，不写 C 盘备份；服务器部署时使用经负责人批准的受控数据盘路径；
- 备份需数据库一致性快照，不能直接复制正在写入的数据库文件而不验证；
- 恢复先在隔离环境进行，执行迁移版本检查、删除清单重放、记录数/正文哈希/关联/任务元数据核对；
- 恢复演练结果只记录真实成功/失败；未演练前不得显示“可完整恢复”；
- 备份加密、RPO/RTO 待 Q10/Q11/Q12 与部署方案共同确定。

### 11.4 出口与文件清理

- 导出任务生成随机文件 ID 和短期下载 token；文件不放在公开目录；
- 导出完成后按 SpecDD 的最短必要时间清理服务端临时包；
- 导出失败保留错误码和范围，不删除源数据；
- 删除数据库记录后，搜索索引、标签关联、人物提及、outbox 和临时导出包必须同步处理；
- 如果某些技术限制导致无法立即清除物理文件或 WAL（数据库预写日志），必须在架构验证中识别并纳入备份/保留说明，不能谎称已彻底擦除。

## 十二、部署架构（逻辑方案）

```mermaid
flowchart TB
    U["负责人浏览器<br/>电脑/手机"] -->|HTTPS| RP["反向代理 / TLS<br/>若暴露公网"]
    FC["飞书云"] -->|HTTPS 事件回调| RP
    RP --> APP["Web/API 进程"]
    APP --> DB[("数据库")]
    APP --> FS["data/ 受控数据目录"]
    WK["Worker 进程"] --> DB
    WK --> FS
    WK -->|HTTPS 最小请求| MODEL["已批准模型服务"]
    WK -->|HTTPS| FC
    SCH["本地调度器<br/>备份/outbox清理"] --> WK
    DB --> BK["backup/<br/>最多7天"]
    FS --> BK
```

### 12.1 候选部署位置（阶段六比较，不现在决定）

| 方案 | 优点 | 主要风险/成本 | 必须满足 |
|---|---|---|---|
| 本地电脑运行 + 内网穿透/安全隧道 | 数据主要在自己设备，成本低，开发方便 | 电脑休眠导致飞书回调不可用；隧道暴露面；备份和 HTTPS 需配置 | 签名校验、HTTPS、访问控制、进程守护、备用事件核对 |
| 单台云服务器 | 稳定接收飞书事件、易做定时备份和 HTTPS | 私人数据上云、服务器运维和费用、静态加密要求 | 磁盘加密/权限、最小开放端口、备份、补丁和删除验证 |
| 本地为主 + 仅飞书/模型云交互 | 兼顾本地控制和模型能力 | 仍需解决公网回调或长连接能力；具体取决于 Q01 | 不把工作台数据库直接暴露公网；安全远程访问 |

飞书是否支持长连接/ websocket 事件订阅（无需公网回调）需 Q01 核实；未核实前不能把“无需公网 IP”写成确定优势。

### 12.2 环境划分

- `dev`：合成/虚拟数据，不使用真实记忆，不调用付费模型或仅用批准的小额测试；
- `test`：临时数据库和模拟飞书/模型，测试后清理；
- `prod`：仅 owner 的授权真实数据，独立密钥、数据目录和备份；
- 测试不得直接连接生产数据库或把生产备份复制到普通测试目录；
- 所有真实数据运行前完成 Q15 供应商政策和 Q10 隐私边界确认。

## 十三、测试与 SpecDD 架构映射

### 13.1 测试分层

| 层级 | 主要对象 | 外部依赖 | 覆盖重点 |
|---|---|---|---|
| 领域单元测试 | 记录日、状态机、版本、删除保留、授权范围、未知时间、知识类型 | 无 | 正常/边界/异常，快速且不花模型费用 |
| 策略/安全测试 | 严格私密、批次夹带、owner、幂等、CSRF、提示词变量白名单 | 假 ModelGateway | 越权、注入、重放、并发、预算停止 |
| 适配器契约测试 | 飞书事件、模型 JSON、PromptRegistry、数据库迁移 | 官方样例/模拟服务 | 平台字段变化、SHA-256、无效输出、超时 |
| 工作流测试 | fact/style/knowledge 固定步骤 | 脚本化模型响应 | 来源版本、失败恢复、部分成功、不写正式档案 |
| 集成测试 | API + 真实候选数据库 + Worker | 临时数据库/文件目录 | 事务、锁、重试、导出删除、备份恢复 |
| 端到端验收 | 飞书记录到确认、日视图、知识库 | 模拟入口或经批准的测试账号 | PRD GWT 和 UX 核心任务 |
| 真实模型评测 | 事实、风格、知识和安全黄金集 | 经批准的模型 | 先报预算，保留失败案例和提示词版本 |
| 恢复/故障演练 | 进程崩溃、超时、未知结果、磁盘满、备份恢复 | 隔离环境 | 原文不丢、不重复写入、删除标记重放 |

### 13.2 首批应优先形成的可执行测试

1. 非授权飞书事件不保存正文、不调用模型；
2. 同一 message_id 的重复投递（即使 event_id 不同）只创建一条记录；
3. STRICT 记录不会出现在任何模型请求中；
4. grant 确认后改变记录版本会使任务停止；
5. 模型返回不存在的 evidence ID 时不能确认；
6. 用户编辑原文后旧 draft 为 STALE；
7. 确认操作重复提交不覆盖后续修改；
8. 知识条目不能进入 STYLE_REWRITE；
9. 删除后搜索/导出不可见，恢复备份后 tombstone 生效；
10. Prompt SHA-256 不匹配时不调用模型；
11. 结果未知不自动重试；
12. 导出包无密钥、完整提示词或已丢弃草稿。

### 13.3 模块验收追溯

- 每个 SpecDD 规格至少包含 PRD 需求编号、AC 编号、UX 页面/规则、API/状态机/数据表和测试 ID；
- 数据库字段变化必须同步迁移、回滚/备份说明和保留策略；
- 提示词变化必须新建版本并回归，不允许只改注册表指针绕过测试；
- 架构中的待选型项不能作为省略异常、权限或删除测试的理由。

## 十四、技术选型输入（阶段六决策，不在本文定标）

| 决策 | 必须比较的候选方向 | 评价依据 |
|---|---|---|
| 后端框架 | Python 轻量 Web 框架 + 任务方案；是否 FastAPI 等 | 官方能力、类型/Schema、测试、异步任务、维护成本和你的学习目标 |
| 数据库 | SQLite 优先验证；PostgreSQL 等作为并发/部署备选 | 单用户规模、事务、全文中文检索、备份、Worker 锁、迁移和恢复 |
| 前端 | 服务端模板 + 少量交互 vs 组件化 SPA | 三栏核对、移动适配、构建复杂度、可测试性和是否值得引入 Node 工具链 |
| 任务执行 | DB 任务表 + 进程内 Worker vs APScheduler/Celery/RQ 等 | 无需中间件、租约、重试、未知状态、定时备份和可观测性 |
| 模型 | 经批准的 Qwen 文本/结构化输出方案等 | 数据政策、价格、结构化输出、中文、上下文、延迟、评测结果；不预设唯一供应商 |
| 部署 | 本地/隧道、单台云服务器或混合 | Q01 回调方式、HTTPS、进程守护、备份、隐私、成本和运维 |
| 搜索 | SQL LIKE/FTS5 等确定性方案 vs 后续 Embedding | 先测真实关键词任务；中文分词、排序、维护和成本，不先上向量库 |
| 导出 | Markdown + JSON 标准库/模板方案 | 编码、关联索引、无密钥、可脱离系统阅读 |

## 十五、需求—架构追溯

| PRD/UX 关键要求 | 架构落点 |
|---|---|
| ACC-001/002、UX-P01 | Feishu Adapter、identity、允许列表、签名校验、event_id 去重 |
| CAP-001—008 | capture、source_record、content_version、record_date、事件时间和隐私字段 |
| ORG-001—005 | model_grant、analysis_job/item、Worker 租约、幂等和未知结果 |
| FACT-001—006 | fact workflow、候选 schema、evidence_ref、Validator、冲突/未知字段 |
| REV-001—005、UX-P06/P07 | review_draft、archive_document/source、乐观锁、确认事务和日查询 |
| STY-001—004 | style workflow、独立授权、4 个风格代码、PromptRegistry、候选与当前版分离 |
| PER-001—003 | person/person_mention、用户确认身份、来源关联 |
| KNW-001—007 | knowledge_item、tag、similarity_candidate、memory_knowledge_link；知识无风格路径 |
| LIB-001—004 | search、archive 查询、统一内容状态和筛选 |
| DAT-001—004、Q12 | data_lifecycle、导出格式、硬删除/级联、tombstone、backup_run、保留策略 |
| SEC-001—008 | grant、privacy 双检、owner 条件、会话/CSRF、最小请求、密钥和日志边界 |
| OPS-001—005 | model_call/analysis_run、trace_id、Token/费用元数据、无正文审计 |
| NFR-001/002/008 | 事务、幂等、租约、备份恢复演练和故障注入 |
| UX-R01—R12 | 状态分离、证据分辨率、时间字段、授权预览、风险确认和统一错误契约 |

## 十六、旧项目只读审计与迁移矩阵

### 16.1 已执行的审计范围

- 检查当前工作区根目录；
- 搜索常见后端、前端、数据库、依赖和配置文件类型；
- 搜索文档中是否存在旧项目路径、旧代码授权或迁移说明；
- 结果：**当前工作区只有 AGENTS.md、项目介绍和 docs/ 阶段文档；未发现旧代码、依赖清单、数据库或旧项目路径授权**。

因此本轮没有对任何外部目录进行搜索或读取，也没有可验证的旧模块行为、测试、依赖、安全问题或复用价值。以下矩阵是**目标架构的新模块建设矩阵**，不是对旧代码的 KEEP/REFACTOR 结论。

### 16.2 KEEP / REFACTOR / REPLACE / REMOVE / NEW 矩阵

| 旧模块/证据 | 决策 | 目标模块或动作 | 理由与前置条件 |
|---|---|---|---|
| 无旧代码证据：飞书接入 | **NEW** | `integrations/feishu` | 按 Q01 官方文档和实测从零实现；不得假设旧项目能力 |
| 无旧代码证据：记录/存储 | **NEW** | capture、source_record | 新模型要求记录版本、UTC+8、私密和删除边界 |
| 无旧代码证据：AI Workflow | **NEW** | fact/style/knowledge workflows | 旧提示词和输出结构未经授权与审计，不得复制 |
| 无旧代码证据：PromptRegistry | **NEW** | prompts + registry + SHA-256 | 满足 AGENTS.md 版本、校验和历史溯源 |
| 无旧代码证据：审核与档案 | **NEW** | review、archive、evidence | 候选/正式分离和精简版本策略是核心 |
| 无旧代码证据：知识库/人物 | **NEW** | knowledge、people、links | 防止外部摘抄混入人生事件，避免自动人物画像 |
| 无旧代码证据：导出/删除/备份 | **NEW** | data_lifecycle、tombstone | 旧项目是否满足 7 天备份和恢复重放未知 |
| 无旧代码证据：Web 工作台 | **NEW** | 响应式 Web UI | 按已确认 UX 和 PRD 页面职责实现 |
| 无旧模块可判定 | **KEEP：0 项** | — | 没有已审计代码，不能宣称保留 |
| 无旧模块可判定 | **REFACTOR：0 项** | — | 后续若复用，必须先有代码证据、测试和依赖审计 |
| 无旧模块可判定 | **REPLACE：0 项** | — | 不能为填矩阵而把未知旧实现标记为替换 |
| 无旧模块可判定 | **REMOVE：0 项** | — | 未发现需要删除的旧功能或数据；不会删除任何旧项目内容 |

### 16.3 后续授权旧项目的审计方法

若负责人以后提供明确路径和只读授权，再按以下顺序审计，且**先新架构、后判断复用**：

1. 只读盘点目录、提交历史状态、依赖清单、配置项和测试；不运行旧项目、不读取 `.env` 秘密、不复制真实数据；
2. 建立模块—PRD 映射，检查输入输出、数据所有权、权限、提示词来源、日志和外部服务；
3. 对每个模块给出：
   - **KEEP**：行为符合新边界、测试充分、依赖可维护，可直接保留；
   - **REFACTOR**：核心逻辑有价值，但需去框架耦合、补测试、改数据模型或安全边界；
   - **REPLACE**：实现不可靠、依赖过重、与新架构冲突或安全风险高，用新模块替代；
   - **REMOVE**：确认无需求、无数据价值且已有替代，经负责人批准后才可删除；
   - **NEW**：旧项目不存在的新能力；
4. 对涉及真实数据的旧库只统计结构，不读取私人正文；迁移前另行备份、脱敏演练和批准；
5. 未经明确授权，不复制旧项目专有提示词、密钥、素材或数据。

## 十七、待确认的架构问题与风险

| 编号 | 待确认/风险 | 当前处理 | 关闭时机 |
|---|---|---|---|
| ARCH-Q01 | 日级档案和单条档案的组合编辑是否符合真实写作习惯 | ADR-003 采用审核批次与档案范围分离，日视图聚合；不静默覆盖未纳入记录 | 可点击原型/SpecDD 评审 |
| ARCH-Q02 | SQLite 是否满足单用户 Worker、搜索和备份需求 | 作为阶段六重点验证候选，不预先选定 | 阶段六技术实验 |
| ARCH-Q03 | 飞书个人账号、事件方式、卡片、通知和深链接限制 | Adapter 隔离；UX-Q02 保留；不可用则回到负责人决策 | Q01/R1a 入口开发前 |
| ARCH-Q04 | 本地电脑是否能稳定接收飞书事件 | 比较长连接与公网回调；未核实前不承诺 | 阶段六部署选型 |
| ARCH-Q05 | Q10 是否要求数据库/备份/导出静态加密和应用锁 | 当前只承诺严格私密不外发；不宣称本地加密 | 安全规格和部署评审 |
| ARCH-Q06 | 删除后 WAL、临时草稿、导出临时文件和备份的实际清除 | 集成测试和文件/数据库检查必须验证，不只依赖 DELETE 语句 | DAT SpecDD/发布前 |
| ARCH-Q07 | 分析溯源元数据长期保留与“删除全部”如何兼容 | 不含正文，使用随机 ID；删除后的去关联和保留方式在 SpecDD 定义 | DAT/OPS SpecDD |
| ARCH-Q08 | 中文关键词搜索是否需要专门分词 | 先验证普通 LIKE/FTS 方案，不直接引入向量检索 | 阶段六搜索实验 |
| ARCH-Q09 | 模型结构化输出和供应商数据政策是否满足要求 | ModelGateway 可替换；Q15 未关闭前不发送真实内容 | 模型选型和评测前 |
| ARCH-Q10 | 备份恢复 RPO/RTO 尚无实测 | 不填写承诺值；首次隔离演练后报告 | R1a 发布前 |

## 十八、架构评审出口

负责人已于 2026-12-12 回复“评审点均同意”：

1. 同意“模块化单体 + Web/API + Worker + 单一数据库”的总体形态；
2. 同意 ADR-001—006，特别是审核批次/档案范围、当前正文不保留历史和删除清单设计；
3. 同意数据库逻辑实体和接口边界作为 SpecDD 输入；
4. 同意首版不引入微服务、消息中间件集群、向量库、GraphRAG 和自主工具循环；
5. 同意旧项目当前为“无代码可审计”，后续提供路径和授权后再做只读迁移评估；
6. 同意将 ARCH-Q01—Q10 带入阶段六或 SpecDD，而不是视为已经验证。

**架构 v1.0 已确认。阶段六技术方案对比见 [06-tech-selection.md](./06-tech-selection.md)；当前没有编写业务代码，也没有执行完整性能、安全或恢复测试。**

## 十九、R3 增量架构说明（2026-12-22，T27）

- 沿用 FastAPI + Jinja2 + SQLAlchemy 2.x + Alembic + SQLite，无新依赖、无前端框架、无新外部服务。
- 新增查询/展示/管理模块：`app/organize/query.py`（消息分类与整理列表）、`app/display/query.py`（每日小记/回忆拾取/知识只读搜索）、`app/biography/timeline.py`（年份时间线）；新增 Web 路由 `app/web/organize.py`、`display.py`、`manage.py`，并复用 `CaptureService`、`KnowledgeService`、`PersonService`、`IdentityService`、删除/导出服务。
- 数据层：Alembic `0024_r3_ia_foundation`（head）。`source_record.memory_category` 带 CHECK（含 `IS NOT NULL` 加固）与组合索引；知识类型三类 + `knowledge_tag_preset`；`person` 六个档案列。旧来源扩展列保留不删，降级只能近似映射。
- AI 链路：知识整理 Prompt **v5 active**（v4/v3 deprecated 保留回滚）/ schema `knowledge-suggestion-v2`，任务记录固定 Prompt 版本/sha；v4/v5 已完成真实配对复评，v5 类型/origin/来源 100%、新边界 42/42、CRITICAL=0，旧 K06 tags_any 词表差异经负责人接受，不继续优化；版本仍不可发布（NO-GO）。严格私密仍由 QueryPolicy/查询与服务层确定性排除。
- 安全：导出下载 POST+CSRF、GET 405；删除范围由 Web 层强制 `section`；隐私揭示走密码校验/失败锁定并仅本次响应返回正文；改密撤销其他会话、保留当前会话。
