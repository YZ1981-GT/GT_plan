"""知识文档索引 worker（spec knowledge-retrieval-quality R6）。

认领 / 终态在 ``knowledge_index_queue`` 与 ``indexing_pipeline``；本模块只管循环、唤醒与心跳：

- 一次处理一篇。多个进程靠行认领各取各的。
- 上传或 OCR 写回后 ``wake()`` 让本进程立即开始；其他进程按 30 秒轮询。
- 进程重启后，indexing 租约过期的文档会被重新认领。
- ``KNOWLEDGE_INDEX_WORKER_ENABLED=False`` 时不启动（文档照样排队，开启后补索引）。
"""

from __future__ import annotations

import asyncio
import logging

from app.services.knowledge_index_queue import claim_next, process
from app.workers.worker_helpers import write_heartbeat

logger = logging.getLogger("audit_platform.knowledge_index_worker")

POLL_SECONDS = 30.0

_wake_event: asyncio.Event | None = None


def wake() -> None:
    """有新文档排队：本进程的 worker 立即开始（未启动时无操作，靠轮询）。"""
    if _wake_event is not None:
        _wake_event.set()


def _default_session_factory():
    from app.core.database import async_session

    return async_session()


async def drain(*, session_factory=None, limit: int | None = None) -> int:
    """处理到没有可认领的文档为止，返回处理篇数。

    ``claim_next`` 不提交。这里在跑流水线之前提交认领，流水线用自己的会话写终态。
    """
    factory = session_factory or _default_session_factory
    handled = 0
    while limit is None or handled < limit:
        async with factory() as db:
            claim = await claim_next(db)
            await db.commit()
        if claim is None:
            return handled
        await process(claim, session_factory=factory)
        handled += 1
    return handled


async def run(stop_event: asyncio.Event) -> None:
    from app.core.config import settings

    if not getattr(settings, "KNOWLEDGE_INDEX_WORKER_ENABLED", True):
        logger.info("[kb_index] KNOWLEDGE_INDEX_WORKER_ENABLED=False，后台索引不启动")
        return
    global _wake_event
    _wake_event = asyncio.Event()
    while not stop_event.is_set():
        await write_heartbeat("knowledge_index_worker")
        _wake_event.clear()
        try:
            handled = await drain()
            if handled:
                logger.info("[kb_index] 本轮处理 %d 篇", handled)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — 单轮失败不让 worker 退出
            logger.warning("[kb_index] 本轮处理出错：%s", exc)
        stop_wait = asyncio.ensure_future(stop_event.wait())
        wake_wait = asyncio.ensure_future(_wake_event.wait())
        try:
            await asyncio.wait(
                {stop_wait, wake_wait}, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for waiter in (stop_wait, wake_wait):
                waiter.cancel()


#: 注册到统一唤醒表：业务域只调 ``wake_worker("knowledge_index_worker")``。
from app.core.worker_wakeup import register_waker as _register_waker  # noqa: E402

_register_waker("knowledge_index_worker", wake)
