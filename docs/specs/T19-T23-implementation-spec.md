# T19—T23 实现规格、测试设计与真实结果（回填）

- 日期：2026-12-14
- 状态：实现与离线自测完成，待负责人逐任务复核；不是负责人验收，也不是生产发布批准。
- 过程声明：T19—T23 的业务代码先于本合并规格完成，**不满足“先形成可执行测试并验证未实现失败”的严格 TDD 证据要求**。本文按实际实现补齐需求边界、异常/安全规则和测试记录，不能倒称为测试先行。后续修改须先更新本规格与测试。
- 依赖：T11 审核/档案、T12 日视图、T13 导出、T14 删除、T18 风格候选。

## T19 逐日选择

### 范围与规则

- 路由：`GET /days/{record_day}/compare`、`POST /days/{record_day}/select`；每次只处理请求中的一个 `record_id`，不提供整日自动融合或整日批量确认。
- 打开比较页时，可按已有事实候选初始化 `ReviewDraft`；没有事实候选不得借风格入口创建可确认草稿。
- 动作：保存修改、稍后、保留/采用风格、丢弃候选、丢弃单条风格候选。采用风格只更新该记录的 `ReviewDraft` 并将候选标为 `ADOPTED`，不直接写 `CurrentArchive`。
- 确认复用 `ReviewService.confirm`：owner、版本、原文 hash、未知项、覆盖已有档案的显式确认和 confirm key 幂等仍然有效。
- 采用一个风格后，该记录其他待选风格标为 `DISCARDED`；不影响其他记录或其他日期。
- 页面提示未保存修改；这是浏览器增强，不替代服务端版本校验。
- 2026-12-14 后续增加“确认并下一条”“稍后并下一条”：只有当前记录成功提交后才计算下一条待处理项，按当天顺序向后、再回到前面；无待处理项时显示真实进度。CSRF、owner、版本/hash、未知项或覆盖确认失败均不跳转，不批量处理其他记录。没有整日一键通过、自动融合或跨日队列。
- 未保存提醒只在 textarea 被修改后触发 `beforeunload`，提交时清除 dirty；不自动保存、不跨页暂存。多标签竞争仍由服务端版本/hash 校验处理，尚未做完整并发浏览器验收。

### UX-Q08 主动帮助与风格暂停

- 日审核页始终提供“内容沉重/需要帮助？”入口，但只有 `help=1` 或等价主动点击才展开说明；默认不做关键词扫描、不弹窗、不阻断、不自动上报。
- 文案明确本系统不是诊断/危机干预服务，可随时返回；建议联系信任的人或正规心理专业人员；即时危险时联系当地急救/紧急服务或前往安全地点，不编造具体热线。
- 用户可主动选择 `calm=1`：本次日审核隐藏 YOUMO/SHIYI 候选，服务端也拒绝携带该标记的暂停风格 POST；不删除候选、不改未来生成策略、不影响其他日期/导出/删除。

### 测试设计与真实结果

- 覆盖正常保留/修改/丢弃、无事实候选阻断、其他记录不受影响、CSRF/owner、版本与幂等。
- 实际记录：`tests/days` 与 `tests/review`、`tests/styles` 早期组合曾 **32 passed**；后续全量第一轮中 T19 相关 1 项因测试辅助函数签名变更失败，修正后定向组合 **18 passed**（含 T19/T20/T22/T23 部分用例）。最终全量数字以 progress 的最终回归记录为准。

## T20 人物候选

### 范围与规则

- `Person` 与 `PersonMention` 分离；只从已通过证据校验的事实候选 `payload_json["people"]` 派生，不新增模型调用。
- 姓名必须在 evidence quote 和原文偏移中逐字可定位；定位失败不创建提及。
- 同名跨记录默认不同 `Person`；`canonical_person_id` 由数据库 check 永久为 NULL，禁止自动合并。
- 人物状态：`CANDIDATE/CONFIRMED/IGNORED/LATER`；提及另有 `STALE`。支持确认、改名、忽略、稍后、解除来源关联、按已确认人物和记录日筛选。
- 原文 hash/偏移失效后 `refresh_stale()` 标 STALE，不参与正式筛选。删除记录清理提及；无剩余提及的孤儿 Person 被删除。
- 不实现别名、关系网、手动合并或自动推断亲密度。

### 测试设计与真实结果

- 覆盖证据偏移、同名隔离、确认/忽略/稍后、STALE、owner、删除清理与筛选。
- `tests/people` 最终专项 **6 passed**；与 workflows/review/backup 组合曾 **40 passed**。完整最终回归见 progress。

## T21 知识条目

### 范围与规则

- `KnowledgeItem` 只通过 `source_record_id` 读取 `SourceRecord.current_text`，不复制正文，不提供风格改写入口。
- 类型：`QUOTE/PERSONAL_EXPERIENCE/EXTERNAL_EXPERIENCE/BOOK_EXCERPT`；origin：`PERSONAL_SUMMARY/EXTERNAL_CONTENT`，并校验匹配。
- 来源字段：title/author/reference/version/page_or_location/note；全空为 `UNKNOWN`，用户填写后 `USER_PROVIDED`，显式保存/确认后 `USER_CONFIRMED`。不联网考证，未知不等于已核实。
- 手工标签与 AI 候选标签分离；只有 `KnowledgeTag.status=CONFIRMED` 参与标签筛选。
- 支持类型、来源、标签、关键词、记录日筛选；关键词按字面 LIKE 并转义 `%`、`_` 和反斜杠。
- Web 新建知识复用 `CaptureService.create_text_record(record_kind="KNOWLEDGE")`，使用 form key + CSRF + owner 隔离。
- 删除记录清理 KnowledgeItem/KnowledgeTag。除“新建知识记录”外，已于 2026-12-14 补建 `GET /knowledge/backfill` 与 `POST /knowledge/backfill/{record_id}`：只列出/接受当前 owner、未删除且 `record_kind=KNOWLEDGE` 且尚无 KnowledgeItem 的记录；普通 MEMORY/UNCLASSIFIED 不得补建，跨 owner/不可见记录 404，CSRF 必填，重复创建仍受唯一约束保护。补建复用 `create_from_record(..., confirm=True)`，不复制或改写正文，不把普通记忆自动转成知识。

### 测试设计与真实结果

- 覆盖正文只读、类型/origin 匹配、来源状态、标签筛选、跨 owner、Web 新建与删除。
- 2026-12-14 新增补建 Web 用例，覆盖普通记忆不可补、跨 owner 404、CSRF 403、成功后正文不变及重复创建不增加条目；`tests/knowledge/test_knowledge_web.py` 整个文件 **3 passed**。
- `tests/knowledge/test_knowledge.py` 服务 6 项及 Web 流程实际通过；最终知识相关数字随 T22/T23 合并统计。

## T22 知识 AI 建议与相似提示

### 范围与规则

- `KNOWLEDGE_ORGANIZE` 仅允许 `KNOWLEDGE/NORMAL`，使用独立提示词 `memory.knowledge.organize` v1、`knowledge-suggestion-v1` 严格输出契约。
- AI 成功只创建 `KnowledgeSuggestion(PENDING)` 与 `KnowledgeTag(CANDIDATE, origin=AI)`，不直接改正式类型、来源或已确认标签。
- 建议保存 prompt_id/version/sha256 和当次 `SourceRecord.content_hash`。接受/编辑/拒绝/稍后均由用户操作；接受时只把勾选的标签转 CONFIRMED，未勾选保持候选；拒绝时该建议的候选标签转 REJECTED。
- 未显式提交 `source` 时保留现有来源；Web 只有勾选“应用来源建议”才提交来源对象。建议中的空字段不自动视为已核实。
- 相似提示只用 Unicode NFKC + 空白折叠 + SHA-256，同 owner、不同条目；方法仅 `NORMALIZED_EXACT`。只提示和忽略，不自动合并/删除，不把全库发送给模型。
- 删除知识条目清理 Suggestion、Similarity 和 EventLink。
- 授权 Web 为 KNOWLEDGE_ORGANIZE 设置正确 schema；建议审核、相似扫描/忽略均要求登录、owner 和 CSRF。
- 未实现自动定时扫描、语义相似、来源联网核实或拒绝后的永久不再推荐。

### 测试设计与真实结果

- 覆盖 AI 不覆盖正式条目、接受选定标签与编辑来源、拒绝/稍后、错误 hash、规范化精确相似与忽略、跨 owner、CSRF、删除联动、提示词注册表/hash。
- 建议服务最初 **5 passed**；接入统一分派和 input_hash 后，知识+事实+风格定向 **36 passed**；新增建议 Web 2 项随该组通过。
- 提示词配置异常在模型调用前映射为 `PROMPT_CONFIGURATION_BLOCKED`；已用会抛 `PromptError` 的假注册表和禁止调用的网关完成动态测试，结果 `not_sent=True`。

## T23 事件关联、导出、组合筛选与 R1b

### 范围与规则

- `KnowledgeEventLink` 只连接同 owner 的 KnowledgeItem 与 `CurrentArchive`；后者代表用户已确认事件。保存 source_record_id、archive_version、archive_hash、可选备注和 `created_by=USER`。
- 同一知识与档案关联幂等；可解除，不删除双方正文。未确认/跨 owner 档案拒绝。不表示因果、影响或语义相关。
- 2026-12-14 负责人要求：当 CurrentArchive 的 `version` 或当前正文 hash 与关联保存值不一致时，知识页必须显示“档案已有新版本，请重新确认关联”。`POST /knowledge/links/{link_id}/reconfirm` 仅在 CSRF、owner 和档案仍存在且为当前正式版时更新该关联的 `archive_version/archive_hash`；不修改知识或档案正文，不推断新的因果关系。用户也可解除关联。
- 记忆库组合条件：记录日范围、事件日期范围、状态、关键词、已确认人物、关联知识类型；所有条件 AND。
- 知识库组合条件：类型、来源、已确认标签、关键词、记录日范围、关联事件日期范围、已确认人物、指定档案；所有条件 AND。事件日期只按来源记录中明确的 DATE 值过滤，不猜测模糊日期。
- 导出仅包含本次选中的来源记录及其知识条目，不夹带其他知识；DAY/RECORDS 范围规则与最多 50 条限制不变。
- `knowledge/index.json` 和 `knowledge/NNN.md` 包含知识正文、类型、origin、来源、全部标签状态、建议状态/prompt 元数据、明确事件关联及关联时版本/hash。完整提示词和模型原始请求/响应仍不导出。
- 删除知识清理其关联、建议和相似记录；删除记忆/档案清理指向该档案或来源记录的关联。
- R1b 合成旅程覆盖：知识 AI 建议→接受标签→关联已确认事件→组合筛选→导出→解除关联；未确认/跨 owner 事件拒绝。

### 测试设计与真实结果

- `tests/knowledge/test_links_export.py` 共 **5 项**：跨 owner/未确认档案、幂等、组合筛选、导出元数据、未选知识不夹带、双向删除清理；最初 4 项通过，新增范围隔离后相关定向 **18 passed**（与 T19/T20/T22/R1b 合并运行）。
- 导出 commit 故障注入测试验证：ZIP 已生成但数据库提交失败时返回 503，本次目录/ZIP 被清理。
- `tests/e2e/test_r1b_journeys.py` **2 passed**。这是 Fake/合成数据的服务级端到端，不是真实模型质量、真实飞书、浏览器跨平台或生产迁移验收。
- 该测试只覆盖“commit 抛异常且清理成功”；磁盘满、进程被强杀、清理本身失败等中断场景仍未全部验证。
- T19 连续处理/冲突/导航与 UX-Q08 主动帮助/风格暂停：`tests/days` 最终 **17 passed**。期间并行写入曾导致 `_notice_text` 调用使用 `advanced` 但函数定义漏参，出现 9 个 500；已补齐关键字参数、在成功跳转 URL 标记 `advanced=1`、保留帮助面板的 `help=1`，并复跑全目录 17 passed。该失败已修复并保留在本轮排查记录，不宣称从未发生。
- 2026-12-14 新增关联过期提示与重新确认 Web 测试：改版前无提示，修改 version/current_text 后出现指定文案；无 CSRF 返回 403，不可见/不存在 ID 返回 404；本人带 CSRF 重新确认返回 303 并更新版本/hash，随后提示消失，知识和档案正文均不变。建议 Web 文件最终 **4 passed**；与关联导出等组合曾 **9 passed**。
- 真实浏览器验收（合成临时库、仅 127.0.0.1、Chromium 内核、约 454×756 窄屏）：登录成功；`/knowledge/backfill` 实际补建成功并回 `/knowledge`；过期提示可见，点击重新确认后消失且双方正文保留；`/days/2026-12-14/compare`、`/library`、`/people`、`/exports`、`/deletions` 可打开且无错误/横向溢出；单日导出预览显示 3 条记录、2 条知识；浏览器控制台无错误。未执行真实 ZIP 下载、删除提交、桌面宽屏、Safari/Firefox、真机、键盘全流程或读屏验收。
- 第二轮默认全量：**600 passed，0 failed，1 skipped，1 deselected，42 warnings in 177.86s**。跳过为 Windows 符号链接权限；deselected 为官方飞书 SDK 契约组。此前第一轮 593 passed/4 failed 的失败记录保留在 `docs/progress.md`，未通过删测试掩盖。之后第三轮全量遇 E 盘空间不足：587 passed、14 个 SQLite setup errors，受影响组单独重跑 21 passed；未将其包装成单次全量零错误。新增知识页测试文件 3 passed。

## 2026-12-15 验收缺口整改（最新规则）

负责人明确批准：T17 仅确认开发里程碑；风格只展示最新；已有知识条目改人生记忆禁止；人物改名和知识类型修正都做；档案到知识反向关联补齐。详细 AC 与逐项证据见 `.trae/specs/T18-T23-acceptance-remediation/spec.md`、`tasks.md`。

- **T19**：待处理队列只包含已有 DRAFT 草稿，或存在 CANDIDATES_PENDING 事实运行且至少一个 FactCandidate 的 MEMORY 记录；无候选/失败/无运行记录计入 `unavailable`，不阻塞下一条。当天全部记录导航保留，不可审核页显示“暂不可审核”和 `/records/{id}` 原话入口；直接 POST 仍不能绕过 ReviewService。
- **T20/T23**：`RecordUpdateService.update_text` 同事务调用 `PersonService.refresh_stale`；知识 person_id 查询增加 SourceRecord 同 owner、未删除、content_hash 与 PersonMention 匹配条件。新增 `POST /people/{id}/rename`，仅改目标 Person 的显示名，不合并同名；空名/超长 409，CSRF 403，跨 owner 404。
- **T21/T19/T23**：已有 KnowledgeItem 的来源记录在 `CaptureService.update_metadata` 中禁止改变 record_kind，固定 `KNOWLEDGE_KIND_LOCKED`，整次元数据更新不提交；网页禁用 MEMORY/UNCLASSIFIED 并解释。没有 KnowledgeItem 的 KNOWLEDGE 记录仍可改 MEMORY。新增 `POST /knowledge/{id}/classification`，允许合法类型/origin 修正，不修改正文、来源字段、标签或关联。
- **T22**：知识页支持 `suggestion_status=PENDING/LATER` 和数量切换；LATER 可重新接受/编辑/拒绝。新增 `POST /knowledge/tags/{id}/review`，仅同 owner、AI、CANDIDATE 标签可确认/拒绝，重复审核 409，跨 owner 404，CSRF 403。候选标签有独立处理区和知识定位；相似扫描表单不再依赖 suggestions/similarities，始终显示；新增 `item_id` 精确聚焦。
- **T23**：`GET /archives/{record_id}` 按 owner+archive.id 显示关联知识摘要、类型、来源正文、备注和知识页链接；archive version/hash 失配时显示“档案已有新版本，请重新确认关联”。确认仍在知识页并需要 CSRF，不在档案页隐式改关联。
- **验证**：每项先补真实 Web/服务回归并记录修复前失败。首轮默认全量 **683 passed**；独立 R1 发现旧批次伪造采用、幂等绑定、异常来源 owner 和非法建议类型后继续整改，R2 又发现知识搜索主查询缺少来源 owner 条件，均已补回归并修复。I-6 后最终默认全量 **690 passed、0 failed、1 skipped、1 deselected、69 warnings in 175.92s**，离线 SDK **1 passed、691 deselected**；详见 `docs/progress.md` I-7 与 `review.md`。33 个 Jinja 模板以应用过滤器全部编译通过。Chromium 内核、临时合成库、127.0.0.1:8876 实际走查：T19 混合记录计数/下一条/无候选出口、T18 风格区、T22 建议切换/标签/扫描/类型表单、T20 改名入口均可见；档案反向知识、备注和跳转聚焦 PASS。后续 R1/R2 安全修复由独立临时库探针与定向测试验证，未再次做完整浏览器走查。未执行真实模型、真实飞书、真实 ZIP/删除/备份、跨浏览器/读屏/真机或生产验收。

## 数据库与迁移

- 0011 风格候选；0012 人物；0013 知识；0014 知识建议/相似；0015 知识事件关联；0016 建议 input_hash。
- 临时新库执行 `upgrade head` 成功；`alembic check` 初次发现风格 `item_id` 索引模型声明缺失，补 `index=True` 后返回 `No new upgrade operations detected`。
- `0016 → 0015 → 0016` downgrade/reupgrade 成功，current=`0016_knowledge_input_hash`。
- 备份清单当前要求同一 revision；旧版本备份负向测试同步使用 0015。未做真实数据备份/恢复。

## 尚未完成或未验证

1. 负责人已于 2026-12-14 逐项复核 T18—T23，接受/批准与待确认项见决策记录；本轮整改已完成并通过全量，但 Q11 性能、T18 风格边界、T19 冲突/手机、T20 改名/解除关联、T21 筛选和 T23 完整浏览器验收仍需按具体项目复核。R1b 不等于全部 PRD 验收或发布批准。
2. 未调用真实模型，E06 的事实准确性、风格文学质量、知识分类/标签质量、提示词抗注入和成本均未评估。
3. 未做完整浏览器 UX/可访问性/桌面宽屏/多标签并发验收；已完成一次 Chromium 内核约 454×756 窄屏核心流程，以及本轮帮助面板真实点击（`help=1` 展开、文案完整、无横向溢出）。最后一次冒烟的合成记录未进入当天可比较集合（页面 0 条），因此“确认/稍后并下一条”**未完成真实浏览器点击**，只有 `tests/days` 自动化证据；应用锁另做 60 秒闲置→`/unlock`→密码解锁→返回隐私页的真实浏览器闭环，控制台无错误。TestClient 与真实浏览器均不能替代完整键盘、读屏和真机矩阵。
4. 已有 KNOWLEDGE 记录补建页面和档案新版本提示已补齐；仍未实现知识自动关联/语义相似、人物别名与手动合并。
5. 统一 CLI `run-worker --once --fake` 已在空队列临时库冒烟通过（`WORKER_ONCE job_id=NONE`），但仅用于 dev/test 显式合成执行；真实模型 CLI 尚未接线，不得宣称生产 Worker 已可运行。
6. 没有后台调度、多实例 Worker、完整故障恢复、磁盘满/中断、真实数据迁移或异地备份证据。
7. 删除仍不保证 SQLite WAL、空闲页、旧备份或磁盘层彻底擦除。
