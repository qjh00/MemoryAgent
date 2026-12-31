# T13 单篇/单日/小批导出 SpecDD

- 日期：2026-12-14
- 状态：**负责人于 2026-12-15 明确“T13 通过”，本轮人工下载与一次性验收完成**；同范围再次导出问题已修复。E10 真实数据迁移、跨平台恢复和用户本机文件清理不在本次通过范围
- 范围：DAT-001/004、NFR-006；E10 离线部分。知识条目和用户确认知识关联在 T23 前不存在，不伪造字段或声称已导出。

## 1. 范围与预览

支持：单条 record_id；单个 UTC+8 record_date；显式小批 record_id（1—50 个，且必须属于当前 owner）。预览在执行前列出记录数、有当前正式版数量、仅原话数量、未知/冲突标记、将包含的字段和不包含项。

已删除、非当前 owner、不存在 ID 不进入导出；若显式清单中任一 ID 不可见，默认整体拒绝并显示不可见数量，不静默扩大或缩小范围。日期范围内已删除记录自然排除；若部分记录在导出过程中删除，导出快照以同一数据库事务读取时为准，并在 manifest 标记 `partial_deletion`，不能宣称包含已删除内容。

## 2. 文件格式

ZIP 内：

- `manifest.json`：schema_version=`memory-export-v1`、导出 ID、生成时间、范围、记录数、内容清单、不支持项、每条记录 ID/记录日/事件时间/内容 hash/草稿状态（不含已丢弃草稿正文）、当前档案 ID/version/confirmed_at、来源关联和运行元数据。
- `records/<safe-index>.md`：每条记录一个 Markdown，包含原话、当前正式版（若有）、记录日/事件时间、未知/冲突标记和来源引用。文件名只用序号，不使用用户标题或任意路径。
- `index.json`：可被标准 JSON 工具读取的完整结构化索引；正文使用 UTF-8、ensure_ascii=False。
- 不包含：密钥、session、CSRF、密码 hash、完整提示词、模型请求正文、原始模型自由响应、已拒绝/稍后草稿正文、旧确认版、其他 owner 数据、飞书令牌。
- 运行元数据仅 prompt_id/version/sha256、模型标识、任务/项目状态、错误类别、Token 用量；不含输入正文。

## 3. 安全与生命周期

- 所有 Web 操作要求登录、CSRF（POST）和 owner 隔离；跨 owner 下载统一 404。
- 导出记录使用随机 UUID，文件位于工作区 `exports/<export_id>/`，ZIP 文件名随机；拒绝路径穿越和符号链接。`exports/` 已被 gitignore，不写 C 盘备份目录。
- **Q12 已由负责人批准的正式首版策略**：未下载 ZIP 最长保留 15 分钟；同 owner 一次性下载成功后立即尝试删除 ZIP 与临时目录；后续清理仅删除本系统创建且过期的导出目录。下载响应使用 FileResponse，下载后清理需避免 Windows 句柄未释放：先由响应 BackgroundTask 在文件发送完成后删除。未下载文件没有后台定时清扫，删除失败须如实报告，不能声称所有残留均已擦除。
- 重复提交使用 owner + form_key + request_hash 幂等；同键不同范围拒绝。生成失败写 FAILED，不留下可下载的半包；重试必须使用新键或显式重试动作。
- 不做公开发布、外部上传、分享链接、静态加密或长期归档。导出文件与数据库同样是敏感副本。

## 4. 测试与验收

空范围、单篇、单日、小批 50 条上限、显式 ID 含越权/删除/不存在、部分删除、重复提交、同键不同 hash、路径穿越、伪造 export ID、跨 owner 下载、过期文件、ZIP  Slip（条目路径）、中文和 emoji UTF-8、未知时间、来源关系、无正式版、秘密扫描、标准库 zipfile/json/Markdown 文本读取、下载后清理和中断失败。

E10 只在合成数据上执行；通过不等于真实平台迁移、知识关联或生产秘密扫描全部完成。

## 5. 不做事项

不做 PDF/EPUB、传记排版、附件/飞书平台副本导出、知识条目（T23）、完整提示词、自动定期导出、公开分享、加密或跨平台无损恢复承诺。

## 6. 真实结果

- 2026-12-14：`tests/exports` 最终 **12 passed in 3.73s**。覆盖空范围、单篇/单日/50 条正向边界/51 条拒绝、重复 ID、不存在/已删除/跨 owner、中文与 emoji、未知/冲突时间、无正式版、草稿正文与秘密排除、ZIP 条目安全、幂等重放/同键异范围、过期、文件缺失、路径逃逸、生成失败、Web 登录/CSRF/404、一次性下载和清理失败日志。
- 迁移 `0009_exports`：临时数据库 `upgrade head` 后 `alembic check` 报告 `No new upgrade operations detected.`；`downgrade 0008_review_archive` 后重新 `upgrade head` 成功。
- 修复的真实问题：Web 日期在不同会话工厂下可能为字符串，改为 ISO 文本安全格式化；后台清理误把数据库路径传给需要 Engine 的 `create_session_factory`，改为应用 runtime 的统一 session factory；同步 BackgroundTask 与当前 Starlette 的 await 约定不兼容，改为异步包装并在线程执行；清理异常不再静默，记录仅含 export_id/异常类型的错误日志。
- `partial_deletion` 只标记选定后在当前会话观察到的软删除；SQLite 事务快照下，不声称检测其他连接的并发删除。没有实现中断 ZIP 的断点续传或过期文件后台清扫任务；过期时下载会标记 EXPIRED，未下载文件仍需后续清理机制。
- Q12 的 15 分钟/一次性下载后删除已由负责人于 2026-12-14 批准为正式首版策略；没有静态加密、公开分享、附件、飞书副本、旧版正文或额外知识全库导出。

## 7. 2026-12-15 再次导出与入口修复

- T13 人工复核准备时发现：预览表单的 `idempotency_key` 固定为 `export-<scope hash 前 16 位>`，而服务层永久按 owner + key 复用任务。同一日期首次下载后，再次预览/生成只会返回旧 DOWNLOADED 任务，无法生成新 ZIP；内容变化后也不能用同一默认键重新导出。
- 负责人批准“先修再验收”，首次人工范围选择 2026-12-14 全部可见记录。修复仅在 Web 预览层：每次 `POST /exports/preview` 使用 `secrets.token_urlsafe(24)` 生成新的 `web-export-...` 键并隐藏提交，不再要求用户理解/编辑内部键。同一份预览表单重复 POST 仍使用相同键并返回原任务；同键不同 request_hash 仍拒绝。`ExportService.create` 的既有幂等语义、50 条上限、owner/CSRF、ZIP 内容与一次性下载均未改变。
- “我的”在档案库/逐日整理旁增加“数据导出”入口；导出新建、预览和详情补齐页头标题及 `active=settings`。没有新增公开分享、外部上传、定期导出或静态加密。
- 新 Web 测试先实际失败于两次预览键相同，随后验证：两次预览键不同；同一表单首次创建和重放均 303 且 Location 相同；第二个键创建不同任务，数据库共 2 个 job。`tests/exports`＋shell **19 passed**；32 模板、compileall、`uv lock --check` 通过。最终全量数字另记 `docs/progress.md`。
- 人工验收需实际下载并用 ZIP/Markdown/JSON 工具查看；自动化检查不等于用户已确认 E10 可迁移性或跨平台恢复。下载后 Windows 文件句柄、清理失败、15 分钟过期和删除后撤销旧导出仍需按 T13/T14 分别核对。
- 一次中间回归为 **519 passed，1 skipped，1 deselected，0 failed，18 warnings in 82.96s**；当时并非最终全量口径。
- 2026-12-15 T13 最终代码全量回归：**665 passed，1 skipped，1 deselected，0 failed，64 warnings in 200.62s**。负责人随后明确“T13 通过”。未执行真实数据 E10、完整真实浏览器视觉/键盘验收或跨平台恢复。
