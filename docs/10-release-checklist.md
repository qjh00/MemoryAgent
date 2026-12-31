# 公开发布前检查报告

- 检查日期：2026-12-15；2026-12-17 按 v0.2 交付复核追加状态；2026-12-22 按 R3/T27 交付检查追加状态；2026-12-30 按 T28 R3.2 G 自动门禁追加状态
- 检查范围：工作区拟公开源码、模板、测试、评估资产、文档、配置示例、根目录数据/导出文件和第三方资料
- **当前结论：不建议直接公开上传；v0.2、R3/T27 与当前 T28 R3.2 候选均不满足完整版本发布条件（NO-GO）。** T28 R3.2 的自动化测试、集成测试可隔离部分、旧库副本迁移演练和本地合成性能基线已通过/留存，但浏览器人工与移动端冒烟、原开发库正式升级、飞书 CLI 隔离复验、AI 人工盲评、公开授权与 LICENSE/SBOM 等门禁仍未关闭；本报告不执行发布、不删除文件，也不替负责人选择许可证。
- **2026-12-17 Git 状态更新**：本地已有 4 个规划/基线提交（最新可见 `a871e5c`），v0.2 代码和文档尚未提交、未打 tag、未 push。已有 `.git` 不等于历史秘密扫描完成，也不等于存在完整 v0.2 发布工件；旧 `b8271c1` 树缺少被忽略的 `app/exports/`。最终公开仍需逐项审核暂存清单和历史。
- **2026-12-22 R3 Git 状态更新**：R3 代码、模板、测试、Spec/技术方案、文档和 `backup/r3-eval` 证据均仍在工作区（大量未跟踪/已修改），未执行 commit、push、tag 或部署；`backup/`、`data/`、`.env` 仍不得公开；最终发布须另行授权并固定完整工件。

## 1. 发布阻断/待决策项

| 编号 | 位置 | 风险 | 发布前动作 | 当前状态 |
|---|---|---|---|---|
| REL-01 | `memory-export-5d2d01f0-5f89-4dfc-90f6-27191ec621b3.zip` | 8 个 UTF-8 文本条目，含 records/secret 字段名和较多演示标记；无法仅凭标记确认无真实私人内容 | 负责人打开核对；若含真实/不确定数据，移出公开目录或加入发布排除，**不要上传**；保留本地原件，不擅自删除 | **BLOCKED / 待确认** |
| REL-02 | `平台连接权限申请操作指南.pdf`、`Agent系统服务化封装与IM接入实战.pdf` | 外部课程/平台资料，来源、作者、版权和转发许可未知 | 确认授权；无明确公开授权则从公开包排除，只保留自有文档链接 | **BLOCKED / 授权未确认** |
| REL-03 | 根目录及 `docs/` 中的 `项目介绍.md`、`AGENTS.md`、`progress.md`、`decision-log.md`、`08-test-plan.md`、`09-evaluation-report.md`、`10-project-retrospective.md` 等 | 含开发过程、审批、失败、内部路径、模型配置和可能的个人工作方式；不一定是秘密，但公开即永久留痕 | 决定公开完整研发档案还是仅公开精简 PRD/架构/测试/复盘；发布版删去本机绝对路径、内部标识和不适合公开的过程细节，而不是只依赖 `.gitignore` | **待负责人选择公开边界** |
| REL-04 | 项目根目录无 `LICENSE` | 未声明代码使用/复制/修改/商用许可；不能写成 MIT/Apache | 负责人确认权属并选择许可证；若暂不选择，README 保留“默认保留所有权利” | **BLOCKED / 未授权选择** |
| REL-05 | 所有直接/传递 Python 依赖、飞书 SDK、Argon2、PyCryptodome 等 | 尚未生成锁定版本 SBOM 和许可证清单 | 用 pip-licenses/SBOM 工具在干净环境生成清单，核对 copyleft/专有/来源要求；工具本身不凭名称判定合规 | **未完成** |
| REL-06 | `.env`、`data/`、`backup/`、`exports/`、日志、`.screenshots/`、`data/test-dbs/`、`data/phase10-cleanroom/` | 可能含真实凭证、数据库、记忆、备份、导出、会话、测试记录、本机路径和临时截图 | 确认发布机制使用明确 allowlist；检查压缩包/上传清单不包含这些路径；轮换曾在不受控环境暴露的密钥（如有） | **必须排除；当前未发现 `.env` 中有模型密钥，但有飞书配置，仍不得公开** |
| REL-07 | `docs/08-test-plan.md`、`docs/deployment.md` 等文档中的 `<SECOND_BACKUP_ROOT>\...`、`<WINDOWS_USER_PROFILE> WEI\...`、`E:\AI\...` 等本机路径 | 暴露用户名/目录结构，降低交付可移植性；通常不是密钥 | 公开发布版改为 `<workspace>`、`%TEMP%` 或相对路径；JUnit 中 hostname/路径也需按发布策略处理 | **待清理/确认** |
| REL-08 | 真实飞书截图、`.screenshots/.tmp/`、历史聊天/记录和 `data/demo/e06-qwen-demo.sqlite3` | 可能含真实 open_id、chat_id、消息、本机地址、重复回复或模型实验正文 | 不直接公开；README 只使用专门合成数据制作并人工审核的 `docs/screenshots/` 截图 | **必须排除/待补正式截图** |
| REL-09 | Git 历史（若上传到新仓库则无旧历史；若接入已有仓库则必须检查） | 2026-12-17 已有本地 `.git` 和 4 个可见提交，但未完成全部历史对象/差异秘密扫描；v0.2 改动仍在工作区 | 若新建公开仓库，只提交审核后的发布快照；若使用已有历史，先做完整历史秘密扫描并准备密钥轮换；先固定完整 v0.2 工件 | **BLOCKED / 待发布方式与历史审核** |

## 2. 已检查且未发现高置信度真实秘密的区域

以下结论只覆盖本次有限扫描，不是完整 DLP/渗透/供应链审计：

- `app/`、`evaluation/`、`prompts/` 的指定模式扫描未发现高置信度真实 API key、飞书 app secret 或 Argon2 密码哈希；
- `tests/conftest.py`、`tests/identity/conftest.py`、`tests/security/test_security_observability.py` 中命中的 `ou_.../oc_.../cli_.../secret-...` 经上下文确认是**测试假值**，不是真实凭证；
- 未读取或展示 `.env` 中的飞书 secret；只列出了变量名：飞书 app ID/secret、允许 open_id/chat_id 等存在，因此 `.env` 必须继续忽略；
- 本轮新写/重写的 `README.md`、`USER-GUIDE.md`、`deployment.md`、`10-architecture-delivery.md`、`10-test-report.md`、`10-project-retrospective.md` 使用相对链接，未写入真实密钥或本机绝对工作区路径；测试报告保留了历史错误和审批事实，是否适合完整公开仍由负责人决定；
- 新建 `evaluation/datasets/phase9_independent_v1.json` 为虚构样本，未发现密钥；其中人名、书名、地点均为合成测试内容，但公开前仍建议负责人快速复核；
- 前端实际没有外部 CDN、外部字体或未知 htmx 运行文件；CSS 无 `url(...)` 外部资源；
- `uv.lock` 记录依赖来源和哈希，但 lock 中可能包含本机缓存/路径信息的工具元数据需在最终打包时复核；
- 没有发现需要公开的真实模型 raw response：历史 E06 第 2 次未保存正文，独立集尚未运行。

## 3. 发布机制建议：使用 allowlist，而不是依赖“应该被 ignore”

`.gitignore` 已忽略 `.env`、数据、备份、导出、虚拟环境、测试数据库、日志和本地工具配置等，但：

1. 忽略规则不能阻止手动拖入 ZIP、强制添加或上传 Release 附件；
2. 当前没有 Git 元数据，无法用 `git ls-files` 确认最终提交；
3. `docs/`、`evaluation/` 和根目录过程文档默认不被忽略，仍可能含内部信息；
4. 两份 PDF 和导出 ZIP 没有被现有忽略规则统一排除。

建议负责人审核后采用以下任一方式：

- **新仓库快照**：只复制明确批准的 `app/`、`templates/`、`tests/`、`evaluation/`、`prompts/`、`alembic/`、必要脚本、README、pyproject/uv.lock、LICENSE 和精简 docs；或
- **现有目录提交**：先补充忽略规则并逐项检查 `git status --short` 与 `git diff --cached`，确认没有 ZIP/PDF/数据/秘密后再提交。

本阶段**没有执行** `git init`、`git add`、`git commit`、`git remote add`、`git push`、GitHub Release、云部署或公开发布。

## 4. 建议的公开文档分层

### 可直接作为公开候选（仍需路径与事实复核）

- `README.md`
- `docs/USER-GUIDE.md`
- `docs/deployment.md`
- `docs/05-architecture.md`（含内部审计段落，建议精简后公开）
- `docs/06-tech-selection.md`
- `docs/10-architecture-delivery.md`
- `docs/10-test-report.md`
- `docs/10-project-retrospective.md`
- `docs/09-evaluation-report.md`（含内部审批和历史路径，建议生成公开版或脱敏）

### 建议仅内部保留或单独脱敏

- `AGENTS.md`：研发协作规则，不是产品使用文档；
- `docs/progress.md`、`docs/decision-log.md`：完整决策留痕有价值，但含审批过程、本机配置和未公开信息；
- `docs/08-test-plan.md`：详细探针失误和内部操作路径，公开版需脱敏；
- `.trae/`、`.screenshots/`、`.pytest_cache/`、测试临时产物；
- `项目介绍.md`：含未来设想和外部资料痕迹，容易与当前实现混淆，建议内部保留或重写为公开产品愿景；
- `docs/superpowers/`、`docs/specs/`、`docs/plans/`：如包含内部审查、模型/工具过程或未采纳方案，需逐一审核。

## 5. 最终发布门槛

只有以下事项全部有明确结果，才适合上传：

- [ ] 导出 ZIP 已由负责人确认可公开，或已排除；
- [ ] 两份 PDF 有公开授权，或已排除；
- [ ] `.env`、数据库、备份、导出、日志、真实截图和干净环境未进入发布清单；
- [ ] 本机绝对路径、真实 ID、内部审批细节按选定公开边界清理；
- [ ] LICENSE 已由负责人选择，代码/提示词/测试样本权属确认；
- [ ] 锁定依赖 SBOM 与许可证已复核；
- [ ] 最终暂存文件清单和压缩包已扫描，无高置信度秘密/隐私；
- [ ] README 的截图已替换为审核过的合成演示图，或明确保留“待补”；
- [ ] 测试数字、AI 未执行项、飞书/生产/恢复限制与最终代码一致；
- [ ] 负责人明确回复“批准上传/发布”，并指定目标仓库、可见性和是否包含历史。

**在这些条件满足前，本报告的状态是：NO-GO（不建议公开发布）。**

## 6. R3/T27 交付检查追加（2026-12-22）

- **结论**：本轮**不具备版本发布条件（NO-GO）**；只准备交付材料，未执行 commit、push、tag、部署或生产变更。公开上传门禁见第 1–5 节（REL-01—REL-09 均未关闭；LICENSE、SBOM、PDF/导出授权、公开边界、本机路径清理仍为阻断/待决策）。
- **自动化与测试**：QA 返修后全量 `1007 passed / 0 failed / 1 skipped / 3 deselected`（排除 2 条本地 `.env` 冲突 Feishu CLI 用例）；`compileall`、43 模板编译、`uv lock --check`、隔离库 `alembic upgrade head` + `alembic check` 通过。
- **AI Evals**：知识 v3/v4 8 例配对及 v4/v5 22 例×3 轮（132 次）真实复评已完成；负责人已接受 v5 旧 K06 tags_any 0/3 的词表差异，切换 v5 为 active、v4 保留 deprecated 回滚，不继续优化 Prompt。v5 类型/origin/来源 100%、新边界 42/42、CRITICAL=0，但均为规则断言代理评分，**不得等同于人工盲评或完整语义通过**；人工盲评与发布门禁仍未关闭，版本仍为 NO-GO。
- **未关闭交付门禁**：
  1. AI 回归/未解决项与人工盲评；
  2. 浏览器人工/移动端冒烟与截图、IDE 诊断 0 错误（AC-REG-02）；
  3. 本地旧库（0020 + `_alembic_tmp_person` 残留）备份修复与迁移演练；
  4. 本地 `.env` 影响的两条 Feishu CLI 测试复验；
  5. 性能规模基准与展示/整理分页评估；
  6. 正式环境发布验证与回滚演练（当前无部署授权、无上线数据，实际用户价值待验证）。
- **发布前必须**：负责人明确授权且固定源码工件/版本号；先备份并按迁移 SOP 在副本验证 0024 升级；按 [deployment.md](deployment.md) 第 11–12 节做发布检查与回滚预案；未获授权不发布。

## 7. T28 R3.2 G 自动门禁追加（2026-12-30）

- **自动化主套件**：最终复跑 `1025 passed / 1 skipped in 607.11s`，exit 0；首次运行的 1 个隐私安全文案契约失败已修复并保留失败日志，未删除或弱化断言。证据位于 `backup/r3-2/pytest-g-main-20261230.txt` 与 `backup/r3-2/pytest-g-main-rerun-20261230.txt`。
- **集成测试**：可隔离集合 `42 passed / 3 deselected in 19.29s`，SDK 契约专项 `1 passed / 9 deselected in 39.60s`；2 条受本机 `.env` 飞书配置影响的 CLI 用例未获得通过证据，仍需隔离环境复验，不能记为通过。
- **旧库迁移**：已在 `backup/r3-2/migration-drill-20261230-015810/` 的 Online Backup 一致性副本完成 `0020 -> 0026` 演练；完整性、外键、核心表行数和升级后恢复备份检查通过。原开发库仍停留在 `0020`，正式停机升级与启动验证未执行。
- **性能基线**：已完成 1000 条 NORMAL + 5 条 STRICT 合成数据下的服务/Web TestClient 基线；全量导出预览中位数 131.391ms，374 条日期切片预览 49.279ms，关键页面 GET 中位数约 6.163–40.436ms。规格未定义数值 SLA，该结果仅作本地基线；不代表浏览器端到端、真实数据、移动端或并发表现。
- **仍未关闭的发布门禁**：浏览器人工/移动端冒烟与截图；导出 ZIP 人工解压、CSV/JSON/Markdown 与 Excel/WPS 打开验证；原开发库正式备份、停机升级和回滚演练；飞书 CLI 用例在无 `.env` 污染环境复验；AI 人工盲评和既有公开上传/授权/LICENSE/SBOM/秘密扫描门禁。
- **结论**：T28 R3.2 的 G 自动门禁通过，但完整版本状态继续为 **NO-GO**；未获负责人明确指令前不 commit、push、tag、部署，也不升级原开发库或停止原有 Python/Uvicorn 进程。
