# T15 一致性备份、7 天轮换与隔离恢复 SpecDD

- 日期：2026-12-14
- 状态：**负责人于 2026-12-15 确认“按限定范围通过”：合成数据一致性备份、7 天轮换自动化、删除前备份、CLI 隔离恢复及旧备份防复活能力通过，最终全量 668 passed。** 每日自动调度、持续第二位置副本、真实 RPO/RTO、生产切换、加密/异地/磁盘满/中断和 E04 整体仍未完成，不得把 T15 扩大解释为生产级灾难恢复验收通过
- 需求：DAT-003、NFR-008、NFR-001；E04；Q10/Q12。
- 范围：仅单用户 SQLite；默认工作区 `backup/`，可选第二位置 `<SECOND_BACKUP_ROOT>`；不读取/覆盖真实数据库或既有备份；不做加密、密钥托管、异地副本、自动覆盖生产和完整灾难恢复承诺。第二位置保留策略已于 2026-12-14 按负责人决定同步为 7 天；不安装每日计划任务。

## 1. 备份

- 使用 Python `sqlite3.Connection.backup()` Online Backup API，从源库生成独立一致性 SQLite 文件；禁止直接复制活动 WAL 模式主库。
- 默认目录 `backup/`，文件名只含随机 UUID 和 UTC 时间；每次备份配套 `<backup_id>.json`，记录 schema_version=`backup-manifest-v1`、backup_id、created_at、reason、数据库文件名、size、sha256、alembic_revision、encrypted=false、删除清单相对引用。
- 原因限定 `DAILY`、`PRE_HIGH_IMPACT`、`MANUAL`；同一天 DAILY 已有有效元数据时重放返回现有备份，避免重复堆积。**2026-12-14 后续整改：新的 DAY/ALL 删除（RECORD 或 ARCHIVE 模式，后者虽只删当前正式档案，也按高影响范围保守处理）必须在删除事务写入前自动创建并验证 `PRE_HIGH_IMPACT` 备份；单条/显式 RECORDS 不强制备份。幂等重放命中既有操作时不重复备份。**
- 先写临时文件并校验 SQLite `PRAGMA integrity_check`、文件 SHA-256 和迁移版本，再原子改名并写元数据。失败删除本次临时/不完整文件，不留下 READY 假象。
- 备份是敏感未加密副本，权限按当前操作系统默认，不声称已完成访问控制加固。
- 2026-12-14 负责人指定 `<SECOND_BACKUP_ROOT>` 为第二位置，环境变量为 `MEMORY_AGENT_BACKUP_SECONDARY_ROOT`。主备份验证后复制数据库与 manifest，核对大小、数据库 SHA-256、manifest 字节一致；第二位置与主目录相同、不可写、大小/hash/manifest 不一致均报错。DAILY 复用当天主备份时仍执行第二副本补复制与校验；第二副本失败会阻断 DAY/ALL 删除。`backup-retention` 同时清理主目录与第二位置；每个清单只能在当前清理根目录内解析，数据库必须位于同一目录，用户文件和无效/损坏清单保留。

## 2. 保留与轮换

- 最多保留 7 天，以备份 created_at 与注入时钟比较；只有元数据 schema、backup_id、文件名和 SHA-256 校验匹配且超过 7 天的本系统备份才可删除。
- 不按 `*.sqlite3` 模糊删除无元数据文件，不删除用户放入 backup/ 的其他文件；元数据损坏或 hash 不匹配时保留并报告 `MANIFEST_INVALID`。
- 每次轮换返回 deleted/retained/errors 计数；删除失败如实记录，不声称空间已释放。

## 3. 隔离恢复与防复活

- CLI/服务把指定备份复制到调用方指定的工作区隔离目录，不直接覆盖源数据库，不启动对外服务。
- 校验备份元数据、SHA-256、SQLite integrity_check、外键检查和 alembic 版本；当前接受 head=`0016_knowledge_input_hash`（`BackupService.CURRENT_REVISION`）。旧版本返回 `RESTORE_SCHEMA_MISMATCH`，要求先按正式迁移流程处理，不自动跳过。2026-12-14 文档曾写仅接受 `0010_deletion`，该描述已随 R1b 迁移更新。
- 在隔离副本上打开 ORM session，读取独立 `deletion-log/deletions.jsonl` 并执行 T14 幂等重放；返回记录/档案变更计数。**当前实现要求清单文件必须存在且包含备份水位要求的操作；缺少文件或操作不完整直接拒绝。没有实现 `allow_missing_manifest=True` 危险旁路，也没有 Web 恢复入口。** 无删除历史时允许空清单文件。
- 核对 owner 绑定、SourceRecord 总行数/可见数、当前档案与来源关联数；结果写入 `restore-report.json`，不含记录正文，只含路径、ID、计数、备份检查状态和删除重放统计。备份文件自身的 SHA-256 会校验；没有实现“恢复后与当前生产库逐记录正文 hash 对比”，因为恢复期间生产库可能已有新写入。
- 恢复成功只表示“隔离副本通过这些检查”，不表示生产已切换、RPO/RTO 达标或所有附件/外部平台已恢复。

## 4. 测试与真实指标

覆盖：写入中 Online Backup、损坏文件、hash 不匹配、错误迁移版本、7 天边界、元数据损坏/用户文件不误删、删除重放、缺失清单拒绝、重复恢复、路径逃逸、报告无正文、CLI 离线执行。

使用固定合成时钟和临时目录测试；真实 RPO/RTO 只在一次明确的合成数据演练中测量并注明数据量、机器和是否含清单，不外推生产性能。每日自动调度若未安装，明确“CLI 可手动/计划任务调用，系统内后台调度未启用”。

## 5. 真实结果

- 2026-12-14：`tests/backup` **9 passed in 约 1.4s（含独立计时演练）**；其中功能套件 8 passed in 4.48s，计时演练单独 1 passed。覆盖 Online Backup、并发写线程、hash/size/损坏、7 天边界、用户文件不误删、CLI 备份/恢复错误、旧 schema 拒绝、缺失清单拒绝、隔离恢复和删除重放。
- 小型合成计时：100 条 SourceRecord、1 条删除，备份 491,520 字节；备份 0.057s，隔离恢复+删除重放 0.1212s；恢复后 100 行、99 条可见。仅本次环境实测，不是 SLA、生产 RTO 或持续复制 RPO。
- 新增 `app/backup/`、三个 CLI 子命令和 `docs/deployment.md`；无数据库迁移。`backup/` 已被忽略，默认未加密。
- 未执行：真实数据库备份/恢复、生产覆盖切换、磁盘满/备份中断、加密和密钥恢复、异地副本、附件/飞书恢复、操作系统计划任务安装。磁盘满与中断只在方案中要求，当前没有故障注入通过证据，因此 E04 不能判为全部通过。
- 每日自动备份尚需外部计划任务；应用内调度未实现。高影响 Web/服务删除前自动备份已于 2026-12-14 接入：所有确认、幂等、频率、owner/范围校验通过后，在写入 DeletionOperation/Tombstone 前备份；`create_backup` 与 `verify_backup` 任一失败均抛出 `DELETION_BACKUP_FAILED`，Web 返回 503 并回滚，不执行删除或导出撤销。当前 Session 必须没有未提交写事务，否则以 `DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION` 阻断。备份成功后数据库提交失败可能留下额外备份，不能把它说成“无残留/事务原子备份”。
- 新增 `tests/deletion/test_pre_deletion_backup.py`，覆盖 DAY/ALL 备份内容与 owner 范围、失败阻断删除/导出撤销、单条不备份、未提交写事务拒绝；本人重跑 `tests/deletion` + `tests/backup` 收集组合为 **33 passed**（该命令实际以 deletion 为主，完整备份测试由最终全量另行覆盖）。
- 恢复目标已存在时拒绝覆盖；旧 schema 不自动升级；多 owner 恢复拒绝。缺少删除清单或备份要求的操作不完整时拒绝；`allow_missing_manifest` 危险旁路未实现，也未在 Web 暴露。
- 2026-12-14 第二副本新增专项：正常复制、DAILY 复用补复制、复制失败、DAY/ALL 第二位置失败阻断删除均通过；配置读取/空值测试通过。经负责人单独批准，仅对合成 `data/demo/browser-demo.sqlite3` 执行真实 F 盘写入，备份 `4dd8dcd0-08f7-46d5-ad04-677124b9f9f3` 的主/副 SHA-256 独立计算一致。未备份正式数据库，未安装计划任务。

## 6. 2026-12-15 删除前旧备份的真实防复活演练

- 原有 `test_isolated_restore_replays_deletion_and_writes_safe_report` 是先删除、再备份，主要验证清单重放和报告无正文，不能单独证明“删除前旧备份里的正文不会复活”。新增 `test_restore_pre_delete_backup_replays_later_record_and_archive_deletions`：两条记录均先确认有正式版，创建删除前备份并直接查询备份正文；随后一条执行 RECORD、另一条执行 ARCHIVE，再恢复该旧备份。
- 自动化结果：备份确实含整条记录原话和另一份正式版；恢复并重放后 RECORD 原话变为 `[记录已删除]`、`deleted_at` 非空，其正式版和关联消失；ARCHIVE 目标正式版消失，但原记录正文保留且未删除；当时共重放 1 条 RECORD、2 份 ARCHIVE（整条删除连带 1 份＋仅删档案 1 份），`current_archives=0`。`tests/backup`＋`tests/deletion` **42 passed in 43.78s**；T15 新增用例单独 **1 passed in 2.21s**。
- 真实 CLI 演练使用全新 `data/demo/t15-restore-demo.sqlite3`，产物全部在 `backup/drills/t15-20261215/`：`backup-now --reason MANUAL --backup-root .../primary` 创建并验证备份 `36213fbb-4038-40da-9c85-6ab099a2f96f`；两次删除操作 `88322c46-d962-4bd8-baad-f9e265571fb4`、`4086e373-a901-4b04-933e-92f60d2707c5` 均 `manifest_synced=True`；`restore-isolated` 成功，`records=2 visible=1 production_switched=false`。
- 独立 sqlite3 查询：删除前备份中目标原话为 `T15-RECORD-SECRET 旧备份原话`、目标档案存在；恢复副本中该原话为 `[记录已删除]` 且有删除时间，仅删档案记录的原话 `T15-ARCHIVE-RETAIN 原话保留` 未删除，目标 `current_archive` 为 0，`PRAGMA integrity_check=ok`、`foreign_key_check=0`。恢复报告不含 `T15-RECORD-SECRET`，且未覆盖原演练数据库或任何正式数据库。
- 这证明“备份之后发生、并已完整写入外部清单的删除”也会在恢复旧备份后重放；若清单缺失/不完整，恢复会拒绝。它不证明未同步清单的删除可被恢复流程知晓，也不证明旧备份文件本身已被删除或擦除。
- 负责人本轮选择暂不写 F 盘、暂不安装每日计划任务。故没有新的第二位置实写、持续 RPO、生产 RTO、生产切换、加密/异地/磁盘满/中断或附件恢复证据；E04 不能整体判为通过。
