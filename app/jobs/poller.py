"""WorkerPoller: 轻量进程内轮询器（v0.3 新增）。

Web lifespan 启动后，定期调用 SingleWorker.run_once() 处理 QUEUED job。
不引入 Redis/Celery；与 CLI run-worker 通过 Worker 租约 CAS 互斥。
进程退出即停止；handlers 内部异常只 WARNING，不中断轮询循环。

设计决策：
- worker_factory 是 callable，每次 poll 创建新 Worker 实例（用完即弃）
- run_once() 是同步 blocking 调用，在 asyncio Task 内直接运行（不 to_thread）
  因为每次 poll 只处理 1 个 job（与 CLI run_loop 相同模式）
- cancel() 通过 asyncio.CancelledError 正常退出循环
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.jobs.worker import SingleWorker

logger = logging.getLogger(__name__)


class WorkerPoller:
    def __init__(
        self,
        session_factory,
        worker_factory: Callable[[object], "SingleWorker"],
        poll_interval: int = 15,
    ) -> None:
        self.session_factory = session_factory
        self.worker_factory = worker_factory
        self.poll_interval = poll_interval
        self._running = True

    async def run(self) -> None:
        """主循环：poll → run_once → sleep → repeat。

        异常只 WARNING 日志，不中断轮询；CancelledError 正常退出。
        """
        while self._running:
            try:
                worker = self.worker_factory(self.session_factory)
                worker.run_once()
            except asyncio.CancelledError:
                self._running = False
                break
            except Exception as exc:
                logger.warning("WORKER_POLLER_ONE_FAILED: %s", exc)
            try:
                await asyncio.sleep(self.poll_interval)
            except asyncio.CancelledError:
                self._running = False
                break
