# T27 R3：五板块页面信息架构与记录分类体系（增量 PRD / Spec）

- 日期：2026-12-22
- 状态：已实现并完成独立 QA + 真实 AI 配对评测（2026-12-22）；交付检查结论：**不可发布（NO-GO，含条件性通过项）**，AI 评测存在 K04 回归/K06 未解决，浏览器人工冒烟、本地旧库迁移、2 条环境冲突测试与性能基准未关闭；建议返回 AI Prompt 评估/优化阶段后再复验。版本记录见 [技术方案与版本记录](./T27-r3-incremental-tech-design.md) 与 [progress](../progress.md)。
- 版本：v1.0
- 关联 PRD：[03-PRD.md](../03-PRD.md) v1.0、第十七节 R3 增量需求、第十八节 R3 后需求池
- 依赖基线：commit `8998a43`（工作区基线清理完成，原 3 个未跟踪测试文档已按负责人要求删除）、Alembic head `0023_r2_d_biography`、全量回归 544 passed / 0 failed
- 过程声明：本轮是**跨层功能重构**（页面信息架构、数据迁移、知识 Prompt 新版本、安全配置、导出/删除/搜索边界），不满足场景快捷流程条件，采用 **SpecDD + TDD**（先规格、先失败测试、再实现、全量回归、独立 QA、更新文档）。本文件确认前不修改业务代码。
- 适用边界：本文件是 T27 本轮增量规格，不重写 PRD v1.0；未涉及的既有需求继续有效。既有安全边界（逐批模型授权、严格私密排除、预算上限、人工确认、CSRF/owner 校验、删除前备份、精简隐私保留）全部保留。

---

## 一、当前问题、用户场景与本轮目标

### 1.1 当前问题

1. **信息架构按技术对象堆叠，不按用户任务组织**：当前导航为 3 组 10 页（记录：今日/收件箱/搜索/日历；整理：人物/知识库/传记；数据：导出/删除数据/我的与安全）。用户要先理解"收件箱/日历/档案库/风格页/删除中心"等技术概念，才能完成"记录 → 整理 → 回看"。
2. **无法区分"每日小记"和"回忆拾取"**：`source_record.record_kind` 只有 `UNCLASSIFIED / MEMORY / KNOWLEDGE`，回忆拾取和每日小记同为 `MEMORY`，无法分别整理、展示、按类型删除。
3. **知识分类与来源字段过重**：知识现有 4 类（语录/个人经验/外部经验/书本摘抄），与用户要的 3 类（书籍摘抄/人生感悟/文案记录）不一致；来源要填 6 个字段（含版本、章节/页码、备注），摘抄负担过重。
4. **搜索、删除、日历入口位置不符合新流程**：全局搜索、全局删除中心、日历都从顶部导航进入；用户希望"搜索只在展示板块的三个部分各有各的按钮，删除只在整理板块的四个部分各有各的按钮"，日历入口价值低。
5. **人物只有姓名与状态**：无法补充性别、关系、生日、星座、性格、电话，也不能在没有人名提取候选时手工创建人物。
6. **传记缺少按年份串联与日期查找**：现有 Biography 仅支持手动选档案生成阶段长文，不能把全部已整理日记/回忆按年份串起来按日期查找。
7. **缺少隐私集中管理与登录密码管理**：无 STRICT 内容清单管理页；无修改密码界面（此前 D27 明确未做）；闲置锁默认 15 分钟过短。
8. **遗留页面与债务**：知识回填页独立存在；导出下载 GET 无 CSRF；R2-D 疏忽同步等 specs 文档；3 小时闲置锁需要同步配置、测试、文档。

### 1.2 用户场景

| 编号 | 场景 | 期望结果 |
|---|---|---|
| S1 | 记录当天发生的事 | 进入「记录-每日小记」，只写正文，保存后自动成为每日小记，不要求打标签分类 |
| S2 | 回想起过去发生的事 | 进入「记录-回忆拾取」，只写正文，保存后自动成为回忆拾取；日期、人物在整理阶段补充 |
| S3 | 记下摘抄、感悟、文案 | 进入「记录-知识目录」，只写正文；类型、标签、来源在整理阶段处理 |
| S4 | 飞书发来一段未分类文字 | 进入「整理-消息分类」，选择每日小记/回忆拾取/知识目录之一；分类后才能进入对应整理 |
| S5 | 整理每日小记 | 在「每日小记整理」调整正文、选择风格改写、提取人名到人物；可进入本板块专属风格页；可进入本板块限定范围的删除按钮 |
| S6 | 整理回忆拾取 | 在「回忆拾取整理」风格改写、补充/调整内容、补充年月日与人物、提取人名；有本板块专属风格页与删除按钮 |
| S7 | 整理知识目录 | 在「知识目录整理」把记录归到书籍摘抄/人生感悟/文案记录之一，选择固定标签或手工输入标签；书籍摘抄只填书名与作者（选填）；可删除本板块数据 |
| S8 | 管理人物 | 在「人生-人物」手工新建人物，补充性别/关系/生日/星座/性格/电话；确认 AI 人名候选；合并同名人物 |
| S9 | 回看人生 | 在「人生-传记」按年份浏览/按日期查找所有已确认的回忆与日记；继续查看/生成阶段传记草稿 |
| S10 | 只读查看与查找 | 在「展示-每日小记/回忆拾取/知识目录」各自搜索与筛选，只读，不出现修改/删除入口 |
| S11 | 管理数据与账号 | 管理板块包含导出、隐私管理（STRICT 清单/隐藏/查看/解除）、安全（修改登录密码、3 小时闲置锁说明） |

### 1.3 本轮目标

| 目标编号 | 目标 | 对应问题 |
|---|---|---|
| G-1 | 落地五板块导航与页面归位：记录、整理、人生、展示、管理；旧入口按兼容规则重定向或移除 | 1 |
| G-2 | 建立三类记录基座：`每日小记 / 回忆拾取 / 知识目录`，来源记录新增子类型字段 | 2 |
| G-3 | 消息分类页将未分类记录分为三类，之后进入对应整理 | 2、4 |
| G-4 | 三个整理板块页与各自的风格页、人名提取、日期/人物补充、删除入口 | 4、8 |
| G-5 | 知识目录只保留三类；书籍摘抄来源只保留书名/作者（选填）；固定标签下拉+手工输入；Prompt v4/新 schema | 3 |
| G-6 | 展示板块三个只读页，各自拥有搜索，不提供写入入口 | 4 |
| G-7 | 人生板块：人物档案字段扩展+手工新建；传记按年份串联+按日期查找 | 5、6 |
| G-8 | 管理板块：导出（含人物资料、下载改 POST+CSRF）、隐私管理、安全（改密+3 小时闲置锁） | 4、7、8 |
| G-9 | 删除按钮下放到整理板块四个部分并限定板块范围；保留安全删除流程 | 4 |
| G-10 | 移除日历独立入口、全局搜索入口、知识回填页；保留授权预览、任务页、记录详情作为内部流程页 | 4、8 |

---

## 二、功能范围与非目标

### 2.1 本轮范围（新增 / 修改 / 移除）

| 编号 | 事项 | 类型 | 说明 |
|---|---|---|---|
| R-1 | 五板块导航与路由归位 | 修改 | `shell.html` 改为五组；新增板块路由；旧路由重定向/移除 |
| R-2 | `source_record.memory_category` 子类型字段 | 新增 | 值 `DAILY_NOTE / RECALL`；`MEMORY` 必须二选一，其余为空；Alembic 0024 |
| R-3 | 记录三入口 | 新增 | 每日小记（`/`）、回忆拾取（`/record/recall`）、知识目录（`/record/knowledge`）；记录时只收正文+严格私密 |
| R-4 | 消息分类页 | 修改 | 原 `/inbox` 改为 `/organize/classify`；分成三类；无 AI 操作；默认仅未分类 |
| R-5 | 每日小记整理页 + 专属风格页 | 新增/修改 | `/organize/daily`、`/organize/daily/styles`；复用现有编辑、fact/人名提取、风格授权流程 |
| R-6 | 回忆拾取整理页 + 专属风格页 | 新增/修改 | `/organize/recall`、`/organize/recall/styles`；含日期/人物补充入口、本板块删除 |
| R-7 | 知识目录整理页 | 修改 | `/organize/knowledge`：三类分类、标签预设+手输、书籍来源仅书名/作者、AI 建议、删除、整合原知识回填 |
| R-8 | 知识三类枚举 + 数据迁移 | 修改 | `BOOK_EXCERPT / LIFE_INSIGHT / COPYWRITING`；旧四类按批准映射迁移并废弃 |
| R-9 | 书籍摘抄来源精简 | 修改 | 表单/展示/UI 只保留 `source_title`（书名）与 `source_author`（作者），选填；旧列保留不删 |
| R-10 | 固定知识标签词表 | 新增 | 新表 `knowledge_tag_preset` + 迁移种子数据；下拉多选 + 手工输入 |
| R-11 | 展示板块三只读页 | 新增 | `/display/daily`、`/display/recall`、`/display/knowledge`；各页独立搜索/筛选；无写操作 |
| R-12 | 人生-人物档案扩展与手工新建 | 新增 | `Person` 新增 gender/relationship/birthday/zodiac/personality/phone；手工创建；字段编辑 |
| R-13 | 人生-传记年份时间线 | 新增 | `/life/biography` 增加按年份分组与日期查找已确认档案；保留现有传记草稿功能 |
| R-14 | 管理-导出归位与增强 | 修改 | 导出归入管理板块；ZIP 增加关联人物资料（含手机号）；下载 GET 改 POST+CSRF |
| R-15 | 管理-隐私 | 新增 | `/manage/privacy`：STRICT 清单、默认隐藏正文、密码二次查看、解除 STRICT 确认 |
| R-16 | 管理-安全 | 新增 | `/manage/security`：修改登录密码；3 小时（10800 秒）闲置锁说明与默认值 |
| R-17 | 闲置锁 15 分钟 → 3 小时 | 修改 | `idle_lock_seconds` 默认 900→10800；测试/文档/`.env.example`/决策记录同步 |
| R-18 | 删除入口下放 | 修改 | 移除全局删除导航；整理四页各自「删除数据」按钮 → `/deletions?section=...` 范围限定 |
| R-19 | 移除独立日历、全局搜索、知识回填页 | 移除/重定向 | `/calendar`→`/display/daily`；`/search`→`/display/daily`（保留 q）；`/knowledge/backfill` 路由/模板/入口删除（404）；回填能力并入知识目录整理 |
| R-20 | 授权预览、任务页、记录详情保留 | 保留 | 不删除；改为整理流程内部页面，不作为独立导航入口（见 4.3） |
| R-21 | Prompt v4 / schema v2（知识） | 修改/新增 | 新知识三类 + source 仅 title/author；新建 `memory.knowledge.organize.v4.md`、`knowledge-suggestion-v2` |
| R-22 | 文档同步 | 修改 | T26 AC-5 偏离说明同步；PRD/UX/README/User Guide/测试计划/进度同步；更新 decision-log |

### 2.2 非目标（本轮明确不做）

| 编号 | 不做 | 理由 |
|---|---|---|
| N-1 | 数据库/备份/导出静态加密、独立私密空间、隐藏入口、生物识别 | 既有 Q10 边界不变；本轮隐私管理只做 STRICT 清单与查看控制 |
| N-2 | 自动合并人物、自动推断性格/关系/亲密度 | PER-002 不变；人物档案字段由用户手工填写 |
| N-3 | AI 自动为用户补写原文没有的事实细节（若 Q3 确认放宽，需另立决策与 Prompt 规格） | 与 D11 / STY-002 / STY-004 冲突，不能擅自改变 |
| N-4 | 自动按年份生成传记、多阶段自动拼接、传记自动修订 | 沿用 R2-D 手动触发规则；年份时间线只读展示 |
| N-5 | 标签预设词表的后台管理界面 | 本轮词表由迁移/配置维护，避免额外后台 |
| N-6 | 删除授权预览页、任务页、记录详情页 | 涉及外部模型授权、预算、审计、原文追溯，属安全边界（见 4.3） |
| N-7 | 多用户、权限组、云部署、GitHub push、发布 tag | 不属于本轮功能范围 |
| N-8 | 新风格 Prompt、FACT/STYLE/Biography Prompt 改动 | 本轮只新增知识 Prompt v4；其余 Prompt 保持 active 版本与 hash 不变 |
| N-9 | 语音/图片/OCR/多端同步/飞书知识库同步/GraphRAG 自动问答 | 既有 PRD 后置项，与本轮信息架构无关 |
| N-10 | 未验证性能数字承诺、未批准的真实模型批量评测 | 无基线时先测量并报告；真实调用先报预算获批 |
| N-11 | 自动将手工输入标签加入固定词表 | 避免手输一次就污染固定下拉；见 Q4 |
| N-12 | 修复历史遗留的知识 v3 盲评、Worker 真实 DB E2E、飞书 G-B（本轮仅保留为已知待办） | 用户本轮确认目标为 P0-P2 信息架构相关；不借机扩大范围 |

---

## 三、信息架构、路由与页面归属

### 3.1 五板块导航（桌面侧栏 + 移动底部）

禁止在导航添加小图标（用户既有规则）。分组与子项如下：

| 板块 | 子项 | 路由 | 说明 |
|---|---|---|---|
| 记录 | 每日小记 | `/` | 原今日记录页改造；只收正文+严格私密 |
| 记录 | 回忆拾取 | `/record/recall` | 新记录页 |
| 记录 | 知识目录 | `/record/knowledge` | 只记录原文，不选类型/标签/来源 |
| 整理 | 消息分类 | `/organize/classify` | 原收件箱；只做三类分类 |
| 整理 | 每日小记整理 | `/organize/daily` | 汇总每日小记整理入口、风格入口、人名提取、删除入口 |
| 整理 | 回忆拾取整理 | `/organize/recall` | 汇总回忆整理入口、事件时间/人物补充、风格入口、删除入口 |
| 整理 | 知识目录整理 | `/organize/knowledge` | 分类三类、标签、来源、AI 建议、整合回填、删除入口 |
| 人生 | 人物 | `/life/people` | 原人物页扩展 |
| 人生 | 人生传记 | `/life/biography` | 原传记页扩展年份时间线 |
| 展示 | 每日小记 | `/display/daily` | 只读 + 本页搜索 |
| 展示 | 回忆拾取 | `/display/recall` | 只读 + 本页搜索/事件日期筛选 |
| 展示 | 知识目录 | `/display/knowledge` | 只读 + 本页搜索/类型/标签筛选 |
| 管理 | 导出 | `/exports`（沿用） | 既有导出路由，导航归入管理 |
| 管理 | 隐私 | `/manage/privacy` | 新增 |
| 管理 | 安全 | `/manage/security` | 新增 |

移动底部导航 5 个板块入口，分别指向各板块首个页面（记录 `/`、整理 `/organize/classify`、人生 `/life/people`、展示 `/display/daily`、管理 `/exports`），无图标。

### 3.2 旧路由与页面兼容映射

| 旧路由/页面 | 本轮处理 | 理由 |
|---|---|---|
| `/inbox` | 303 → `/organize/classify`（保留安全 GET 参数，不支持参数可丢弃） | 导航改名兼容旧链接 |
| `/calendar` | 303 → `/display/daily` | 移除独立日历入口；按日期查看在展示页 |
| `/search` | 303 → `/display/daily?q=<q>`（其余旧筛选参数丢弃） | 全局搜索移除；三展示页各自搜索 |
| `/styles` | 303 → `/organize/daily/styles` | 风格页拆到每日小记/回忆拾取各自板块 |
| `/knowledge` | 303 → `/organize/knowledge` | 原知识库归位为整理页 |
| `/knowledge/backfill`（GET/POST、模板） | **删除**；直接访问 404；回填能力并入 `/organize/knowledge` | 负责人明确删除知识回填页 |
| `/people` | 303 → `/life/people` | 人生板块归位 |
| `/biography` 及子路由 | 路径保留，导航归入人生；可直接访问 | 既有传记生成/审核功能不变，减少回归 |
| `/settings` | 303 → `/manage/security` | 管理板块归位 |
| `/settings/privacy` | 303 → `/manage/privacy` | 边界说明并入隐私管理页 |
| `/library`、`/days/{date}`、`/days/{date}/compare`、`/reviews/{id}`、`/archives/{id}`、`/records/{id}` | 保留为内部/详情页；导航不再直链全局入口（按需由整理/展示页链接） | 支持既有审核、日视图、档案只读详情与编辑流程 |
| `/analysis/grants/*`、`/analysis/jobs/*` | 保留原路径，仅从整理页进入 | 授权/任务安全流程 |
| `/deletions*` | 保留原路径，新增 `section` 限定；不再出现在顶部导航 | 安全删除流程 |
| `/exports*` | 保留 | 管理-导出复用 |
| `/historical...`（无） | 无变更 | — |

### 3.3 关于授权预览页、任务页、记录详情页的结论

负责人询问"授权预览和任务页是做什么的？可以删除吗？记录详情是做什么的？可以删除吗？"

1. **授权预览页（`/analysis/grants/new`、`/preview`、`/{id}`）**：在任何外部模型调用前，让用户核对本次处理的记录范围、动作（事实/风格/知识）、风格与来源、严格私密排除数量、模型/预算/过期时间，并显式确认创建任务。它是 PRD SEC-001/002、ORG-001、D3、Q02、Q07 和既有 v0.2 精确审批链的落点。**不能删除**；删除会绕过逐批授权、预算与安全范围复核。
2. **任务页（`/analysis/jobs/{id}`）**：展示排队/运行/成功/失败/未知/预算不足/安全阻断的真实状态、每条记录的原话与候选入口、结算与失败原因。**不能删除**；删除会丢失失败可观察性、未知不重放与人工核对入口（ORG-003、D35、V02-IMPL-10）。
3. **记录详情页（`/records/{id}`）**：展示原话、记录日/接收时间/事件时间/来源/版本，提供"修改正文需二次确认"、"分类/隐私/事件时间元数据修改"和"删除本记录"入口。它是原文唯一追溯页，也是整理补充年月日和人物的落点。**不能删除**；保留为内部页，由整理/展示相关入口进入，不占顶部导航。
4. **知识回填页（`/knowledge/backfill`）**：负责人明确删除独立页面；其"为已有 KNOWLEDGE 记录补建 KnowledgeItem"的能力并入 `/organize/knowledge` 列表（对没有 KnowledgeItem 的 KNOWLEDGE 记录显示"待分类/待建知识条目"并提供分类表单），因此删除页面不丢失数据能力。

---

## 四、数据模型与迁移（Alembic 0024）

### 4.1 `source_record.memory_category`

| 项 | 规则 |
|---|---|
| 字段 | `memory_category`，`String(16)`，nullable=True |
| 取值 | `DAILY_NOTE`（每日小记）、`RECALL`（回忆拾取）；`UNCLASSIFIED`/`KNOWLEDGE` 必须为 `NULL` |
| 约束 | 新 CheckConstraint：`(record_kind='MEMORY' AND memory_category IN ('DAILY_NOTE','RECALL')) OR (record_kind<>'MEMORY' AND memory_category IS NULL)`；写入时服务层同步校验 |
| 历史回填 | 现有 `record_kind='MEMORY'` 的记录在迁移中统一回填为 `DAILY_NOTE`（推荐默认；若 Q2 选择其他规则，以确认结果为准）；`UNCLASSIFIED`/`KNOWLEDGE` 保持 NULL |
| 索引 | 新增 `(owner_id, record_kind, memory_category, deleted_at, record_date)` 或等价组合索引，支持整理页/展示页按子类筛选 |
| 兼容 | 现有 `record_kind` 三值保留不变；授权快照、删除、导出、审计如引用类型，需带上 memory_category 元数据（不存正文） |
| 降级 | downgrade 删除索引与列；不得破坏原 `record_kind` 值 |

### 4.2 知识三类枚举

| 项 | 规则 |
|---|---|
| 新枚举 | `KNOWLEDGE_TYPES = ("BOOK_EXCERPT", "LIFE_INSIGHT", "COPYWRITING")`，中文标签：书籍摘抄、人生感悟、文案记录 |
| 归属属性 | `BOOK_EXCERPT`/`COPYWRITING` → `EXTERNAL_CONTENT`；`LIFE_INSIGHT` → `PERSONAL_SUMMARY` |
| 迁移映射（待 Q1 确认） | 旧 `BOOK_EXCERPT`→`BOOK_EXCERPT`；旧 `PERSONAL_EXPERIENCE`→`LIFE_INSIGHT`；旧 `QUOTE`→`COPYWRITING`；旧 `EXTERNAL_EXPERIENCE`→`COPYWRITING`（推荐默认） |
| 迁移范围 | `knowledge_item.knowledge_type`、`knowledge_suggestion.suggested_type`、相关 CheckConstraint/枚举常量/UI 标签/提示词契约；旧 `suggested_origin` 按新映射保持一致（`LIFE_INSIGHT` 必须 `PERSONAL_SUMMARY`，其余 `EXTERNAL_CONTENT`） |
| 旧数据兼容 | 旧 `knowledge_item` 的 `source_reference / source_version / page_or_location / source_note` 列保留不删、不强制清空；新界面只展示/编辑 `source_title`、`source_author`；旧 `source_json` 中多余键在读取时忽略 |
| 旧值拒绝 | 新录入、AI 新输出和标签/建议表单不得再接受 4 个旧枚举值；服务层返回明确错误 `KNOWLEDGE_TYPE_INVALID`（或既有错误码） |
| 降级 | downgrade 将三类映射回旧四类（`LIFE_INSIGHT`→`PERSONAL_EXPERIENCE`，`COPYWRITING`→`QUOTE`，`BOOK_EXCERPT` 不变）；迁移前若出现既有 business 不支持的数据，采用安全停用/人工确认策略，不静默丢数据 |

### 4.3 人物档案字段

`Person` 新增可空列（不新建独立 profile 表，减少联表复杂度）：

| 字段 | 类型/长度 | 规则 |
|---|---|---|
| `gender` | String(16) nullable | 只接受 `MALE` / `FEMALE` / `OTHER` 或空；UI 标签男/女/其他/未填写 |
| `relationship` | String(100) nullable | 跟我的关系，自由文本（如母亲、朋友、同事） |
| `birthday` | String(20) nullable | 生日，自由文本（如 `1990-05-01`、`只知道 5 月`），不做日期解析/排序依赖 |
| `zodiac` | String(20) nullable | 星座，自由文本，不自动根据生日推算 |
| `personality` | String(500) nullable | 性格描述，用户手工填写；系统不自动推断 |
| `phone` | String(50) nullable | 电话，自由文本；按负责人确认可进入导出 ZIP 与全库备份 |

规则：
- `display_name` 作为"名字"，沿用现有 max_length=100；手工创建人物时必填。
- 字段均为选填，空字符串按 NULL 归一化；超长/非法 gender 返回 400/422 与字段提示。
- 手工创建人物状态为 `CONFIRMED`，`confirmed_at=now()`，`canonical_person_id` 继续为空；同名允许创建但提示"已有同名人物，不会自动合并"。
- 所有字段编辑和新建需 CSRF、owner 校验；跨 owner 拒绝且不泄露存在性。
- 既有 AI 人名候选、确认/改名/合并/撤销/解除关联流程不变；人员字段不参与 AI Prompt，不提供给模型，除非用户已在导出中确认范围。

### 4.4 固定知识标签词表

| 项 | 规则 |
|---|---|
| 新表 | `knowledge_tag_preset`：`id`(UUID PK)、`owner_id`(FK app_user)、`name` String(50) 非空、`created_at`、唯一约束 `(owner_id, name)`；可选 `sort_order` 默认 0 |
| 初始数据 | 迁移中从现有 `knowledge_tag`（`status='CONFIRMED'`）按 `owner_id, trim(name)` 去重生成种子；去空白为空者跳过；空库结果为空 |
| 使用 | 「知识目录整理」标签输入：预设多选下拉（可无选择）+ 手工输入（逗号分隔）；两者合并、去重、沿用既有标签长度/数量校验；均写入 `KnowledgeTag(status='CONFIRMED', origin='USER')` |
| 手工标签 | 手工输入只对当前知识条目生效，不自动加入 `knowledge_tag_preset`（见 Q4） |
| 管理界面 | 本轮不新增预设词表管理 UI；词表由迁移种子与配置维护 |
| AI 标签 | AI 候选标签仍走现有 CANDIDATE→确认/拒绝流程，不因固定词表跳过人工确认 |

### 4.5 迁移与数据完整性要求

- 新增 Alembic 0024（可拆 0024/0025，但 head 必须唯一且升级/降级可重复验证）。迁移必须覆盖：
  1. `source_record.memory_category` 加列、回填、约束、索引；
  2. `knowledge_item` / `knowledge_suggestion` 的枚举迁移与新 CheckConstraint（SQLite 需 `batch_alter_table` 重建表并校验外键）；
  3. `person` 新增 6 列（默认 NULL）；
  4. `knowledge_tag_preset` 建表与种子数据；
  5. 备份 `CURRENT_REVISION` 与相关测试中的版本断言同步到新 head；新库 `upgrade head`、`alembic check` 无漂移。
- 迁移不得修改/删除原话正文；不得删除人物/知识/档案行；旧列保留。
- 新旧数据必须保持 owner 隔离；迁移只处理既有数据，不新增 owner。
- 若 Q1/Q2 映射未确认，不得先运行迁移到正式/演示数据库；仅可在隔离临时库验证。

---

## 五、功能规格（流程、规则、输入输出、异常）

### 5.1 记录板块（每日小记 / 回忆拾取 / 知识目录）

#### 范围与规则
- 三个页面共享现有捕获服务的安全语义：原文逐字保存；CSRF、30 分钟表单键/幂等、最大字符数配置（默认 20,000，与既有 CAP-007 一致）、UTF-8、记录日按 UTC+8。
- **输入**：正文 `text`（必填、去首尾空白后非空、≤ max_chars）、严格私密勾选 `strict`（可选）。不提供类型（页面按钮即类型）、标签、来源、事件时间、AI 操作。
- **输出与落库**：
  - `/`（每日小记）POST `/records`：`record_kind='MEMORY'`, `memory_category='DAILY_NOTE'`；成功后回到每日小记页提示已保存，记录出现在「整理-每日小记整理」和「展示-每日小记」。
  - `/record/recall`（回忆拾取）：`record_kind='MEMORY'`, `memory_category='RECALL'`；成功提示可去回忆整理补充日期与人物。
  - `/record/knowledge`（知识目录）：`record_kind='KNOWLEDGE'`, `memory_category=NULL`；**不创建 KnowledgeItem**；提示去「整理-知识目录整理」分类/贴标签。
- 严格私密仅设置 `privacy_level='STRICT'`；仍保存原文，不发送外部模型；记录页提示不承诺本地加密。
- 飞书入口保持不变：消息仍默认 `UNCLASSIFIED` 进入「整理-消息分类」。Web 三入口创建的记录不再进未分类队列。

#### 异常与安全边界
- 空正文/纯空白/超长 → 400 可理解错误，不保存、不截断；CSRF/表单键失效 → 403/422；幂等重放返回首次结果不产生重复记录。
- 不信任前端隐藏字段：服务端按目标路由强制写入对应 `record_kind/memory_category`；拒绝客户端提交其他类型覆盖。
- 记录页不调用模型、不外发、不写入日志正文。

#### 测试设计（TDD 先行）
- 正常：三入口分别创建并返回正确类型/子类型；空白、超长边界；严格私密；幂等重放；记录列表只出现对应页面。
- 失败：CSRF 失效、表单键过期、跨 owner 伪造、数据库异常回滚不留下半条记录。
- 兼容：飞书捕获仍 `UNCLASSIFIED`；旧 `/records` 默认行为测试按新规则更新。

### 5.2 整理-消息分类（`/organize/classify`）

#### 范围与规则
- 默认列表：`record_kind='UNCLASSIFIED'` 且未删除、按 `received_at` 倒序分页；支持筛选「全部类型/未分类/每日小记/回忆拾取/知识目录」、隐私、记录日（边界从简，仅保留既有筛选能力中与分类相关部分）。
- 每条记录提供三个分类按钮/表单：每日小记（`MEMORY/DAILY_NOTE`）、回忆拾取（`MEMORY/RECALL`）、知识目录（`KNOWLEDGE/NULL`）。
- 输入：`record_id`、`target`（三选一）、`expected_version`、`csrf_token`。
- 输出：更新 `record_kind/memory_category/version`（沿用 `CaptureService.update_metadata` 的版本 CAS 与审计白名单：仅类型/版本，不存正文）；成功后默认未分类列表移除该记录；可切到「全部类型」查看并重新分类。
- 知识目录已有 `KnowledgeItem` 的记录：不得改出 `KNOWLEDGE`（沿用既有 `KNOWLEDGE_RECORD_IS_MEMORY`/禁止转化规则），返回 409/400 可理解提示；要移出必须先删除知识条目（通过知识目录整理的删除按钮）。
- 分类不会自动生成 KnowledgeItem、不会自动触发 AI；分类后进入对应整理页才可整理。
- 页面提供「删除数据」按钮 → `/deletions?section=unclassified`。

#### 异常/安全边界
- 跨 owner / 不存在记录 → 404/403 不泄露；版本冲突 409 并刷新提示；CSRF 403；旧页面 `/inbox` 仅做 303 重定向。
- 重分类（已分类记录切到另一类）允许，沿用版本与约束；不得改原文，不删除已有候选/档案（仅影响后续整理与展示归类）；若已有知识条目按上述禁止。

#### 测试设计
- 正常：三类各分类成功、默认列表消失、全部类型可见；重新分类；筛选；删除按钮进入限定删除。
- 边界：空页面、分页、版本并发冲突、已有 KnowledgeItem 的记录禁止改回记忆。
- 失败：CSRF、跨 owner、非法 target、不存在 record_id。

### 5.3 整理-每日小记整理（`/organize/daily` + `/organize/daily/styles`）

#### 范围与规则
- 列表：仅 `record_kind='MEMORY' AND memory_category='DAILY_NOTE'` 未删除记录；按记录日分组/筛选，显示状态（未整理原话/待核对/已确认等）与原话摘要；不提供全局关键词搜索（搜索只在展示板块）。
- 入口与动作：
  1. **调整内容**：链接到既有 `/records/{id}/edit` 两步确认流程（预览→确认）；不保留旧完整正文，正文版本/内容哈希递增；相关旧候选/人物提及按既有规则标为需重新核对（STALE）。
  2. **整理事实/人名（人名提取）**：选择本页记录发起既有 `FACT_EXTRACT` 授权流程（`/analysis/grants/new`→`/preview`→确认→任务页），不新增 Prompt；由既有 Workflow 生成事实候选与 `PersonMention`。用户到「人生-人物」确认候选后才归入对应人物；同名不自动合并（PER-002）。整理页提供"去确认人物"链接。
  3. **风格改写**：选择记录、风格（现有 8 种 active 风格）、来源（原话/当前确认版档案）发起既有 `STYLE_REWRITE` 授权流程；严格私密记录不可选/服务端排除；生成后到本板块专属风格页处理。
  4. **专属风格页 `/organize/daily/styles`**：复用现有风格候选列表/编辑/采用到审核草稿/丢弃/历史逻辑，仅展示来源记录属于每日小记的候选；旧批次保留并提示；不提供回忆拾取候选。
  5. **查看/核对候选**：复用 `/reviews/{id}`、`/days/{day}/compare` 审核流程；不绕过人工确认。
  6. **删除数据**：`/deletions?section=daily`（范围仅每日小记）。
- 输入/输出：列表筛选 GET（date/status）；分类/编辑/授权沿用既有表单字段与 CSRF；不改任何已有安全字段语义。

#### 异常与安全边界
- 禁止在整理页内直接"一键调用模型"：所有 AI 调用必须经授权预览与确认；无授权/过期/版本变化/STRICT → 阻断/排除。
- 跨板块候选不显示；直接访问其他板块风格候选操作仍须 owner+候选归属校验（只有本板块页面过滤；不改变候选实际归属）。
- 原话编辑后旧候选/提及 STALE 沿用既有规则，不自动确认。

#### 测试设计
- 正常：仅每日小记出现；本板块风格页仅显示 daily 候选；编辑后版本递增；FACT 人名候选→人物确认；删除按钮进入 daily 限定范围。
- 边界：空列表、无候选出口、旧候选历史、严格私密不可选。
- 失败：跨 owner/CSRF/未授权模型调用/过期授权/过期版本。

### 5.4 整理-回忆拾取整理（`/organize/recall` + `/organize/recall/styles`）

#### 范围与规则
- 列表：仅 `record_kind='MEMORY' AND memory_category='RECALL'`；显示事件时间（原样：未知/年份/月/日/年龄段/模糊）和记录日；可按记录日/事件时间显示排序，不改变事件时间语义（D16）。
- 动作：
  1. **风格改写 + 专属风格页**：同 5.3 的授权流程与 `/organize/recall/styles`，仅显示回忆拾取来源候选。
  2. **调整内容 / 详细补充内容**：用户可手工编辑正文（既有两步确认）；"详细补充"在 Q3 确认前**仅允许用户手工补充**，AI 风格改写仍遵守 D11/STY-002 不新增事实；不得用风格改写偷偷补写原文没有的细节。
  3. **补充年月日**：链接到 `/records/{id}` 元数据表单，填写既有 `event_time_precision/value/text`；校验规则沿用 UNKNOWN/YEAR/MONTH/DATE/AGE_RANGE/FUZZY。补充后展示页可按回忆日期（事件时间）查找。
  4. **补充人物 / 人名提取**：同 5.3 的 `FACT_EXTRACT` + 人物候选确认流程；归入人物后按 PER-001/002 处理；不自动推断关系/性格（新人员档案字段由用户手工填写）。
  5. **查看/核对候选**：沿用既有审核流程；回忆事件时间与记录日分开显示。
  6. **删除数据**：`/deletions?section=recall`（范围仅回忆拾取）。
- 输入/输出：正文、事件时间元数据、授权/审核表单沿用既有字段；新增记录子类型仅用于筛选和展示，不改变事实/风格候选字段。

#### 异常与安全边界
- 事件时间未填或模糊不影响保存与整理；不得用记录日替代未知事件日（D16）。
- 严格私密排除、逐批授权、版本校验、跨 owner 拒绝与 5.3 相同。
- Q3 若批准 AI 扩写新增细节，必须另立 Prompt 版本、评测与安全边界，不在本轮默默放宽。

#### 测试设计
- 正常：回忆列表、事件时间编辑、日期筛选、风格/人名提取、删除范围。
- 边界：未知/模糊时间展示与筛选、手动补充正文（无 AI 新事实）、跨日补记记录日≠事件日。
- 失败：非法日期格式、未授权调用、跨 owner、CSRF、版本冲突。

### 5.5 整理-知识目录整理（`/organize/knowledge`）

#### 范围与规则
- 列表范围：owner 未删除的 `record_kind='KNOWLEDGE'` 记录及其 `KnowledgeItem`（如有）；**没有 KnowledgeItem 的 KNOWLEDGE 记录也显示**，标记"待分类/待建知识条目"，用于替代被删除的回填页；点击/表单完成分类后创建 KnowledgeItem（`review_status='CONFIRMED'`、`source_status` 按来源填写情况）。
- 分类：只提供三类：书籍摘抄（`BOOK_EXCERPT`）、人生感悟（`LIFE_INSIGHT`）、文案记录（`COPYWRITING`）；`origin_class` 按类型自动推导（人生感悟→个人总结；其余→外部内容），若用户可改也仅接受与类型一致的值。旧 4 类值不再接受。
- 来源（仅书籍摘抄显示）：
  - `source_title`（书名，选填，≤300）、`source_author`（作者，选填，≤200）；不填写视为未知，不猜测、不联网考证（D13/KNW-002 更新）。
  - 不显示/不提交 reference/version/location/note；旧库列保留兼容但新界面不展示、不作为必填。
- 标签：
  - 预设标签：从 `knowledge_tag_preset` 读取，下拉/多选（无预设则空）；
  - 手工输入：文本输入，逗号分隔，最多沿用现有标签长度 50/数量校验；与预设合并去重后写入 `KnowledgeTag(status='CONFIRMED', origin='USER')`；
  - 标签不能为空也可以：无标签合法；
  - AI 候选标签仍走现有确认/拒绝，不因词表跳过人工。
- AI 知识建议：
  - 发起既有 `KNOWLEDGE_ORGANIZE` 授权流程；Worker 使用 `memory.knowledge.organize.v4` + `knowledge-suggestion-v2`；输出仅新三类、source 仅 title/author；
  - 建议不会自动保存，仍需用户接受/修改/拒绝/稍后（D14）；旧建议已迁移/按新三类显示。
- 关联与相似提示：保留现有"用户明确关联已确认当前档案"、"规范化精确相似提示"、"只提示不自动合并"规则（KNW-004/006、D15）；只按新类型展示。
- 删除数据：`/deletions?section=knowledge`（范围仅 KNOWLEDGE 记录；删除记录会按既有规则清理其 KnowledgeItem、标签、事件关联、相似/建议并保留审计）。
- 原知识库列表的只读查找功能迁移到「展示-知识目录」；整理页保留管理操作但没有全局搜索框（可使用类型/日期/状态筛选）。

#### 异常与安全边界
- 新建/编辑知识条目不修改原文（D12/KNW-001）；原文修改只在记录详情走两步确认。
- 已有 KnowledgeItem 的记录不能改成记忆/未分类（沿用既有阻断）；类型/来源/标签长度非法、无 owner、CSRF、过期 form_key 返回可理解错误。
- 旧枚举值、旧四类 AI 建议不可新写入；迁移/读取旧 `source_json` 多余键时忽略而不报错崩溃。
- 知识详情/关联导出规则保留：只随选定来源记录导出，不主动全库附加（D33/T23）。

#### 测试设计
- 正常：无 KnowledgeItem 的 KNOWLEDGE 记录分类并创建条目；三类各自保存/修改；书籍摘抄仅书名作者；其他类型不显示来源；预设标签+手工标签保存；AI 建议 v2 接受/拒绝；删除范围。
- 边界：来源全空合法；只填书名/只填作者；预设词表为空；手工标签重复/空白/超长；旧四类拒绝；旧记录的 legacy source 字段仍可读取不崩溃。
- 失败：非法类型、跨 owner、CSRF、重复创建条目、已有条目的来源改回记忆、删除越界。

### 5.6 删除入口下放与范围限定（四部分各有各的删除按钮）

#### 范围与规则
- 移除顶部导航的「删除数据」；在 `/organize/classify`、`/organize/daily`、`/organize/recall`、`/organize/knowledge` 各提供「删除数据」按钮，分别指向 `/deletions?section=unclassified|daily|recall|knowledge`。
- `section` 与服务端强制 scope：

| section | 允许删除的源记录 | 允许 mode | 范围 scope | 说明 |
|---|---|---|---|---|
| `unclassified` | `record_kind='UNCLASSIFIED'` | 仅 `RECORD` | `DAY` / `RECORDS` / `ALL`（仅限本 section 的 ALL） | 未分类原始记录及关联；`ARCHIVE` 拒绝 |
| `daily` | `record_kind='MEMORY' AND memory_category='DAILY_NOTE'` | `RECORD` / `ARCHIVE` | `DAY` / `RECORDS` / `ALL`（仅限本 section） | 沿用现有 RECORD=原话+关联，ARCHIVE=仅当前正式档案 |
| `recall` | `record_kind='MEMORY' AND memory_category='RECALL'` | `RECORD` / `ARCHIVE` | 同上 | 同上 |
| `knowledge` | `record_kind='KNOWLEDGE'` | 仅 `RECORD` | 同上（仅限本 section） | 删除会连带 KnowledgeItem、标签、事件关联、相似/建议（沿用现有删除清理）；`ARCHIVE` 拒绝 |

- 任何请求中的 `record_ids`、`record_day` 展开结果若包含不属于该 section 的记录 → **整体拒绝**（400/403，不执行部分删除），返回不泄露其他记录内容的提示；服务端不得只靠前端过滤。
- 保留现有安全删除流程：先预览（条数/档案数/警告）→ 创建删除前备份（高影响操作前备份，沿用 DAT-002/003）→ 确认页（scope=ALL 需输入"删除全部"确认短语）→ 幂等键 → 删除清单 JSONL → 成功/失败提示。不得因为"按板块删除"放宽备份/确认/幂等。
- 预览区明确显示当前板块和范围；页面上说明旧备份/WAL/外部副本不在立即彻底擦除承诺内（沿用旧文案边界）。
- 旧 `/deletions` 无 section 参数访问：返回 400/或重定向到整理入口（建议 400 提示"请从整理板块的删除按钮进入"），不提供跨板块一键删除；该行为作为 AC 验证。

#### 异常与安全边界
- 非法 section → 400；跨板块 ID → 拒绝；缺少 CSRF → 403；备份失败 → 阻断删除；确认短语错误/幂等重放不重复删除；跨 owner 不可见。
- 删除后当前界面/展示页/搜索/导出不再显示；旧备份清理与防复活规则沿用（T14/T15）。

#### 测试设计
- 正常：四板块按钮进入对应 section；各 scope 预览/确认删除成功；daily/recall 的 ARCHIVE 模式保留原话。
- 边界：ALL 仅清空本 section；确认短语；幂等重放。
- 失败：传入其他板块 record_id 整批拒绝；knowledge/unclassified 走 ARCHIVE 拒绝；无 section 拒绝；备份失败不删。

### 5.7 人生-人物（`/life/people`）

#### 范围与规则
- 在现有候选确认/改名/忽略/稍后/合并/撤销/解除来源/按记录日筛选基础上，新增：
  1. **手工新建人物**：表单字段 `display_name`（必填≤100）、`gender`（可选）、`relationship`（≤100）、`birthday`（≤20）、`zodiac`（≤20）、`personality`（≤500）、`phone`（≤50）；提交后创建 `Person(identity_status='CONFIRMED')`，`confirmed_at=now()`；无需来源提及。
  2. **编辑档案字段**：列表/详情显示全部字段；提供编辑表单（PATCH/POST 语义沿用 POST+CSRF）仅修改档案字段与 display_name（改名沿用既有改名行为），不改变身份状态/提及；新字段全部可空。
  3. **候选确认时可补充档案**：确认候选人时提交的请求可附带同样的可选字段（非必填），缺省留空；不改变现有确认逻辑。
- 规则：同名不自动合并（PER-002）；已有合并/撤销流程不变；手机号/生日等属个人敏感信息，按负责人接受可进入导出 ZIP 与全库备份，但不得写入日志/错误提示/模型请求。
- 输入输出：GET 页面展示；POST 创建/编辑返回 303 或渲染成功提示；字段校验失败返回 400/422 并保留已填内容（不泄露正文外的敏感值到日志）。

#### 异常/安全边界
- 跨 owner 编辑/查看拒绝；CSRF 403；非法 gender/超长值拒绝；空白 display_name 拒绝。
- 不提供人物删除 UI（既有仅删除孤立人物逻辑不变）；不自动合并。

#### 测试设计
- 正常：手工新建 CONFIRMED 且带字段；编辑各字段持久化；确认候选时填字段；导出包含字段。
- 边界：全部选填为空合法；超长/非法性别拒绝；同名字符提示但不合并。
- 失败：跨 owner/CSRF/不存在 person_id。

### 5.8 人生-传记（`/life/biography`）

#### 范围与规则
- 页面保留现有"已生成传记列表 + 新建传记草稿 + 导出已确认传记"；新增**按年份时间线**区域：
  - 数据源：当前 owner 的所有已确认 `CurrentArchive`（对应 `SourceRecord` 未删除）；按展示日期归属年份：若 `event_time_precision='DATE'` 或可解析 `YEAR/MONTH`（取 `event_time_value` 前缀年份），用事件年；否则用 `record_date` 的年份；未知事件时间但不影响用记录日。
  - 每条/每组显示：年份分组（降序）、日期（事件日期或记录日，标注是哪种）、类型（每日小记/回忆拾取，根据 source_record.memory_category）、摘要/正文只读、进入 `/archives/{record_id}` 只读详情链接。
  - 日期查找：支持 `date_from`、`date_to`（YYYY-MM-DD）筛选，以及年份快速筛选（`year=YYYY`）；按展示日期落在区间内匹配；空筛选展示全部已确认档案；非法日期返回 400 可理解错误；分页沿用每页 50 或等价上限。
  - 只读：不在年份时间线提供修改/删除/重新生成；生成传记仍通过 `/biography/new` 手动选择档案（既有至少 2 条、最多 50 条限制不变）。
- 既有传记生成 Prompt（v2）及审核/确认/拒绝/编辑/导出不变；不自动生成新传记。

#### 异常与安全边界
- 跨 owner 隔离；deleted 记录/档案不出现；草稿/拒绝内容不出现在年份时间线（只展示已确认）。
- 事件日期与记录日语义不混淆，界面标注"事件日/记录日"。

#### 测试设计
- 正常：3 条跨年档案按年分组；事件年优先；日期范围/年份筛选；只读无编辑表单。
- 边界：未知事件时间用记录日；同一天多条；空数据空状态；非法日期/分页。
- 失败：跨 owner 数据不出现；未确认/已删不显示。

### 5.9 展示板块三只读页（各自搜索）

#### 通用规则
- 三个页面均为只读：只渲染 GET 查询控件与列表/详情折叠；**不渲染任何创建/修改/删除/分类/标签/链接/导入表单**（全站 logout 表单除外，属外壳）。
- 每页独立搜索按钮和查询表单，不再提供全局搜索页；`q` 去首尾空白，长度 ≤200 字符，超过返回 400 可理解错误；空 q 合法（按当前筛选浏览）；支持分页。
- 搜索范围明确：只匹配当前板块数据的当前正文/确认正文与必要元数据，不做语义搜索（沿用 LIB-002 口径）；页面显示口径提示。

| 页面 | 数据源 | 筛选/搜索 | 展示规则 |
|---|---|---|---|
| 展示-每日小记 `/display/daily` | `record_kind='MEMORY' AND memory_category='DAILY_NOTE'` 未删除记录 | `q` 关键词；`date_from`/`date_to`（记录日 UTC+8 闭区间） | 按记录日降序；显示当前确认版（若有）否则原话并标"未整理原话"；只读展示/展开全文 |
| 展示-回忆拾取 `/display/recall` | `record_kind='MEMORY' AND memory_category='RECALL'` 未删除记录 | `q` 关键词；`event_from`/`event_to`（回忆事件日期，按 YEAR/MONTH/DATE 前缀匹配）；无日期筛选时包含 UNKNOWN/AGE_RANGE/FUZZY 并标"日期未知/模糊" | 有事件日期按事件日期降序，未知/模糊置底分组；显示记录日与事件日；当前确认版优先，否则原话标"未整理原话" |
| 展示-知识目录 `/display/knowledge` | 当前 owner `KnowledgeItem` 且 `review_status='CONFIRMED'`（关联 SourceRecord 未删除） | `q` 关键词（≤200）；`type`（三类之一，空=全部）；`tag`（已确认标签，空=全部） | 按知识类型、标签、关键词组合 AND；显示原文（不改写）、类型、标签、书籍来源（仅书籍摘抄显示书名/作者）；无编辑/删除/添加标签链接 |

- 展示页可被其他页面链接，但链接不得携带写操作的自动提交；展示页详情不跳转到带编辑表单的 `/records/{id}`，可展开只读内容或跳 `/archives/{id}`（只读）。

#### 异常与安全边界
- 非法日期/非法 type/超长 q → 400 可理解错误，不执行查询；空结果分情况提示（无需区分空库/筛选无结果）；跨 owner 隔离。
- 展示页不接受 POST 写操作（POST 应 405 或路由不存在）。

#### 测试设计
- 正常：三页仅显示对应类型；各自 q 搜索/日期/类型/标签筛选；未整理原话与确认版展示；只读断言（无 mutation form/action 链接）。
- 边界：空数据、空 q、日期闭区间、回忆 UNKNOWN/FUZZY、知识无标签、分页。
- 失败：q 201 字 400、非法日期 400、非法 type 400、POST 405、跨 owner 不泄露。

### 5.10 管理-导出（沿用 `/exports`，归入管理板块）

#### 范围与规则
- 导航归入管理-导出；既有 `/exports` 预览/创建/详情/下载流程、范围类型（DAY/RECORDS）、幂等键、15 分钟一次性下载、下载后清理、导出内容清单与 UTF-8 Markdown+JSON 格式保持不变。
- 导出内容增强：
  - JSON 索引 schema 升级为 `memory-export-v2`（保留 v1 全部既有顶级字段与条目结构，新增 `persons` 列表，仅新增不破坏旧读取）。
  - `persons` 包含：被导出范围内 `PersonMention` 关联到的 `Person`（按 owner 过滤，不含他人），以及 owner 手工创建且没有任何来源提及的 Person（无来源者也应能导出）；字段包括 `person_id`、`display_name`、`gender`、`relationship`、`birthday`、`zodiac`、`personality`、`phone` 及关联记录 ID（若存在）。
  - 包含来源人物档案中的手机号（负责人已明确接受进入导出 ZIP 与备份）；仍不得包含密钥、令牌、完整 Prompt、私有配置、其他 owner 数据。
  - 备份为全库 SQLite，自动包含 person 新字段，无需额外格式变更；备份策略/7 天轮换不变。
- 安全修复：下载路由由 `GET /exports/{id}/download` 改为 **POST + CSRF 表单**（页面详情提供下载按钮）；`GET` 下载不再执行状态变更（返回 405 或重定向详情，不消费下载）。保留 15 分钟过期、owner 校验、一次性下载、安全清理。
- 下载/清理失败处理沿用现有逻辑与错误码；审计不记录 People 的敏感字段正文（只记操作元数据）。

#### 异常/安全边界
- 无 CSRF 的下载 POST 拒绝 403；跨 owner 的 export_id 404；重复下载仍按一次性规则拒绝；空范围/非法日期/不存在记录沿用既有错误。
- 导出不包含密码哈希、会话令牌、other owner、未选范围记录；个人资料字段不做日志输出。

#### 测试设计
- 正常：导出预览/创建/下载 POST+CSRF 成功；ZIP 含 memory-export-v2 与 persons（含 phone）；手工人物无来源仍导出；既有记录/档案/知识/元数据字段保持。
- 边界：无人物；同名人物独立导出；范围外人物不导出。
- 失败：GET 下载不再成功消费；无/错 CSRF 403；过期/重复下载 404；跨 owner；下载清理异常记录日志。

### 5.11 管理-隐私（`/manage/privacy`）

#### 范围与规则（采用负责人确认的推荐方案）
- 页面包含：
  1. 既有隐私与安全真实边界说明（从 `/settings/privacy` 合并）：应用锁不等于加密、无静态加密、无回收站、日志/备份边界等；
  2. STRICT 清单：当前 owner 所有未删除 `privacy_level='STRICT'` 的 SourceRecord（含每日小记/回忆拾取/知识目录/未分类），按记录日/类型展示；每条显示类型/子类型、记录日、字符数；**正文默认完全隐藏**（不输出到 HTML，避免被浏览器查看源代码绕过），只显示"严格私密 · 正文已隐藏"。
  3. 二次密码查看：每条的"查看正文"表单 POST `/manage/privacy/reveal`，字段 record_id+password+csrf；校验当前登录 owner 的密码（复用 Argon2 verify + 既有登录失败锁定策略），成功则仅本次响应返回该条完整正文（以及其关联知识条目类型/标签等必要信息）；失败统一通用错误，不泄露内容；不建立持久"已解锁"状态，每次查看均需再次输入。
  4. 解除严格私密：每条/或按钮 POST `/manage/privacy/unstrict`，字段 record_id+expected_version+csrf+确认勾选；成功后 `privacy_level='NORMAL'`、`version` 递增；页面明确提示"取消后，下次授权整理可能发送给外部模型"；提供审计白名单元数据（不记正文）。
  5. 可跳转对应整理/记录详情（只对已通过校验可展示的内容；默认仍不显示正文）。
- 隐私边界不变：STRICT 仅表示不发送外部模型，不等于本地加密/隐藏入口/防取证；不承诺磁盘级擦除；不提供加密或独立私密空间（非目标 N-1）。

#### 异常与安全边界
- 未登录/闲置锁 → 先走既有登录/解锁；CSRF 403；密码错误通用提示并计入限速锁定；record_id 不属 STRICT/不存在/跨 owner → 404/400 不泄露；unstrict 版本冲突 409。
- 任何日志/HTML 响应除"验证成功后的一次查看"外不得输出 STRICT 正文。

#### 测试设计
- 正常：STRICT 列表只含 STRICT；默认 HTML 不含 STRICT 正文；正确密码 reveal 显示对应正文且不泄露其他条目；unstrict 成功后离开清单且详情可改回 STRICT；普通记录不在列表。
- 边界：空清单、已删除记录不出现、多次 reveal 均要求重新输入。
- 失败：错误密码/空密码/超长、CSRF、跨 owner、非 STRICT、版本冲突、失败锁定。

### 5.12 管理-安全（`/manage/security`）

#### 范围与规则
- 页面显示：闲置锁当前配置分钟数（默认 3 小时=180 分钟）与"仅 GET/HEAD 续期、7 天绝对会话不延长"说明；登录失败 15 分钟锁定说明；修改密码表单。
- 修改密码输入：`current_password`、`new_password`、`confirm_password`、CSRF。
- 规则：
  - 校验当前密码（Argon2 verify，复用 identity 服务），失败返回通用错误，沿用全局连续失败锁定（5 次/15 分钟，成功清零）。
  - 新密码长度 12–1024（`MIN_PASSWORD_LENGTH/MAX_PASSWORD_LENGTH`），必须与 confirm 一致，且不得与当前密码相同；不满足返回 400/422 可理解错误，不保存。
  - 成功后更新 `OwnerCredential.password_hash`（Argon2 重算）、`updated_at`；撤销除当前会话外的其他活动会话（`revoked_at` 设置），当前会话继续有效；写审计元数据（不记录密码/哈希）；返回 303 成功提示。
  - 不改变单 owner 架构、登录流程、`/init` CLI、失败锁定表。
- 闲置锁变更：
  - `Settings.idle_lock_seconds` 默认 `900` → `10800`（3 小时），允许范围保持 60–86400；环境变量 `MEMORY_AGENT_IDLE_LOCK_SECONDS` 可覆盖；`.env.example` 默认同步 10800。
  - 现有测试 `test_config.py` / `test_idle_lock.py` 中 900 断言更新为 10800；隐私/安全页动态显示 `idle_lock_seconds // 60`（180）；部署文档、隐私说明、决策记录 Q10 修订记录同步。
  - 7 天绝对会话期限、仅 GET/HEAD 续期、POST 不续期、锁定期间写操作不执行、解锁只回安全 GET 等行为不变。

#### 异常与安全边界
- 跨 owner 不存在（单 owner）；CSRF 403；未登录/闲置锁走既有；新密码不得写入日志/审计/错误提示。
- 修改密码后旧会话失效（其他会话）；当前会话不会被强制退出。

#### 测试设计
- 正常：默认 10800/180 分钟；env 覆盖；改密成功→旧密码登录失败、新密码成功、其他会话撤销/当前有效；CSRF/字段校验。
- 边界：12 位/1024 位边界、13/1023；confirm 不一致；新密码等于旧密码；失败锁定计数。
- 失败：当前密码错误、原密码连续错误触发锁定、数据库异常回滚不改哈希。

### 5.13 全局导航与旧入口兼容

- `shell.html` 改为 5 组，无图标；桌面侧栏显示子项；移动底部导航 5 板块；`active` 高亮对应板块/子页。
- 旧 URL 行为按 3.2 映射；所有 303 跳转仅内部路径，不开放重定向；保留 CSRF/登录/闲置锁中间件。
- 旧 `/search` 重定向时仅保留安全的 q（需要 URL 编码），其余旧查询参数丢弃；旧 `/inbox` 保留合法 GET 参数；直接访问旧路径不得返回 500。
- 模板/文案中不再出现「日历」「全局搜索」「知识回填」入口；旧 `settings/privacy` 内容合并到新页面。

#### 测试设计
- 正常：正常用户逐页 200/303；五组导航存在且对应 active；移动导航 5 项。
- 边界：未登录访问任何新路径 → login redirect/401；闲置锁拦截；旧路径重定向保留 q。
- 失败：无权限跨 owner 页面 404/403；旧 `/knowledge/backfill` 404；不存在路由 404。

---

## 六、兼容要求

1. **基线保护**：实现前基线全量回归 544 passed / 0 failed；实现后全量回归必须 ≥ 544 且新增测试全部通过、0 failed（允许 Windows 符号链接 skip 1 条既有例外，需沿用现有说明）。旧测试如因合法页面改名/路由迁移/知识类型更新需要更新，需在 Spec 对应 AC 中说明，不得通过删除断言掩盖缺陷。
2. **旧路由**：按 3.2 保留 303 兼容，避免既有书签/测试突然 404；`/knowledge/backfill` 按用户要求真正删除（404），但 KNOWLEDGE 记录不丢。
3. **数据兼容**：
   - `record_kind` 三值保留；旧 MEMORY 回填 `memory_category=DAILY_NOTE`（待 Q2 确认）；旧 KNOWLEDGE/UNCLASSIFIED 保持 NULL；
   - 旧知识四类按 4.2 映射迁移；旧 `knowledge_item` 的 source 扩展列保留不删；旧 `knowledge_suggestion.source_json` 多余键忽略；
   - `Person` 新列全部 nullable，旧数据不迁移默认值（NULL=未填写）；旧人物确认/合并/撤销/筛选行为不变；
   - 导出 schema 从 v1 升 v2：保留全部旧字段，新增 `persons`；旧导出文件不自动迁移；备份 CURRENT_REVISION 与新 head 同步。
   - Alembic 升级 0023→0024、新库 upgrade head、`alembic check` 无漂移；downgrade/reupgrade 可验证（数据映射可逆性按 4.1/4.2 规则）。
4. **安全与权限**：所有影响外部模型、隐私、删除、导出、密码的操作继续强制 owner、CSRF、版本/哈希校验、审计白名单；不得因页面重排遗漏任何中间件/限速/闲置锁。
5. **Prompt 注册表**：仅知识新增 v4/schema v2；其余 active Prompt 文件与 SHA-256 不变；旧知识 v3 转为 deprecated 并保留文件用于回滚；切换 active 前必须完成离线契约/黄金集回归与真实评测审批（如需）。

---

## 七、AI 效果、性能与成本评估要求

### 7.1 受 AI 影响的范围

| 模块 | 本轮变化 | 是否 Prompt 变更 |
|---|---|---|
| 知识整理建议 `memory.knowledge.organize` | 4 类→3 类；source 仅 title/author；schema `knowledge-suggestion-v1`→`v2` | 是：新建 `memory.knowledge.organize.v4.md`；v3 保留 deprecated |
| 事实/人名提取 `memory.fact.extract` | 仅页面归位与 filter；人名提取复用现有 FACT v5 | 否 |
| 风格改写 `memory.style.*` | 仅按每日小记/回忆拾取拆分展示页 | 否（8 个 active 风格不变） |
| 传记长文 `memory.biography.stage` | 年份时间线只读，不改生成 Prompt | 否 |

### 7.2 评估指标、旧基线、目标与验证方式

| 指标 | 旧基线（真实已有记录） | 本轮目标 | 验证方式 |
|---|---|---|---|
| 知识 Prompt 结构有效率（phase9 知识 8 例） | `memory.knowledge.organize.v3` + `knowledge-suggestion-v1` 结构有效率 100%（`phase9-v03-knowledge-v3-r01` 等记录；无新测量前不更新） | v4 + schema v2 在相同 8 例上结构有效率 100%，无 SCHEMA_MISMATCH / FIELD_INVALID / 枚举非法 / 额外字段 | 离线契约测试 + 批准预算后的小样本真实调用；结果写入 `evaluation/runs` 并引用文件名 |
| 新三类语义正确性（人工盲评） | **无基线**（旧四类 v3 的盲评未在 v3 修复后重跑；见 decision-log UX-D34） | 先测量并报告分布：每例 knowledge_type 是否符合新三类映射、source 是否只填书名/作者且不编造、tags 是否准确；要求 CRITICAL（编造/语义反转/注入）为 0；具体阈值待基线后由负责人批准 | 人工阅读 8 例输出并填写评审表；不虚构阈值或准确率 |
| v3→v4 回归 | 旧版在 phase9 8 例 100% 结构；Q13 v2 盲评 K05 CRITICAL 已在 v3 声称修复但未重跑 | 新版本不得引入否定语义反转/原文未提及概念；无新增 CRITICAL | 同一评分器 + 人工检查；保留旧 run 文件作为对照 |
| 其他 Prompt | FACT v5 / STYLE v2×8 / BIOGRAPHY v2 active 且结构有效；无新改动 | 文件、hash、registry active 版本零变化；离线 Prompt 测试与既有回归全绿 | 注册表结构测试 + SHA-256 审计 + 全量回归；不重复真实调用 |
| 性能（新增查询） | Q11 无确定数值目标；无本轮新页面基线 | 不编造毫秒阈值；先在合成数据集（1,000 条记录、200 人物、500 档案）测量展示三页/人物/传记年份/删除预览/知识整理列表的查询耗时与查询计划（EXPLAIN QUERY PLAN），记录 p50/p95 与索引命中；要求不引入明显无界全表扫描或 N+1（按代码/查询数审查） | 本地合成脚本/测试测量并写入报告；Q11 阈值由负责人在基线后确认 |
| 成本 | 自动化测试使用 fake 模型，无真实 API 费用 | 实现/离线测试 0 元；真实 v4 小样本评测（如 8 例）需先报调用次数、预计费用并获批后执行；不把估算当实际；不承诺未测费用下降 | 沿用 `run_real_evaluation.py` 审批与留证流程；未获批前标注"未执行" |

### 7.3 评估门禁

- 真实模型评测前必须先完成：Prompt v4 文件/SHA-256 登记、`knowledge-suggestion-v2` Pydantic 契约测试、模板变量白名单测试、黄金合成问题集回归、旧四类拒绝测试。
- 未通过离线契约/黄金集前不得把 v4 设为 active；v3 保留可回滚。
- 未经批准的调用次数/费用不得发送真实数据；测试数据继续使用合成数据；STRICT 内容永不进入评估外发。

---

## 八、验收标准（Given-When-Then）

> 标记说明：以下 AC 为可执行验收条目，实现阶段须转成自动化测试（TDD 先红灯后绿）；每项至少覆盖正常路径，标注边界/失败的另补。

### 8.1 导航与路由
| ID | Given / When / Then |
|---|---|
| AC-NAV-01 | 已登录 → GET 五板块 15 个入口 → 全部 200/303 可达，侧栏显示 5 个分组标签与对应子项、无图标 |
| AC-NAV-02 | 已登录 → 移动底部导航 → 显示 5 个板块入口并可进入各板块首屏 |
| AC-NAV-03 | 访问 `/inbox` `/calendar` `/search?q=x` `/styles` `/knowledge` `/people` `/settings` `/settings/privacy` → 303 到对应新路由，最终 GET 200；`/knowledge/backfill` → 404 |
| AC-NAV-04 | 未登录访问任一受保护新路由 → 重定向登录/401；闲置锁状态下写请求不执行 |
| AC-NAV-05 | 导航及页面中不存在旧「日历」「全局搜索」「知识回填」「全局删除数据」入口 |

### 8.2 记录与分类
| ID | Given / When / Then |
|---|---|
| AC-REC-01 | 在 `/` 保存正文 → 生成 `MEMORY/DAILY_NOTE`；在 `/record/recall` 保存 → `MEMORY/RECALL`；在 `/record/knowledge` 保存 → `KNOWLEDGE` 且无 KnowledgeItem |
| AC-REC-02 | 三入口提交空白/超长正文 → 400 可理解错误且数据库无记录；超长不自动截断 |
| AC-REC-03 | 三入口勾选严格私密 → `privacy_level='STRICT'`，同时仍可在对应整理/展示页看到并提示严格私密；不会进入模型授权候选 |
| AC-REC-04 | 重复提交同一 `form_key`/幂等键 → 不生成重复记录；CSRF 缺失 → 403 |
| AC-CLS-01 | 未分类记录选择每日小记/回忆拾取/知识目录 → 对应字段落库，默认未分类列表移除；筛选全部类型可见并可再分类 |
| AC-CLS-02 | 已有 KnowledgeItem 的记录尝试改为每日小记/回忆拾取 → 服务端 4xx 拒绝，原状态不变 |
| AC-CLS-03 | 版本过期/跨 owner/非法目标/CSRF → 拒绝且不修改数据 |

### 8.3 每日小记整理与风格页
| ID | Given / When / Then |
|---|---|
| AC-DORG-01 | 仅存在 DAILY_NOTE 与 RECALL 记录 → `/organize/daily` 只列 DAILY_NOTE；`/organize/recall` 只列 RECALL |
| AC-DORG-02 | `/organize/daily/styles` 只显示来源为 DAILY_NOTE 的风格候选；`/organize/recall/styles` 只显示 RECALL 候选；采用/丢弃/历史行为不变；跨 owner 候选不可见 |
| AC-DORG-03 | 从每日小记整理发起风格改写/事实（人名）提取 → 必须进入授权预览页并确认后创建任务；直接伪造绕过授权/过期授权返回错误；STRICT 记录被排除/不可选 |
| AC-DORG-04 | 调整每日小记正文 → 走两步确认，正文版本/哈希递增；旧候选/提及规则按既有 STALE 处理；取消不保存 |
| AC-DORG-05 | 事实提取后人物候选出现在人物页，用户确认后才关联到 Person；同名不自动合并 |
| AC-DORG-06 | 页面「删除数据」进入 `/deletions?section=daily`，只能预览/删除每日小记范围内的记录 |

### 8.4 回忆拾取整理与风格页
| ID | Given / When / Then |
|---|---|
| AC-RORG-01 | `/organize/recall` 仅列 RECALL；显示事件时间与记录日；可通过 `/records/{id}` 元数据补充 YEAR/MONTH/DATE/AGE_RANGE/FUZZY 并校验格式 |
| AC-RORG-02 | 回忆风格改写走授权预览→确认→任务；`/organize/recall/styles` 仅显示 RECALL 候选；STRICT 排除 |
| AC-RORG-03 | 人名提取/人物确认规则同每日小记；不自动推断关系/性格；事件时间未知时不以记录日代替 |
| AC-RORG-04 | 用户手工补充正文成功；AI 风格输出不新增原文事实（按 Q3 默认）；非法事件时间元数据 4xx 且不落库 |
| AC-RORG-05 | 页面「删除数据」进入 `/deletions?section=recall`，仅能处理回忆拾取范围 |

### 8.5 知识目录整理
| ID | Given / When / Then |
|---|---|
| AC-KORG-01 | KNOWLEDGE 记录（无 KnowledgeItem）出现在 `/organize/knowledge`，选择书籍摘抄/人生感悟/文案记录之一后创建 KnowledgeItem，退出"待分类" |
| AC-KORG-02 | 新建/修改知识类型只接受三类；提交旧四类值 → 4xx 拒绝；新 AI 建议 schema v2 只接受三类 |
| AC-KORG-03 | 书籍摘抄表单只显示/接受书名、作者（均选填，可空）；其他两类不显示/不接受来源字段；旧 source 扩展列保留且不导致错误 |
| AC-KORG-04 | 预设标签下拉+手工输入提交 → 预设与手工合并去重写入 CONFIRMED USER 标签；手工标签不自动加入词表（按 Q4 默认）；空白/超长标签按既有规则处理 |
| AC-KORG-05 | 旧 `knowledge_item` 四类按 4.2 迁移后在界面只显示新三类标签；旧 `knowledge_suggestion` 迁移后可正常展示/处理 |
| AC-KORG-06 | 原 `/knowledge/backfill` 不再存在（404），相关 GET/POST 不可用；不会导致已有 KNOWLEDGE 记录无法分类 |
| AC-KORG-07 | 页面「删除数据」进入 `/deletions?section=knowledge`，仅能删除 KNOWLEDGE 范围记录并连带清理知识条目/标签等 |

### 8.6 删除范围与安全
| ID | Given / When / Then |
|---|---|
| AC-DEL-01 | 四个 section 的删除预览只统计本 section 记录；scope=DAY/RECORDS/ALL 均只影响本 section |
| AC-DEL-02 | 向 `section=daily` 传入 recall/knowledge/未分类 record_id → 整批拒绝、不删除任何记录 |
| AC-DEL-03 | `section=knowledge` 或 `unclassified` 提交 `mode=ARCHIVE` → 4xx 拒绝；daily/recall ARCHIVE 只删档案保留原话 |
| AC-DEL-04 | `section=xx` 做 ALL 删除仍需输入确认短语"删除全部"；备份失败则阻断删除；幂等重放不重复删除；无 section 访问 `/deletions` 被拒绝/重定向不给全局删除入口 |

### 8.7 人物与传记
| ID | Given / When / Then |
|---|---|
| AC-PER-01 | 手工新建人物含全部字段 → `identity_status='CONFIRMED'`，字段持久化；重复提交/非法 gender/超长/空白名 → 4xx 且可理解 |
| AC-PER-02 | 编辑人物各字段 → 只更新档案字段，不改变身份状态与提及；跨 owner/CSRF 拒绝 |
| AC-PER-03 | 导出含该人物关联档案 → ZIP 的 `persons` 包含 phone 等字段；无来源的手工人物也被导出；无关联的范围外人物不导出 |
| AC-BIO-01 | 多条已确认档案跨年 → `/life/biography` 按年份分组，事件年优先、否则记录日；按日期范围/年份筛选结果正确；未知事件日期标记并归入记录日组 |
| AC-BIO-02 | 年份时间线只读：无修改/删除/生成表单；未确认/已删内容不出现；既有传记生成/审核/导出流程测试仍通过 |

### 8.8 展示页与搜索
| ID | Given / When / Then |
|---|---|
| AC-DSP-01 | 三个展示页 GET 200，只展示对应类型数据；页面无 POST 写入表单/修改删除链接；直接 POST → 405 |
| AC-DSP-02 | 每日小记按记录日闭区间筛选和 q 搜索；回忆拾取按事件日期筛选（UNKNOWN/FUZZY 置底且日期筛选时排除）；知识按类型+标签+q 组合筛选 |
| AC-DSP-03 | q 去空白后 200 字通过、201 字返回 4xx；空 q 按筛选浏览；非法日期/非法 type 返回 4xx；跨 owner 数据不出现 |
| AC-DSP-04 | 展示页对未整理原话显示"未整理原话"标识；对已确认档案显示当前确认版；不写日志正文 |

### 8.9 隐私管理
| ID | Given / When / Then |
|---|---|
| AC-PRV-01 | `/manage/privacy` 仅列出 owner 的 STRICT 未删除记录；响应 HTML 不包含其正文；普通记录不出现 |
| AC-PRV-02 | 正确密码 POST reveal → 仅本次响应显示对应记录正文；错误/空密码 → 通用错误、不显示正文并计入锁定；跨 owner/非 STRICT/CSRF → 拒绝 |
| AC-PRV-03 | unstrict 需确认勾选+版本匹配 → 变为 NORMAL 并离开 STRICT 清单；缺少确认/版本冲突 → 4xx；取消后页面提示外部模型风险 |

### 8.10 安全与闲置锁
| ID | Given / When / Then |
|---|---|
| AC-SEC-01 | 默认设置 `idle_lock_seconds==10800`；`/manage/security` 显示 180 分钟；环境变量覆盖生效；旧 900 断言已更新，7 天绝对期限不变 |
| AC-SEC-02 | 改密成功：旧密码登录失败、新密码登录成功；其他已存在活动会话被撤销、当前会话仍可继续访问；字段长度 12/1024 边界通过、11/1025 拒绝；两次不一致/与旧相同拒绝 |
| AC-SEC-03 | 改密当前密码错误 → 通用错误且不计泄露、不计成功；连续失败触发既有锁定；CSRF 缺失 403；审计不含密码/哈希 |

### 8.11 导出
| ID | Given / When / Then |
|---|---|
| AC-EXP-01 | 导出详情页提供 POST 下载按钮带 CSRF；POST 成功下载后状态/清理/一次性规则不变；原 GET 下载不再消费文件（405/重定向） |
| AC-EXP-02 | 导出 ZIP 的 index `schema_version='memory-export-v2'`，含 `persons` 且手机号字段在导出范围内；旧字段保持兼容；跨范围/其他 owner 人物不包含 |
| AC-EXP-03 | 无 CSRF POST 403；过期/已下载/跨 owner 维持既有 404；审计/日志不含人物敏感字段明文 |

### 8.12 迁移与 Prompt
| ID | Given / When / Then |
|---|---|
| AC-MIG-01 | 全新临时库 `alembic upgrade head` 成功且 `alembic check` 无漂移；从 0023 带合成旧数据升级到 0024：旧 MEMORY 得到 DAILY_NOTE、知识四类按映射转换、人物新列 NULL、tag preset 种子生成 |
| AC-MIG-02 | 迁移后可正常读写新字段与旧列；downgrade/reupgrade（隔离临时库）通过或记录已批准限制；备份 CURRENT_REVISION 与测试动态 head 断言通过 |
| AC-PRM-01 | `memory.knowledge.organize.v4.md` 存在于 `prompts/`、registry 有 entry/hash/schema_version=`knowledge-suggestion-v2`；`knowledge-suggestion-v2` 契约测试通过（新三类、source 仅 title/author、extra forbid/strict） |
| AC-PRM-02 | 其他 Prompt 文件/hash/active 版本未变；全量 Prompt 注册表测试通过；v4 切换 active 前离线契约/黄金集回归通过（失败则不切换） |
| AC-EVL-01 | 经负责人批准预算的真实 8 例知识评测执行后：结构与枚举有效率 100%、CRITICAL=0（各项实际数字写入评估报告；未执行时明确标注未测量，不填 0） |

### 8.13 全量与回归
| ID | Given / When / Then |
|---|---|
| AC-REG-01 | 实现完成后默认全量 pytest（停 dev server）0 failed，新增测试全部通过；测试数量 ≥ 基线 544；任何旧断言变更均在 Spec/PR 说明属于接口迁移而非放宽安全 |
| AC-REG-02 | 33+ 模板全部可编译（新增模板注册）；`python -m compileall`、`uv lock --check`、IDE 诊断 0 错误；浏览器冒烟五板块核心页面与移动导航通过（负责人/自动化截图） |

---

## 九、尚待负责人确认的关键问题

> 以下问题影响核心业务行为、历史数据迁移或安全边界，确认前不修改业务代码、不迁移任何真实/演示库。

| 编号 | 问题 | 推荐默认 | 影响 |
|---|---|---|---|
| Q1 | 旧知识四类→新三类的映射：`QUOTE` 与 `EXTERNAL_EXPERIENCE` 是否都归入「文案记录」？`PERSONAL_EXPERIENCE`→「人生感悟」、`BOOK_EXCERPT`→「书籍摘抄」是否确认？ | 按 4.2 默认映射（`QUOTE`/`EXTERNAL_EXPERIENCE`→文案记录；`PERSONAL_EXPERIENCE`→人生感悟） | 迁移 SQL、旧建议显示、导出/测试 |
| Q2 | 旧 `MEMORY` 记录统一回填为「每日小记」，还是统一标「待分类」再逐条处理？历史 `KNOWLEDGE` 但无 KnowledgeItem 的记录是否全部进入知识目录整理待分类列表？ | 历史 MEMORY 回填为每日小记（可后续改类）；所有无条目的 KNOWLEDGE 进入知识目录整理 | 迁移回填、展示页/整理页历史数据归属 |
| Q3 | 「回忆拾取整理—详细补充内容」是否允许 AI 写原文没有的细节（场景/心理/对话等）？这会与 PRD D11 / STY-002"风格只改表达不新增事实"冲突。 | 本轮禁止 AI 新增事实，只做用户手工补充 + 不新增事实的风格改写；如需要 AI 扩写，另立规格、Prompt 与评测 | 是否修改 D11/STY-002、Prompt 与评测体系 |
| Q4 | 用户在知识目录手工输入的新标签，是否自动加入固定下拉词表？ | 不自动加入（仅当前条目生效），避免词表被一次性手输污染；后续如需维护可加专门入口 | 标签表写入规则与后续管理 |
| Q5 | 整理板块四个删除按钮的范围隔离：是否同意从某板块删除按钮只能删除该板块范围内的记录（跨板块 ID 整体拒绝）？ | 同意，按 5.6 严格执行 | 删除服务安全边界与测试 |
| Q6 | 授权预览页、任务页、记录详情页：我建议保留（不能删）且只作为整理流程内部页面、不进导航，请确认。 | 保留内部页，不删除 | 外部模型授权/预算/审计与原文追溯安全边界 |
| Q7 | 隐私管理中"查看完整正文"是否每次都需要重新输入密码、不保持持久解锁？ | 每次重新输入密码（更安全、实现简单） | 隐私管理交互与安全测试 |
| Q8 | 导出 ZIP 中人物资料范围：只导出（范围内记录关联的人物 + 手工创建人物），还是导出全部人物？ | 只导出范围内关联人物 + 手工创建人物，减少范围外敏感信息扩散 | 导出服务范围与隐私边界 |
| Q9 | 固定标签词表的初始内容：由迁移从现有已确认标签去重生成（空库为空），还是由你提供一份固定清单？ | 迁移生成种子，后续可由你补充清单 | 标签下拉初始内容 |
| Q10 | 知识 Prompt v4 的真实模型评测：是否同意先完成离线契约/黄金集回归，真实 8 例小样本评测另报调用次数与预算后执行？ | 同意，按现有审批流程另行报预算 | 真实模型费用、生效切换时点 |

---

## 十、测试与回归计划（TDD 最小清单）

1. **迁移测试**：`tests/db/` 新增 0023→0024 升级合成旧数据测试（MEMORY 回填、知识四类映射、旧 source 列保留、preset 种子、Person 新列 NULL）、新库 upgrade/check、备份 head 同步断言；旧硬编码版本改动态。
2. **记录/分类测试**：新增捕获子类型、消息分类、版本冲突、越权/CSRF、KnowledgeItem 锁定规则。
3. **整理测试**：每日/回忆列表过滤、各自风格页过滤、FACT/风格授权不被绕过、STRICT 排除、事件时间校验、人名候选的既有流程回归。
4. **知识测试**：新三类 CRUD/拒绝旧四类、未建条目知识记录的整理创建、来源只有书名作者、预设+手工标签、旧数据迁移后显示、AI 建议 v2 契约；删除 `/knowledge/backfill` 路由/模板测试。
5. **删除范围测试**：四 section 正常/越界/非法 mode/无 section/ALL 确认/备份失败阻断/幂等。
6. **人物/传记测试**：手工创建/编辑/字段校验/同名提示/导出包含；年份分组/事件年优先/日期筛选/只读。
7. **展示搜索测试**：三页只读断言、搜索/筛选/边界/400/405/跨 owner。
8. **管理测试**：隐私列表脱敏/密码 reveal/错误锁定/unstrict；安全改密/会话撤销/字段边界/闲置锁默认 10800；导出 v2/POST CSRF/GET 不可下载。
9. **导航兼容测试**：五板块路由、旧路由 303、旧路径无 500、移动导航。
10. **Prompt 测试**：v4 文件存在、hash、registry、schema v2 契约/模板变量白名单/黄金集；其他 active prompt hash 未变。
11. **全量回归**：停 dev server 后运行默认全量 pytest；模板编译、compileall、`uv lock --check`；记录真实结果与 JUnit；不得以删测试或降级断言通过。

---

## 十一、文档同步与回滚

- **实现阶段同步更新**（本轮规划阶段不动业务代码）：`docs/03-PRD.md`（13.3 增量需求与受影响 KNW-001/002 等说明）、`docs/04-UX-design.md`、`docs/06-tech-selection.md`（如选型无变动则注明）、`docs/07-development-plan.md`、`docs/08-test-plan.md`、`docs/09-evaluation-report.md`（Prompt v4/评估结果）、`docs/decision-log.md`（新增 R3 决策与 Q10 闲置锁修订、Q1/Q2/Q3 等确认结果）、`docs/progress.md`、`README.md`/`docs/USER-GUIDE.md`/`docs/deployment.md`（路由、闲置锁、导出 schema、密码修改）、`docs/specs/T26-r2cde-spec.md`（记录 AC-5 规格偏离已按 R2D-DATA-01 修订）。
- **回滚**：
  - 代码回滚以本轮实现 commit 为边界；Alembic downgrade 需在隔离副本验证；
  - Prompt v4 回滚只改 registry active 指针回 v3（业务代码需兼容旧枚举时需另行处理，按评估流程）；旧知识 v3 文件保留；
  - 数据迁移前由现有备份机制生成一致性备份；回滚不承诺自动恢复已删除数据（Q12/DAT-002 不变）；
  - 路由重定向可随代码回滚恢复旧路径，但不得造成数据不一致。
- **实施前门禁**：本文件及 Q1-Q10 经负责人确认；基线 544 passed 复核；工作区 clean（已由 commit `8998a43` 完成）；新增需求未确认前不写业务代码。

---

## 十二、负责人口头确认记录（本轮规划阶段）

- 2026-12-22：负责人确认以下规划口径：给来源加子类型字段；知识目录只保留三类（书籍摘抄/人生感悟/文案记录），现有四类废弃；搜索只在展示板块三个部分各自拥有；删除数据只在整理板块四个部分各自拥有；风格页分别在每日小记/回忆拾取整理中拥有；记录详情/授权预览/任务页需说明并判断是否删除；知识回填页删除；管理板块隐私与改密本轮都做；隐私管理采用推荐方案；人物全部字段本轮后马上使用，手机号可接受进入导出 ZIP 与备份；工作区改动提交、3 个未跟踪测试文档删除（已执行：commit `8998a43`）；本轮采用完整迭代流程，目标 P0-P2。
- 以上确认不等同于 Q1-Q10 的具体口径（如知识旧四类映射、旧 MEMORY 回填、AI 是否可补写细节等），这些仍需在实现前逐项确认。

---

*本文件待负责人确认后，才进入实现阶段；确认前不修改业务代码。*
