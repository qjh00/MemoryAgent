# T14 删除、删除清单与防复活基础 SpecDD

- 日期：2026-12-14
- 状态：**负责人于 2026-12-15 明确“T14 通过”，本轮人工删除/旧导出撤销验收完成**；最终全量 667 passed。旧备份完整恢复演练在 T15，E04 整体（生产切换、RPO/RTO 等）仍未全部通过
- 需求：DAT-002、SEC-007、NFR-001；ARCH ADR-005；EX-18。
- 范围：R1a 已有的 SourceRecord、ReviewDraft、FactCandidate/FactExtractionRun、CurrentArchive/ArchiveSourceLink、AnalysisItem 结果引用、ModelGrant 无正文快照、审计元数据和导出 ZIP。人物、知识、风格表尚未实现，不伪造其覆盖结果；飞书、供应商、用户本地副本不在控制内。

## 1. 删除对象与输入

1. `RECORD`：删除一条记录的原话正文、事件时间自由文本、草稿、事实候选/运行、当前档案及来源引文；保留随机 ID、记录日和不含正文的任务/审计元数据。
2. `ARCHIVE`：只删除当前正式档案及其来源关联，保留原话和审核草稿；档案库/日视图不再显示正式版。
3. `RECORDS`：显式 ID 小批删除，1—500 个，任一 ID 不可见则整体拒绝，不静默缩小范围。
4. `DAY`：删除指定 UTC+8 记录日当前未删除记录；空范围拒绝。
5. `ALL`：删除当前 owner 全部未删除记录；必须输入精确短语“删除全部”。

所有确认要求 owner、登录、CSRF 和幂等键。预览只返回数量与影响，不回显正文。取消不写操作、不改数据。新请求遇到不存在、跨 owner 或已删除 ID 默认 404/400；同一幂等键与同一请求哈希重放返回原操作，同键不同请求拒绝。

## 2. 数据规则

- `source_record.current_text` 改为固定无意义标记 `[记录已删除]`，重算 content_hash，清空 event_time_text/value，精度置 UNKNOWN、状态 NONE，设置 deleted_at/delete_scope_id。数据库 CHECK 仍要求正文非空，因此不能用空字符串假装物理行消失。
- 删除 ReviewDraft、FactCandidate、FactExtractionRun、ArchiveSourceLink、CurrentArchive；AnalysisItem.result_ref 置空，保留 input_content_hash/version、任务状态、ModelCall 的提示词和 Token 元数据。授权快照本来就不含正文，不据此声称删除模型供应商副本。
- 审计只记录 operation/scope ID、数量、模式和状态，不记录正文、哈希、搜索词或 diff。
- 同事务写 `deletion_operation` 与 `deletion_tombstone`。tombstone 只含随机 ID、owner/operation ID、目标类型、record/archive ID、删除时间，不含正文。
- 已 READY 的旧导出 ZIP 可能含被删正文：撤销下载状态并尽力删除对应 ZIP/目录；文件删除失败不得隐藏，操作返回 `PARTIAL_FAILURE` 和安全错误码。新导出只读取未删除记录。

## 3. 独立删除清单与恢复重放

- 数据库 tombstone 之外，将每次操作作为一行 JSON 追加到 `data/deletion-log/deletions.jsonl`；测试用临时路径，应用可用 `app.state.deletion_log_path` 覆盖。
- 数据库提交成功后同步追加并 fsync，再把 `manifest_synced` 置 true。追加失败时操作仍如实显示 `COMMITTED_MANIFEST_PENDING`，提供重试同步；不得显示“独立清单已同步”。重复同步允许重复事件，恢复按 tombstone ID/目标幂等处理。
- T15 恢复旧备份时必须先读取该外部清单并重放；T14 提供可测试的重放函数：RECORD 清除并标记记录及关联，ARCHIVE 删除指定/该记录当前档案。重放不恢复任何正文。
- 清单文件本身不是加密或不可篡改存储；其访问控制、备份和保留期由 T15/T16 继续验证。

## 4. 异常与安全边界

- 数据库异常回滚，不产生“已删除”成功结果；文件系统清理与外部清单失败单独报告，不回滚已经提交的数据库删除。
- 跨 owner 统一不可见；路径只使用服务端导出 job 中的受控相对路径并检查位于 export root 内，不接受用户文件路径。
- 不声称擦除 SQLite 空闲页、WAL、旧备份、文件系统、飞书或模型供应商副本。备份最迟 7 天清除是 T15 目标，当前尚未验证。
- 异常高频批量操作的停止条件留待 T16；本轮仅限制单批最多 500，全部删除要求高影响短语，不宣称已实现速率/行为检测。

## 5. 测试与验收

正常：取消无变化、单条原话、仅档案、日/批/全部、幂等重放、全部短语、预览计数、删除后日/搜索/审核/档案/导出不可见。
异常/安全：跨 owner、不存在/已删除 ID、同键不同范围、CSRF、未登录、任务不得继续生成、旧导出撤销、外部清单失败可重试、ZIP 清理失败如实报告、tombstone/审计无虚拟秘密正文、恢复重放幂等。
物理限制：检查删除后的正常数据库行与新导出不含测试秘密；记录 WAL/空闲页未做安全擦除的限制。

## 6. 真实结果

- 2026-12-14：`tests/deletion` 最终 **13 passed in 5.06s**；新增测试前 review/library/exports 的相关回归曾为 **38 passed**，最终以全量回归为准。
- 覆盖单条原话、仅档案、全部短语、跨 owner/不可见 ID、同键异范围、旧导出撤销、独立清单失败/重试、旧备份状态模拟与重复重放、Web 登录/CSRF/404 和删除后搜索/审核不可见。
- `0010_deletion` 在临时数据库 upgrade/check/downgrade 0009/reupgrade 成功，`alembic check` 无新操作；GetDiagnostics 结果在最终检查时记录。
- **真实文件残留实验**：合成秘密写入、删除并提交后，主 SQLite 文件未检出该秘密，`-wal` 文件检出，`-shm` 未检出。未执行 checkpoint/VACUUM/安全擦除，因此明确不承诺“磁盘彻底清除”。T15 备份和 7 天轮换、T16 日志清理仍未完成。
- 实现采用保留 SourceRecord 随机行并清除正文的方式，因为 AnalysisItem 等历史任务外键使用 RESTRICT；这不等于物理删除所有数据库行。审计只保留 ID/计数/模式，模型调用元数据不含正文。
- 已知边界：旧导出撤销采用保守策略，高影响删除会撤销该 owner 所有 READY/DOWNLOADED 导出，而不是解析 ZIP 判断具体记录；文件删除失败返回 PARTIAL_FAILURE。没有实现后台过期导出清扫、异常高频删除检测、飞书/供应商删除或备份物理擦除。
- 独立清单默认 `data/deletion-log/deletions.jsonl`，已被 `data/` 忽略；它不是不可篡改或加密存储。完整旧备份恢复、清单与备份一致性和 RPO/RTO 留待 T15。

## 7. 2026-12-15 再次删除与备份路径修复

- 人工复核准备时复现：Web 删除预览键固定为 `delete-preview-<scope hash 前 20 位>`，而服务层按 owner + key 永久返回旧操作。第一次 DAY 删除后新增记录，再次预览同一日期仍生成相同键；提交后直接返回旧操作，新记录未进入第二次删除。RECORD/ARCHIVE/RECORDS/ALL 的固定键也有同类“新意图被旧结果吞掉”风险。
- 负责人批准“先修再验收”，并选择独立 `data/demo/t14-deletion-demo.sqlite3`。Web 两个预览入口（记录详情 GET、范围 POST）均改为每次生成 `web-delete-<token_urlsafe(24)>` 隐藏键；同一确认表单重复 POST 仍复用原操作，同键不同 request_hash 仍拒绝。服务层幂等、频率限制、范围可见性、精确“删除全部”短语和 DAY/ALL 删除前备份不变；删除三页补标题/导航状态。
- 同时发现默认删除前备份按数据库位置推算：`data/demo/*.sqlite3` 会得到 `data/demo/backup/`，不符合负责人“备份统一工作区 `backup/`”规则。新增测试先实际观察到该路径，再改为未显式配置时统一使用项目根 `backup/`；显式 `backup_root`（测试和隔离演练）仍优先，secondary root 配置不变。
- 新增测试先分别在固定键和默认路径红灯；修复后 `tests/deletion` **26 passed in 13.68s**。compileall、32 模板编译、`uv lock --check` 通过；最终全量数字另记 `docs/progress.md`。
- 独立演示库含 3 条合成记录：ARCHIVE 用于仅删档案，RECORD 用于整条删除及旧导出撤销，DAY=2026-12-13 用于日删除；旧导出 ID `3786a620-1a47-4137-9c93-33a4d355e90a` 初始 READY。演示导出根和删除清单分别隔离在 `data/demo/t14-exports/`、`data/demo/t14-deletion-log/`，只有日删除前备份进入项目根 `backup/`。未替用户执行最终删除。
- 本轮人工验收不包含真实旧备份恢复/防复活重放（T15）、WAL/空闲页安全擦除、飞书/模型供应商/用户本机 ZIP 删除、异常高频检测或真实跨平台恢复。
