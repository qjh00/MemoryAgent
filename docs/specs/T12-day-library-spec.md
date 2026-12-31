# T12 逐日整理与基础档案库 SpecDD

- 日期：2026-12-14
- 状态：**2026-12-15 负责人明确“T12 通过”，日历、日视图、状态筛选与基础档案库人工复核通过**。当前“日历”是最近记录日入口＋前后一天，不是完整月历；语义搜索、性能容量、桌面/真机/读屏完整验收不在此结论内。
- 范围：REV-003/005、LIB-001/002/003；不实现 T20 人物筛选和 T21 知识筛选。

## 1. 日期口径

- 记录日：`SourceRecord.record_date`，由 T04/T05 按 Asia/Shanghai（UTC+8）从接收时间计算；跨日补记仍属于实际接收并记录的那一天。
- 事件时间：`event_time_precision/event_time_value/event_time_text` 以及确认稿的 uncertainty，独立显示，不参与记录日归组。
- 日视图必须同时展示两类时间；UNKNOWN 不隐藏、不变成“无记录”，只显示“事件时间未知”。

## 2. 状态口径

每个未删除、当前 owner 的 SourceRecord 恰好归入一个主状态，优先级：

1. CONFIRMED：存在 CurrentArchive；若最新 item 失败，另显示“最近任务失败”标记，不隐藏当前档案；
2. REJECTED：无 CurrentArchive，且 ReviewDraft.status=REJECTED；
3. LATER：无 CurrentArchive，且 ReviewDraft.status=LATER；
4. FAILED：无 CurrentArchive/REJECTED/LATER，且最新 item 为失败/未知/阻断；
5. PENDING：其余情况，包括已有候选但尚未建草稿、DRAFT、QUEUED/RUNNING 和无任务记录。

状态数量与同一筛选下的记录列表使用同一查询条件。计数可点击进入对应记录列表；失败项可转到 job 详情，待核对项转到 review，确认项转到 archive。

## 3. 输入/输出与异常

- `/days/{date}`：date 必须为合法 `YYYY-MM-DD`，否则 404；空日期显示“这一天还没有记录”，不是系统错误。
- `/library`：支持 `record_date_from/record_date_to`、`event_from/event_to`（仅 DATE 精度可比较）、`status`、`q`、`page`；非法日期/状态返回可理解的 400 页面，不静默忽略。
- 正式档案列表只包含 CurrentArchive；草稿、拒绝和稍后只能从日视图/审核入口查看，不混入正式时间轴。
- 关键词 q 为普通子串，最长 100 字符；只匹配未删除原话和当前确认正文，不搜索已拒绝/稍后草稿、模型原始自由文本或密钥字段。空结果与无档案分别显示。
- owner 隔离、登录和 CSRF（本任务仅 GET，无新写操作）；跨 owner ID 不泄露。分页 page>=1，每页 50，超出末页显示空结果和返回入口。

## 4. 验收与测试

合成跨日补记、未知事件时间、各状态、未确认草稿、失败任务、关键词、日期范围、空日、无档案、无结果、分页和 owner 隔离；验证计数与实际列表一致、记录日不按事件日重排。真实浏览器桌面/移动 390px 检查另行记录；未检查前不宣称无横向溢出。

## 5. 不做事项

不做人物/知识组合筛选、全文索引、语义/自然语言检索、无限滚动、性能容量承诺、日级一键确认或自动生成日汇总。

## 6. 真实结果

- `tests/library` 与 `tests/review` 合并运行：**16 passed，8 warnings in 4.17s**。
- 已验证状态计数与列表一致、跨日补记仍归记录日、事件日期独立筛选、UNKNOWN 不消失、默认档案库排除草稿、普通关键词搜索原话/确认正文、空日/无结果/非法参数/登录。
- 真实浏览器约 454px 窄屏下 `/days`、`/reviews`、`/archives`、`/library` 的 scrollWidth 均不大于视口；390px 和桌面宽屏未实测。
- 未做性能容量测试，不承诺大数据量下计数速度；关键词为普通子串，不是全文索引、语义检索或自然语言问答。

## 7. 2026-12-14 导航补齐（负责人批准）

- 人工复核准备时发现 `/calendar` 仍是“日视图尚未接入”的早期占位页，真实 `/days/{date}` 和 `/library` 缺少主导航入口。负责人选择“先修导航入口”，并确认可直接读取独立演示库状态。
- `/calendar` 改为查询当前 owner 最近一条未删除记录的 `record_date` 并 303 到 `/days/{YYYY-MM-DD}`；无记录时按 UTC+8 跳今天。不读取正文、不按事件日期重排、不跨 owner。模型 `record_date` 为字符串，首次实现误调用 `.isoformat()` 导致 500，已由失败测试和临时异常堆栈定位并修正，临时调试代码已移除。
- 日视图增加前一天/最近记录日/后一天/档案库导航，前后日期保留可选 `status` 筛选；补齐页头与 `active=calendar`。`/library` 补页头和 `active=settings`；“我的”模板增加档案库与逐日整理入口。未新增月历组件、全文搜索或新写操作。
- 新测试覆盖有记录时跳最近日期、前后日期链接、档案库入口；旧 shell 测试从“尚未接入”改为空日真实文案。导航＋shell＋days 定向 **27 passed**；32 模板、compileall、`uv lock --check` 通过。
- 演示库实际只读状态：原有两条候选仍为 DRAFT、archive=0，未臆测用户 T11 操作结果；另新增三条 T12 专用合成记录：CONFIRMED `8fbe1e2f-dc78-4fe0-897b-74fa9e03e62d`、LATER `fa1aa010-2fd8-4d52-9db7-62001fbade62`、REJECTED `65adb763-6de1-43e8-9814-0d9b9124e8fe`。未修改原有两条草稿。
- Chromium 实测 `/calendar` 到 `/days/2026-12-14`，当天 5 条列表与 2 待核对/1 确认/1 拒绝/1 稍后一致；档案库默认共 1 条且仅 T12 正式档案；`q=合成公园` 命中，`q=合成书店`（只在稍后草稿）为 0；无横向溢出。最终全量数字另记 `docs/progress.md`，用户人工验收仍待完成。
