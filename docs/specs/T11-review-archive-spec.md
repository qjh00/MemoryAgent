# T11 证据核对、人工确认与当前正式档案 SpecDD

- 日期：2026-12-14
- 状态：**2026-12-14 负责人明确“T11 通过”，草稿编辑、稍后/拒绝、确认与当前档案人工复核通过**；旧版本树、多标签完整并发、桌面/真机/读屏验收不在此结论内
- 范围：FACT-005、REV-001/002、CAP-008、LIB-001；ARCH-Q01 采用**单条记录确认**，不做日级一键确认或跨记录事件组。

## 1. 核心对象与输入输出

1. `FactCandidate`：T10 模型原始候选，保持不可变；不把它当正式事实。
2. `ReviewDraft`：每个 source_record 至多一份当前审核草稿，保存用户可编辑正文、结构化时间/不确定性、状态、version 和 base content hash。初始化自该记录最新成功 run 的候选；若有多事件，正文按明确分隔列出，用户可删除不要的段落。
3. `CurrentArchive`：每个 source_record 至多一份当前确认正文；只保留当前版，不保存完整历史。确认时保存 confirmed_text、事件时间标记、来源关联、确认时间和 version。
4. `ArchiveSourceLink`：当前档案到记录、候选/草稿及内容 hash 的关联；用户补充没有原文区间，来源类型为 USER_ADDED，不得伪造 LOCATABLE。

动作：保存修改（仍在审核）、稍后、拒绝、确认当前版。保存不等于确认；采用风格不属于 T11。

## 2. 业务规则

- 所有查询和变更按 owner 隔离；不存在、跨 owner 统一 404。Web 必须登录和 CSRF。
- 确认事务内重查 source_record：未删除、仍为 NORMAL、content_hash/content_version 与草稿 base 一致；否则 `REVIEW_SOURCE_CHANGED`，不得覆盖正式档案。STRICT 同样阻断并提示重新处理。
- 草稿使用乐观锁 version。表单 version 不匹配返回 `REVIEW_DRAFT_CONFLICT`，不覆盖用户修改；重复确认相同确认幂等键返回同一档案，不同内容重复提交不覆盖较新版本。
- 已有 CurrentArchive 时，页面和确认表单必须显示“将替换该记录当前确认版，旧确认正文不可回查”，并要求 `acknowledge_overwrite=yes`；未勾选不执行。
- 无有效证据的模型内容不能确认。初始化时只纳入 T10 已 LOCATABLE 的候选；用户手工新增/修改的段落必须整体或明确标记 USER_EDITED/USER_ADDED，而不是继承原证据。保留未知或冲突时，必须在 `uncertainty_json` 保留 UNKNOWN/CONFLICT 标记，程序不自动补日期或裁决。
- 拒绝只把草稿置 REJECTED，不删除原文和候选；之后可重新初始化/手工处理。稍后为 LATER，不重新调用模型，不丢失已保存正文。
- 确认后草稿状态 CONFIRMED；CurrentArchive 可只读查看。原始 SourceRecord.current_text 不变。
- 不做自动语义蕴含判断。LOCATABLE 仅表示引用可定位；STALE/UNRESOLVED/USER_ADDED 明确区分。

## 3. 异常与安全边界

空正文、超长正文、非法状态/时间精度、错误 owner、错误 CSRF、过期表单、并发版本冲突、原文变化、删除/STRICT、覆盖未确认、重复幂等键、无有效候选均须有测试。错误页不回显其他记录正文；审计只记 ID/动作/结果，不记正文。

## 4. 验收与测试

合成记录走通“候选→草稿→编辑→确认→当前档案”；拒绝/稍后不产生档案；未知/冲突标记保留；用户补充标 USER_ADDED；原文变化、越权、并发、重复提交和覆盖确认均阻断；原文不变。Web 三栏在窄屏分段显示，具体浏览器/移动视觉检查另做，不宣称已通过。

## 5. 不做事项

不做日级确认、跨记录事件合并、人物身份确认、风格稿、档案库复杂筛选/全文检索、旧确认版本树、自动后台重试和真实模型质量判断。

## 6. 真实结果

- `tests/review`：**12 passed in 3.03s**（7 个服务规则 + 3 个 Web + 稍后/幂等、删除/STRICT 等补充；后续模板回归断言加入后待最终复跑）。
- `0008_review_archive` 临时新库 upgrade、`alembic check`（No new upgrade operations detected）、downgrade 0007、reupgrade 成功。
- 真实浏览器在约 454×756 视口验证日/审核/档案/库页面无横向溢出，保存按钮实际 POST 303，草稿版本 2→3。发现并修复：确认必填复选框会拦截“保存/稍后/拒绝”，已为非确认按钮增加 `formnovalidate`。
- 390px、桌面宽屏、完整键盘流程和视觉验收尚未验证；不能宣称移动端全部通过。
- 限制：来源关联按候选原句是否仍包含在确认正文中保守匹配，未做逐句语义对齐；用户改动统一标 USER_EDITED。覆盖只保留当前确认正文，不提供旧版回查。并发条件 UPDATE 仅保护草稿版本，多实例/多标签的确认键冲突仍需后续审查。

## 7. 2026-12-14 人工复核前修复：网页确认重放与覆盖文案

- 负责人在 T10 通过后批准“先修幂等和文案”，继续使用独立 `t10-review-demo.sqlite3`。
- 新增完整 Web 表单重放测试：先 GET 初始化草稿，再以 version=1、固定 confirm_key 和正文 POST。首次 303 后，同一表单原样重放曾实际返回 **409**。根因是 `CurrentArchive.draft_version` 保存确认后的版本（2），而重放表单携带确认前版本（1）；旧幂等分支直接比较二者。
- 修复：在 owner 隔离范围内按记录和 confirm_key 查找现有档案；同键同正文时允许 `version ∈ {archive.draft_version - 1, archive.draft_version}`，分别兼容未刷新的网页表单和已刷新的 ORM 对象。返回原档案，不新增第二份当前档案。同键不同正文、version=99 等不匹配版本仍 409，不覆盖后续编辑；首次确认的草稿版本、来源 hash、未知项和覆盖确认校验不变。
- `app/review/service.py` 增加 `hmac.compare_digest` 比较确认键。它不是身份认证替代品，登录、CSRF、owner 和草稿版本仍是前置边界。
- 日审核覆盖勾选文案由“保留历史版本”改为“旧确认正文不可回查”，与第 5/6 节的单当前版事实一致；单条审核页原本已是正确文案。
- 真实回归：`tests/review`＋`tests/days` **32 passed**，其中旧服务层幂等测试先因只允许确认前版本而失败，补充兼容已刷新版本后通过。32 模板编译、compileall、`uv lock --check` 通过；最终全量数字另记 `docs/progress.md`。
- 待负责人验收：第一条合成记录用于编辑/保存/首次确认/当前档案；第二条用于稍后/拒绝。覆盖已有档案需在首次确认后另行明确操作，不把重复提交当成第二次覆盖。完整多标签并发和旧版本树仍不支持。
