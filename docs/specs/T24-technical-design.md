# T24 增量技术设计

- 日期：2026-12-19
- 关联 Spec：`docs/specs/T24-ai-evals-and-hardening-spec.md`
- 当前基线：v0.3-beta（commit `2a948df`），853 passed / 0 failed / 1 skipped
- 过程声明：本轮是**验证 + 小修复 + 日志清理**迭代，不引入新业务功能，不做全局重构

---

## 一、架构发现与关键阻塞点

### 🔴 阻塞 1：Worker Poller 硬编码 DemoFactGateway，不支持 real 模式

**代码位置**：`app/main.py` 第 97-101 行

```python
# v0.3 lifespan
from app.model_gateway.demo import DemoFactGateway
...
gateway = DemoFactGateway()   # ← 永远是 fake！
```

**对照 CLI 实现**：`app/cli.py` 第 121-160 行，CLI `run-worker` 有完整的 real 模式判断：

```python
# CLI run-worker 伪代码
if fake:
    gateway = DemoFactGateway()
elif settings.model_runtime_mode == "real":
    gateway = BailianGateway(settings)
```

**影响**：Worker Poller 即使配了 `MODEL_RUNTIME_MODE=real` + `MODEL_CALLS_ENABLED=true` + API key/URL，也永远是 fake gateway，不发真实请求。UX-D34 记录的"Poller 只有 fake mode smoke test"根因在此。

**修复**：让 `main.py` lifespan 中的 gateway 选择逻辑与 CLI 对齐，根据 `settings.model_runtime_mode` 动态创建。

### 🔴 阻塞 2：dev server 启动时 Poller 默认关闭 `worker_autostart=False`

需要在 `.env` 或环境变量中设置 `MEMORY_AGENT_WORKER_AUTOSTART=true` 才能启动 Poller。这是设计行为（prod 不自动启动），不是 bug，但 T24-C 必须显式开启。

### 🟡 约束：`app_env=test` 强制 fake

`config.py` 第 211-212 行：`if app_env == "test": raw_runtime_mode = "fake"`。也就是说 pytest 测试中即使设了 real 模式，也会被强制 fake。这是安全设计，T24-C 真实 E2E 必须在 `app_env=dev` 下跑。

---

## 二、各子任务增量技术方案

### T24-A：三条模块 AI 语义盲评（评测类，无代码改动）

#### 现有可复用能力

| 能力 | 位置 | 用途 |
|---|---|---|
| 真实评测脚本 | `evaluation/run_real_evaluation.py` | phase9 32 集完整跑，输出 scored.json |
| phase9 冻结数据集 | `evaluation/datasets/phase9_independent_v1.json` | F1-F16 + S01-S08 + K01-K08，SHA-256 `63ecde70…78e78` |
| Prompt 注册表 | `prompts/registry.yaml` | 当前 active：FACT v5、STYLE v2、KNOWLEDGE v3 |
| BailianGateway | `app/model_gateway/bailian.py` | 真实调用，已在 CLI 中验证可用 |

#### 执行路径

```
1. MODEL_API_KEY 在环境变量中，URL 在 .env 中 → 已确认
2. 设置 MODEL_RUNTIME_MODE=real + MODEL_CALLS_ENABLED=true + MEMORY_AGENT_APP_ENV=dev
3. python -m evaluation.run_real_evaluation --phase9 --all --output evaluation/runs/phase9-v03-evals-r01.json
4. 拿到 raw response 后，逐条人工阅读评分
```

#### 预算估计

phase9 32 集约 **0.2 元/次**（qwen3.8-flash 约 2.7 元/百万 output tokens，32 集约 75K tokens）。加上 BailianGateway 复用 httpx.Client 后已优化，节省约 400ms/job。

---

### T24-B：FACT v5 性能代价决策（决策类，无代码改动）

纯分析 T24-A 的评测结果 + 对比历史 v3/v4 数据后决策。三种路径见 Spec 第三节。

**如果选路径 C（调优再试）**，需要创建新 Prompt v6——但这是独立 Prompt 迭代，不在本轮直接实现范围。

---

### T24-C：Worker Poller 真实 DB E2E（**需要修改 main.py**）

#### 改动清单

| 文件 | 改动 | 行数估计 | 风险 |
|---|---|---|---|
| `app/main.py` lifespan | gateway 创建逻辑对齐 CLI 的 real/fake 判断 | +15 -3 | 低（纯替换，fake 行为不变） |

#### 具体改动

**现状代码**（第 97-101 行）：
```python
from app.model_gateway.demo import DemoFactGateway

gateway = DemoFactGateway()
```

**改为**：
```python
from app.model_gateway.demo import DemoFactGateway

gateway = None
if config.model_runtime_mode != "real":
    gateway = DemoFactGateway()
else:
    from app.model_gateway.bailian import BailianGateway
    gateway = BailianGateway(settings)
```

注意：这里用 `config`（FastAPI Settings）还是 `settings`（从环境加载的 Pydantic Settings）？需要确认 `config` 就是从环境加载的 `Settings.from_env()` 实例——当前 lifespan 用的是 `config.worker_autostart`，而 `Settings.from_env()` 已在 `main()` 中加载过并赋给 `config`。所以可以直接用 `config.model_runtime_mode` 和 `BailianGateway(config)`。

**回滚方案**：直接 git revert 这一个 commit。改动只涉及 Poller 的 gateway 选择，不影响其他任何路径。

#### E2E 验证步骤

```bash
# 1. 创建隔离 demo 库
python -m app.cli demo-init --password "Demo-T24-2026!"
# → database_path 必须包含 "demo"

# 2. 启动 dev server（带真实模式）
# 环境变量：
#   MEMORY_AGENT_DATABASE_PATH=data/demo-agent.sqlite3
#   MEMORY_AGENT_WORKER_AUTOSTART=true
#   MEMORY_AGENT_APP_ENV=dev
#   MODEL_RUNTIME_MODE=real
#   MODEL_CALLS_ENABLED=true
# MODEL_API_KEY 和 MEMORY_AGENT_MODEL_BASE_URL 已在环境中

python -m app.main
# → Poller 启动，用 BailianGateway

# 3. Web 端操作
# 浏览器打开 localhost:8876 → 登录 demo → 收件箱
# 对 demo-a 或 demo-b 记录（含 MEMORY 前缀的）创建 FACT_EXTRACT 授权
# → 等 15-30s（Poller poll_interval=15）
# → 刷新候选列表
```

**观察点**：
- 控制台日志应该能看到 BailianGateway 的 HTTP 请求和 Poller 的 `WORKER_POLLER_ONE_FAILED`/成功日志
- ModelCall 表有新的 RUNNING→SUCCEEDED 记录，`provider=bailian`、`model=qwen3.8-flash`
- AnalysisJob 状态变为 SUCCEEDED
- FactCandidate 表有新候选

**如果失败，按以下顺序排障**：
1. 控制台有没有 `MODEL_RUNTIME_FAKE` 或 `MODEL_CALLS_DISABLED` 报错？→ 检查环境变量
2. BailianGateway 有没有 `401 Unauthorized`？→ API key 问题
3. BailianGateway 有没有 timeout？→ 网络问题
4. Poller 有没有 poll 到 QUEUED job？→ 检查 AnalysisJob.status
5. 租约 CAS 成功了吗？→ 检查 worker_id 和 lease_version

---

### T24-D：飞书完整链路 + 审核路径（验证类，依赖 T24-C）

如果 T24-C Poller → Bailian → 候选落库成功，T24-D 就是纯手动验证。飞书入口在 T05-T06 已实现且之前验证过消息→DB。

**前置**：T24-C 成功 + 飞书机器人已配置好

**步骤**：飞书发消息 → Web 确认授权 → Poller 自动处理 → 候选落库 → 走审核页 → 确认 → CurrentArchive 创建

---

### T24-E：日志 90 天应用内清理（**新增功能**）

#### 改动清单

| 文件 | 改动 | 类型 |
|---|---|---|
| `app/config.py` | 新增 `log_file_retention_days: int = Field(default=90, ge=1, le=365)` | 配置项 |
| `app/logging.py` | 新增 `retrieve_old_log_files(dir_path, retention_days)` + 常量/边界校验 | 函数 |
| `app/main.py` lifespan | 启动时创建一个 asyncio Task，每 24h 扫描 + 删除超过阈值的 `*.log` 文件 | 定时任务 |
| `tests/test_logging.py` | 新增 5 条测试：正常删除、保留有效、跳过非 `.log`、Windows PermissionError、配置边界 | 测试 |

#### 设计细节

```python
# app/logging.py 新增
from pathlib import Path
import time

LOG_FILENAME_PATTERN = "*.log"
LOG_CONTENT_SAFE_EMPTY_SIZE = 0  # > 0 才删除

def retrieve_old_log_files(
    log_dir: str | Path,
    retention_days: int,
    *,
    now: float | None = None,
) -> list[Path]:
    """Return Paths of .log files whose mtime is older than retention_days."""
    dir_path = Path(log_dir)
    if not dir_path.is_dir():
        return []
    cutoff = (now or time.time()) - retention_days * 86400
    results = []
    for path in dir_path.glob(LOG_FILENAME_PATTERN):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size <= LOG_CONTENT_SAFE_EMPTY_SIZE:
            continue
        if stat.st_mtime < cutoff:
            results.append(path)
    return results
```

```python
# app/main.py lifespan 中新增清理任务
import time as _time
from app.logging import retrieve_old_log_files

async def _periodic_log_cleanup() -> None:
    # 先等 1 小时，避免 dev 启动时立即删
    await _asyncio.sleep(3600)
    while True:
        try:
            old = retrieve_old_log_files(
                config.log_dir or "logs/",
                config.log_file_retention_days,
            )
            for path in old:
                try:
                    path.unlink()
                    logger.info("LOG_CLEANUP_DELETED path=%s", path)
                except PermissionError:
                    logger.warning("LOG_CLEANUP_FILE_IN_USE path=%s", path)
                except OSError as exc:
                    logger.warning("LOG_CLEANUP_FAILED path=%s err=%s", path, exc)
        except Exception as exc:
            logger.warning("LOG_CLEANUP_SCAN_FAILED err=%s", exc)
        await _asyncio.sleep(86400)  # 每 24h 一次

# 在 poller_task 旁边启动
cleanup_task = _asyncio.create_task(_periodic_log_cleanup())
# finally 中同样 cancel cleanup_task
```

#### 边界处理

| 场景 | 处理 |
|---|---|
| 目录不存在 | `retrieve_old_log_files` 返回空列表，Task 不报错 |
| 配置 `log_file_retention_days=1`（测试用） | 1 天前的文件被删；生产默认 90 |
| 配置 `log_file_retention_days=0` | Pydantic 校验拒绝（ge=1） |
| Windows 文件占用 | 捕获 `PermissionError`，记录 WARNING，跳过 |
| 非 `.log` 文件（.db/.env/.zip/.sqlite3-wal） | `glob("*.log")` 自然排除 |
| 空文件（size=0） | 跳过，避免删正在写入但还没内容的新文件 |
| 备份目录 | 不在扫描范围内（`log_dir or "logs/"` 是固定路径） |
| 导出临时文件 | `.zip` 后缀，不匹配 `*.log`，不删 |

#### 测试计划（TDD 先写）

```python
# tests/test_logging.py 新增 5 条

def test_retrieve_old_log_files_deletes_expired(tmp_path):
    """超过 90 天的 old.log 被返回"""
    old = tmp_path / "old.log"
    old.write_text("expired")
    # mtime 设为 100 天前
    old.touch(exist_ok=False)
    old_path = old
    # 手动改 mtime
    stat = old_path.stat()
    old_path.utime((stat.st_atime, stat.st_mtime - 100 * 86400))
    result = retrieve_old_log_files(tmp_path, retention_days=90)
    assert result == [old_path]

def test_retrieve_old_log_files_keeps_recent(tmp_path):
    """1 天前的 new.log 保留"""
    new = tmp_path / "new.log"
    new.write_text("recent")
    result = retrieve_old_log_files(tmp_path, retention_days=90)
    assert result == []

def test_retrieve_old_log_files_skips_non_log(tmp_path):
    """非 .log 文件不被碰"""
    (tmp_path / "data.db").write_text("db")
    (tmp_path / "config.env").write_text("env")
    (tmp_path / "export.zip").write_text("zip")
    result = retrieve_old_log_files(tmp_path, retention_days=1)
    assert result == []

def test_retrieve_old_log_files_skips_empty(tmp_path):
    """空文件不删（避免删正在初始化的新日志）"""
    empty = tmp_path / "empty.log"
    empty.write_text("")  # size=0
    result = retrieve_old_log_files(tmp_path, retention_days=1)
    assert result == []

def test_retrieve_old_log_files_config_boundaries():
    """retention_days=1 删 1 天前；retention_days=365 删 365 天前"""
    ...
```

---

### T24-F：审核混合队列 + WAL 锁冲突（验证/加固类）

#### 混合队列（验证为主）

当前 `review.html` 和 `jobs.py` 已实现 T19 的"下一条"逻辑。需要在真实 demo 库中验证：同天两条记录（一条有候选、一条无候选），确认第一条后点击"下一条"能否正确跳转到第二条且第二条有正确的操作入口。

**如果验证通过**：标记为已修复，不改动代码
**如果仍有问题**：先写失败测试，再在 `app/web/templates/review.html` 中修复（前端 JS 逻辑）

#### WAL 锁冲突（记录为约束）

**本轮决策**：不修复，在 README 或 AGENTS.md 中补充说明：

> 全量 pytest 回归前需先停止 dev server，或 pytest 使用独立临时数据库文件（`--override-ini="sqlalchemy.url=sqlite:///tmp/test.db"`）。这是 SQLite WAL 模式在 Windows 下的已知约束，生产环境不会同时跑 dev server 和 Worker，不影响实际使用。

---

### T24-G：移动端实测（手动验证）

一台手机 → 飞书发消息 → Web 审核核心流程。如果有横向溢出或按钮不可点击，记录具体页面后回来修 CSS。

---

### T24-H：真实库 RPO/RTO 演练（纯演练，无代码改动）

准备隔离的真实规模测试库（合成 100+ 条记录），执行 `backup-now` → 计时 → 隔离恢复 → 重放 → 计时 → 完整性校验。

---

## 三、分阶段任务清单（带依赖顺序）

### Phase 0：基线 + 准备（必做前置）

| # | 任务 | 类型 | 验收 | 风险 |
|---|---|---|---|---|
| P0-0 | 运行当前全量回归，确认基线稳定 | 测试 | `853 passed / 0 failed` | 低 |
| P0-1 | 创建 git tag 或 stash 当前状态 | 备份 | `git tag T24-pre-evals` | 低 |
| P0-2 | 创建隔离 demo 库 | CLI | `python -m app.cli demo-init --password ...` 输出 DEMO_READY | 低 |
| P0-3 | 确认环境变量 | 检查 | MODEL_API_KEY + MEMORY_AGENT_MODEL_BASE_URL 都在 | 低 |

### Phase 1：阻塞修复 + 工程实现（可并行）

| # | 任务 | 类型 | 文件改动 | 依赖 |
|---|---|---|---|---|
| P1-1 | 修复 Poller gateway 硬编码 | 代码 | `app/main.py` lifespan +15/-3 | P0-0 |
| P1-2 | 日志清理 retrieve_old_log_files | 代码 | `app/logging.py` +30 行 | 无 |
| P1-3 | 新增 log_file_retention_days 配置 | 代码 | `app/config.py` +1 行 | 无 |
| P1-4 | 启动时 asyncio 清理 Task | 代码 | `app/main.py` lifespan +25 行 | P1-2 |
| P1-5 | 日志清理测试 | 测试 | `tests/test_logging.py` +80 行 | P1-2/3（TDD：先写） |

### Phase 2：真实 E2E 验证（串行，依赖前一步成功）

| # | 任务 | 类型 | 依赖 | 成功标准 |
|---|---|---|---|---|
| P2-1 | Worker Poller 真实 Bailian E2E | 验证 | P1-1 + Phase 0 全部 | 候选落库，provider=bailian |
| P2-2 | 飞书完整 G-B 链路 | 验证 | P2-1 成功 | 消息→DB→Worker→候选 |
| P2-3 | 真实候选审核路径截图 | 验证 | P2-1 成功 | CurrentArchive 创建 |

### Phase 3：AI Evals（攒到 22:00 后跑）

| # | 任务 | 类型 | 产出 |
|---|---|---|---|
| P3-1 | 跑 phase9 32 集完整真实评测 | 评测 | scored.json + raw response |
| P3-2 | 人工语义盲评 | 评测 | 评分表 CSV |
| P3-3 | FACT v5 vs v3 对比决策 | 决策 | A(保留)/B(退回)/C(调优) |
| P3-4 | KNOWLEDGE v3 K05 验证 | 评测 | 盲评中 K05 的语义标注 |

### Phase 4：收尾

| # | 任务 | 类型 | 验收 |
|---|---|---|---|
| P4-1 | 混合队列 + WAL 验证 | 测试 | 混合队列 OK；WAL 记录为约束 |
| P4-2 | 移动端实测 | 验证 | 一台手机走完核心流程 |
| P4-3 | RPO/RTO 演练 | 演练 | 计时报告 |
| P4-4 | 全量回归 | 测试 | 零回归 |
| P4-5 | 本轮总结 + 进度更新 | 文档 | docs/progress.md 更新 |

---

## 四、影响分析

### 对现有功能的影响

| 模块 | 影响 | 风险 | 缓解措施 |
|---|---|---|---|
| Poller fake 模式 | **零影响**——不改 default，只有 real 模式才用 BailianGateway | 低 | 测试中 app_env=test 强制 fake，不会真调 |
| CLI run-worker | **零影响**——CLI 逻辑不变，Poller 只是对齐了判断标准 | 无 | 无 |
| BailianGateway | **零影响**——已经存在且在 CLI 中稳定工作 | 无 | 无 |
| Logging | **零运行逻辑影响**——新增函数不被任何现有路径调用 | 低 | 新增 asyncio Task 是独立路径，不影响主流程 |
| 数据库 | **零 schema 改动**——没有 Alembic migration | 无 | 无 |

### 对 AI 链路的影响

| 模块 | 影响 |
|---|---|
| Prompt 注册表 | 本轮不修改，active 版本不变 |
| Prompt 版本管理 | 不变 |
| 模型调用 | T24-C/D 首次让 Poller 走真实 Bailian；T24-A 是独立评测脚本调用（与 Worker 无关） |
| FACT v5 决策 | 如果选路径 C（调优），需要新 Prompt v6 + registry 更新 + 独立评测——不在本轮直接实现 |

### 对性能和成本的影响

| 项目 | 影响 |
|---|---|
| API 费用 | 约 5-10 元上限（Spec Q1 已批准） |
| 延迟 | 日志清理 Task 每 24h 跑一次，耗时 < 1s，可忽略 |
| Poller 启动时间 | BailianGateway 构造时创建 httpx.Client，约 50ms，可忽略 |

---

## 五、主要风险与回滚方案

| 风险 | 概率 | 影响 | 缓解/回滚 |
|---|---|---|---|
| **Poller real 模式跑不通** | 中 | T24-C 阻塞 | ① 先确认 CLI `run-worker` 真模式能跑（用同一条记录）；② 如果 CLI 也跑不通，根因在 BailianGateway 或网络；③ 回滚：git revert main.py 的改动，Poller 恢复 fake |
| **Bailian 调用扣费但候选落库失败** | 低 | 浪费钱 | Worker 内部已有 budget 结算 + UNKNOWN 状态处理；如果 schema 校验失败，Candidate 不写入，但 ModelCall 有完整记录 |
| **日志清理误删** | 极低 | 数据丢失 | 只删 `*.log` + size>0 + mtime>N 天；不碰 .db/.env/.zip/.sqlite3-wal；测试覆盖边界 |
| **Poller real 模式被 prod 误开启** | 极低 | 生产调真实 API | `model_runtime_mode="real"` 仅允许 `app_env=dev`，prod 环境会被 config 层拒绝 |
| **T24-A 评测结果和 phase9 历史不一致** | 中 | 对比无效 | 强制用同一个冻结数据集 SHA-256；如果不一致，记录下来作为"随机波动"处理 |

### 回滚方案总览

| 场景 | 操作 |
|---|---|
| 代码改动有 bug | `git revert <commit>` 逐个回滚；改动都很小（main.py 约 15 行、logging 约 30 行），不影响其他提交 |
| 发现 Poller 改动有问题 | 单独 revert main.py 的那个 commit，其他改动保留 |
| API Key 意外泄露 | 立即停用 + 换 Key；代码中不硬编码 Key |
| 数据库被意外写入 | demo-init 创建的是隔离库（文件名含 demo），不影响正式库 |
| FACT v5 决策改回 v3 | 只改 registry.yaml 的 active 指针，不删 v5 版本文件 |

---

## 六、尚待负责人确认的唯一技术问题

| # | 问题 | 说明 | 建议 |
|---|---|---|---|
| **TD-01** | main.py lifespan 中 BailianGateway 构造时需要什么 Settings？ | `config`（从 Settings.from_env() 加载）还是需要新传？ | CLI 用的是 `Settings.from_env()`，而 main.py 已经通过 `Settings.from_env()` 创建了 `config` 实例（在 app = FastAPI(...) 之前）。直接用 `BailianGateway(config)` 即可，参数完全相同 |

**除此之外，没有其他技术决策需要等待确认。** 以上方案可以直接进入实现阶段。
