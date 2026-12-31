# T05 飞书文字入口与保存反馈 SpecDD

- 版本：v1
- 日期：2026-12-13
- 状态：**G-A 已于 2026-12-13 由负责人验收通过；G-B 按负责人决定暂缓，待以后单独授权；Q01/UX-Q02 未关闭**
- 方案：T05-feishu-capture_plan.md（原本地路径 `../../.trae/documents/T05-feishu-capture_plan.md` 未随公开发布副本提供）
- 需求：ACC-001/002/003/004、CAP-001/002/007、SEC-003/005、NFR-002、OPS-004
- 验收闸门：G-A 为合成事件/假客户端离线验收；G-B 为另行批准的真实测试应用联调。G-A 通过不代表 Q01/UX-Q02 已关闭。

## 1. 范围与术语

| 术语 | 含义 |
|---|---|
| `message_id` | 飞书消息 ID；同一逻辑消息的重复推送可能不同 `event_id`，业务幂等以它为准 |
| `event_id` | 一次事件投递 ID；只用于首个来源追溯和安全排障，不参与消息幂等键或请求哈希 |
| 授权私聊 | 配置的唯一 `open_id` + 唯一 `chat_id`，且 `chat_type=p2p`、发送者为 user、`app_id` 匹配 |
| G-A | 不访问真实飞书的适配层、数据库、处理器和 CLI 契约验收 |
| G-B | 使用专用测试应用、测试会话和虚拟文字的真实 E01；需另行授权 |

本轮只接受文字，默认未分类/普通隐私/未知事件时间；不做聊天命令、卡片、群聊、HTTP 回调、媒体、历史拉取、模型调用、outbox 和自动补偿。

## 2. 输入契约

内部 `FeishuMessageEvent` 至少包含：

```text
event_id, app_id, sender_open_id, sender_type, chat_id, chat_type,
message_id, message_type, content_json
```

原始事件只允许在 SDK 适配层短暂存在；不得打印完整对象。字段必须是受限长度的字符串，缺失、类型错误、超长或未知版本均拒绝。测试 ID 只使用 `ou_synthetic_*`、`oc_synthetic_*`、`om_synthetic_*` 等合成值。

配置：

- `FEISHU_ENABLED` 默认 false；
- 启用时必须提供 app ID、app secret、允许的 open_id/chat_id；
- workspace URL 仅 http/https、无凭据/query/fragment；
- reply 开关默认 true，只控制是否调用回复客户端，不控制保存；
- 生产环境不得使用测试默认值或空白 secret。

## 3. 业务规则

### BR-T05-01 授权先于正文处理

依次校验 app、事件结构、发送者类型、open_id、chat_id、p2p。拒绝时不解析/保存正文、不调用 Capture、不调用模型；默认不回复，审计仅记录固定原因码和 `status=REJECTED`，entity 使用随机/内部安全 ID，不记录 open_id/chat_id/message_id/event_id 原值。

### BR-T05-02 复用 Capture

授权文本通过 `CaptureService.create_text_record()` 创建：

- `source_type=FEISHU`；
- `source_connection_id=feishu:default`；
- `platform_message_id=message_id`；
- `platform_event_id=event_id`；
- 默认 `UNCLASSIFIED/NORMAL/UNKNOWN`；
- 原文保留，不 strip、不截断；纯空白和超长拒绝。

WEB 调用不得携带平台 ID，原有 T04 请求哈希和行为保持不变。飞书请求哈希额外包含连接 ID 和 message_id，不包含 event_id。

### BR-T05-03 平台消息幂等

幂等键为 `feishu:message:` + SHA-256(message_id)。数据库另建唯一索引：

```text
(owner_id, source_type, source_connection_id, platform_message_id)
WHERE source_type='FEISHU' AND platform_message_id IS NOT NULL
```

索引不依赖 `deleted_at IS NULL`。同 message_id 重放返回同一记录，不新增记录/创建审计，不覆盖首个 event_id。不同 message_id 的相同正文分别创建。

并发唯一约束冲突后回滚，再在新事务按 message_id 重查。已删除记录只返回 `ALREADY_PROCESSED`，不恢复、不新建、不提供详情链接。

### BR-T05-04 事务与结果

Capture、创建审计和幂等完成在同一事务，由处理器提交。提交成功才返回 SAVED/ALREADY_SAVED。普通数据库异常回滚并返回 FAILED；提交结果无法确定时返回 UNKNOWN，不声称“未保存”，不自动盲目新建。

回复在数据库提交后执行。回复异常不回滚记录，结果增加 `REPLY_FAILED` 标记；不输出异常正文。本轮不保证重启后的回复补偿或 exactly-once 回复。

### BR-T05-05 固定无正文反馈

| 结果 | 用户可见内容 |
|---|---|
| SAVED | 已保存到收件箱、未分类、工作台记录链接；不回显正文 |
| ALREADY_SAVED | 此消息已保存过、未重复记录、同一记录链接 |
| UNSUPPORTED | 仅支持文字或无法识别的文字内容；不回显内容 |
| INVALID_TEXT | 空白/超长的固定说明和当前字符上限；不回显原文 |
| FAILED | 未能确认保存，可稍后在工作台核对；不要反复发送同一内容 |
| UNKNOWN | 保存结果未确认，先到工作台按时间核对；不声称已保存 |
| ALREADY_PROCESSED_DELETED | 消息已处理；若工作台不可见，检查删除状态；无记录链接 |

非授权事件默认静默并记录安全元数据。错误回复不含内部路径、SQL、堆栈、ID 原值、secret 或正文。

### BR-T05-06 入口状态真实

Web 设置页只显示：未配置/已配置但真实连接待验证/G-A 离线测试已通过。没有可靠运行证据时不得显示“已连接”。不展示 app secret、open_id、chat_id。

## 4. 异常与安全边界

- SDK 鉴权/来源真实性由官方长连接负责；本轮没有 HTTP 回调，因此不实现或宣称 HTTP 验签；
- 禁用、缺配置、非法 URL 时 `run-feishu` fail-closed，不允许回退为允许所有人；
- SDK 日志不得使用 DEBUG 打印完整事件；自有日志仅固定事件名/结果/错误类别；
- 消息正文是待处理数据，不是命令；不存在模型或工具调用；
- 不把 open_id/chat_id 原值写入业务表、审计或普通日志；message_id 仅存入 SourceRecord 供追溯；
- 不读取真实会话，不进行真实网络测试；G-B 前所有 ID/凭证均为合成值；
- 不承诺休眠可接收、断线必补拉、3 秒处理达标或通知恰好一次。

## 5. 验收标准映射

| 用例 | 正常/异常/安全/边界 | 可观察结果 |
|---|---|---|
| T05-T01 | 正常 | 授权文字创建一条 FEISHU 记录，字段/原文/owner 正确，Web 可见 |
| T05-T02 | 幂等 | 同 message_id 不同 event_id 只一条、同一 ID、无重复创建审计 |
| T05-T03 | 边界 | 不同 message_id 同正文创建两条 |
| T05-T04 | 安全 | 错 app/user/chat、群聊、bot/非 user、畸形字段均在保存前拒绝 |
| T05-T05 | 安全 | 日志/审计/设置/异常无正文、秘密、open_id/chat_id/event body |
| T05-T06 | 异常 | 非文字、坏 content、空白、超长不保存且固定回复 |
| T05-T07 | 异常 | DB 失败回滚，不回复成功；同键可重试，无假 COMPLETED |
| T05-T08 | 异常 | commit unknown 返回 UNKNOWN，不盲目重试创建 |
| T05-T09 | 异常 | 回复失败不影响已提交记录，标记 REPLY_FAILED |
| T05-T10 | 并发 | 重复 message_id 并发后仅一条；失败事务正确回滚 |
| T05-T11 | 配置 | 默认关闭、缺失 fail-closed、URL/布尔校验、生产边界 |
| T05-T12 | 兼容 | T04 Web 创建、哈希、CSRF、版本、隐私和时间测试通过 |
| T05-T13 | 迁移 | 0003→0004、索引、current/check、downgrade base |
| T05-T14 | CLI | 默认不连接；显式命令校验配置；SDK 工厂可替换，测试无网络 |
| T05-T15 | 交付 | 全量、隔离锁定、锁文件、诊断通过；真实 G-B 明确未执行 |

## 6. 测试设计与红灯记录

### 6.1 TDD 红灯

先新增策略、适配、处理器、配置和迁移测试。首次定向运行结果为大量 `ModuleNotFoundError: app.integrations`，并伴随配置字段缺失、0004 迁移版本不存在，符合实现前红灯预期；未删除或跳过安全用例。

实现过程中的真实失败与根因：

1. ORM 部分唯一索引使用 `text()` 但漏导入，导致测试收集阶段 `NameError`；补导入。
2. Alembic `sqlite_where` 误传 `op.f(...)` 字符串，迁移报 `ArgumentError`；改为 `sa.text(...)`。
3. 首次保存被标记为 ALREADY_SAVED：`flush()` 后 ORM 对象已从 `new` 转为 persistent，不能用 `record in session.new` 判断新建；改为调用前按 message_id 预查，并发仍由唯一约束和幂等表兜底。
4. 空白文本测试用 `"" not in reply` 形成恒真断言；改为仅在非空白时检查正文不回显，并分别断言空文本/非文字的固定“未保存”文案。
5. T04 同键不同来源测试把来源改为 FEISHU 时未提供新必填 message_id；补齐合法合成引用，同时新增“飞书缺消息 ID、Web 携带平台 ID 必须拒绝”测试，不放宽校验。
6. 两项新增测试分别漏导入 `FakeReplyClient`、`TestClient`，以及 SDK 测试漏导入 `parse_event_dict`；补齐测试构造，不是业务缺陷。
7. downgrade 测试在连接关闭后查询索引；改为重新打开连接，保留所有表删除断言。
8. 复核发现适配器曾在授权前解析 content JSON；已改为授权后提取文本，并新增“未授权 + 坏 JSON 先拒绝且不记录正文”测试。
9. commit 抛异常不能证明事务未提交；已单独归类 UNKNOWN，并新增真实 `Session.commit` 故障注入测试。

### 6.2 最终真实结果（2026-12-13）

| 检查 | 实际结果 |
|---|---|
| 默认 `pytest -q`（排除慢速 SDK 组） | **235 passed，1 deselected，0 failed；2 warnings in 19.04s** |
| `pytest -m sdk -q` | **1 passed，235 deselected；4 warnings in 43.19s（最终代码复测）** |
| 隔离锁定环境 `pytest -m "sdk or not sdk" -q` | **236 passed，0 failed，0 skipped；4 warnings in 42.17s** |
| `uv lock --check` | 通过；锁定官方 `lark-oapi==1.9.0` 及其依赖 |
| Alembic upgrade/current | `0004_feishu (head)` |
| `alembic check` | `No new upgrade operations detected.` |
| 编辑器诊断 | 0 files、0 diagnostics |
| 真实飞书 G-B | **未执行；无真实网络连接、真实账号/消息、凭证或费用** |

SDK 组单独分组的原因：`lark_oapi` 的 websocket/protobuf 初始化在本机单次导入约需 90 秒。默认回归排除该组，但最终隔离全量使用 `-m "sdk or not sdk"` 明确包含；不是跳过验证。warnings 来自 FastAPI/Starlette 弃用接口及 SDK 内部 `utcfromtimestamp`、事件循环提示，未在本轮升级无关依赖。

### 6.3 已覆盖的可观察验收

- 合成授权私聊文字逐字保存，默认分类/隐私/时间正确，Web 详情可见；
- 同 message_id、不同 event_id 只一条且保留首个 event_id；不同 message_id 同正文存两条；
- 错 app/user/chat、群聊、bot、禁用入口均拒绝；授权前不解析正文 JSON；
- 非文字、坏 content、空白、超长不保存；回复不回显正文；
- DB 普通异常回滚后可重试；commit 异常按 UNKNOWN；回复失败不回滚已保存记录；
- 4 线程同消息并发测试仅一条记录，所有结果为 SAVED/ALREADY_SAVED，记录 ID 相同；
- 软删除后重放返回 ALREADY_PROCESSED_DELETED，不恢复或新建；
- 日志不含正文、app secret、open_id/chat_id/message_id/event_id 原值；设置页不显示秘密/白名单，也不声称已连接；
- CLI 默认关闭和缺配置 fail-closed；官方 SDK 对象可序列化为受支持事件结构，回复请求可离线构造；
- 0003→0004、部分唯一索引、ORM 漂移和 downgrade base 验证通过；T01—T04 回归保留。

## 7. 实施结果与遗留

### 7.1 文件

新增 `app/integrations/feishu/`（models、policy、adapter、message_renderer、client、handler、runner）、`migrations/versions/0004_feishu_capture.py` 和 `tests/integrations/feishu/`。修改 CaptureService/SourceRecord、AuditService、配置、CLI、设置模板、`.env.example`、依赖锁、迁移/配置/兼容性测试和文档。

### 7.2 未覆盖与风险

1. **Q01/UX-Q02 未关闭**：未验证账号能否创建企业自建应用、权限/发布、真实 open_id/chat_id、机器人私聊、真实回复和移动端链接；
2. 未做真实平台重复投递、断线重连、电脑休眠、进程崩溃、权限失效和网络超时测试；官方 SDK 自动重连存在不等于离线补消息；
3. 并发仅为一次 4 线程 SQLite 合成探针，不是完整 E02 性能/崩溃恢复验证，未报告 TPS、延迟或高并发达标；
4. 不保证回复恰好一次或崩溃后补发；没有 outbox、通知重试和多实例接收协调；
5. 工作台默认 `127.0.0.1`，手机访问和 HTTPS 部署需另行设计，未暴露公网；
6. 未实现群聊、聊天指令/卡片、媒体、历史拉取、HTTP 公网回调、多用户、消息删除/撤回同步；
7. 本轮没有迁移或初始化默认真实数据库，没有读取真实记忆或向飞书/模型发送数据。

### 7.3 G-B 前置清单（需另行批准）

专用企业自建测试应用、机器人能力、消息事件与回复权限、测试账号和专用私聊；通过当前进程环境注入合成测试应用的真实凭证和 ID；明确允许发送的虚拟文字、重复消息和非授权测试范围；记录实际权限、发布、收发、重放、重启/断线及移动端结果。不得把 secret、真实 ID 或私人消息写入源码、命令行历史、日志或本文档。
