"""WorkerPoller 单元测试（v0.3 新增）。

WorkerPoller 是轻量进程内轮询器：在 Web lifespan 启动，定期调用 SingleWorker.run_once()。
不引入 Redis/Celery；与 CLI run-worker 通过租约 CAS 互斥。

TDD 先红后绿：这些测试在 app/jobs/poller.py 实现前全部 FAIL（ModuleNotFoundError）。
项目未引入 pytest-asyncio，改用 asyncio.run() 同步包裹。
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import MagicMock

import pytest


async def _wait_until(predicate, *, timeout: float = 2.0, interval: float = 0.005) -> bool:
    """轮询等待确定性条件成立，避免用固定 sleep 猜测事件循环调度次数。"""
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(interval)


@pytest.fixture
def fake_poller_args():
    """WorkerPoller 构造所需参数的最小 fake 版本。"""

    class _FakeWorker:
        run_calls: list[int] = []

        def run_once(self):
            self.run_calls.append(1)
            return "fake-job-id"

    factory = MagicMock()
    worker_factory = MagicMock(return_value=_FakeWorker())
    return {
        "session_factory": factory,
        "worker_factory": worker_factory,
        "poll_interval": 0.01,  # 10ms 加速测试
    }


class TestWorkerPollerConstruction:
    def test_poller_can_be_instantiated(self, fake_poller_args):
        from app.jobs.poller import WorkerPoller

        poller = WorkerPoller(**fake_poller_args)
        assert poller is not None
        assert poller.poll_interval == 0.01


class TestWorkerPollerRunLoop:
    def test_run_calls_worker_factory_repeatedly(self, fake_poller_args):
        from app.jobs.poller import WorkerPoller

        poller = WorkerPoller(**fake_poller_args)
        factory = fake_poller_args["worker_factory"]

        async def _body():
            task = asyncio.create_task(poller.run())
            # 确定性等待第 3 次轮询，不再用固定 35ms 睡眠猜测 Windows 调度速度
            await _wait_until(lambda: factory.call_count >= 3)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        asyncio.run(_body())
        assert factory.call_count >= 3

    def test_exception_in_run_once_does_not_stop_loop(self, fake_poller_args):
        from app.jobs.poller import WorkerPoller

        factory = fake_poller_args["worker_factory"]
        call_count = [0]

        class _ExplodingWorker:
            def run_once(self):
                call_count[0] += 1
                raise RuntimeError("BOOM")

        factory.return_value = _ExplodingWorker()
        poller = WorkerPoller(**fake_poller_args)

        async def _body():
            task = asyncio.create_task(poller.run())
            # 确定性等待第二次调用，证明首次异常后轮询循环仍存活
            await _wait_until(lambda: call_count[0] >= 2)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        asyncio.run(_body())
        # 至少调用 2 次——第一次爆炸后，轮询器应该继续
        assert call_count[0] >= 2

    def test_cancelled_error_properly_exits(self, fake_poller_args):
        from app.jobs.poller import WorkerPoller

        poller = WorkerPoller(**fake_poller_args)
        factory = fake_poller_args["worker_factory"]

        async def _body():
            task = asyncio.create_task(poller.run())
            await _wait_until(lambda: factory.call_count >= 1)  # 让它至少跑一轮
            task.cancel()
            result = await asyncio.gather(task, return_exceptions=True)
            assert isinstance(result[0], asyncio.CancelledError) or result[0] is None

        asyncio.run(_body())
