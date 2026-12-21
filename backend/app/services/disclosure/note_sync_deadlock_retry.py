"""附注同步端点的死锁有限退避重试（spec note-stale-concurrency-deadlock-closure R4）。

为什么需要它（不是掩盖问题）：波次 2 已把 stale 写与底稿同步纳入同一 advisory 锁序，
同章节写者互斥；但离屏并发刷新是多章节多事务，跨章节交错时**行锁**仍可能成环
（advisory 只串行化同一章节，管不了「事务 A 持章节 1 等章节 2、事务 B 持章节 2 等章节 1」）。
这类 ShareLock 是**瞬时**的：PG 检测到环后会主动 abort 其中一方，被 abort 的那方重放即可。

安全前提（幂等性）：``sync_from_workpaper`` / ``sync_batch_from_workpaper`` 是「按章节写入
给定 table_data」的语义，同一载荷重放结果一致；且死锁发生时 PG 已回滚整个事务，
重放不会读到半写状态。**只对死锁重试**，其他异常原样抛出——业务性失败重试三次只是拖延。

超限行为：如实抛回原异常（路由转 500 中文原因），不返回假成功。
"""
from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy.exc import DBAPIError

from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: PG 死锁 SQLSTATE（40P01 = deadlock_detected）。asyncpg 经 SQLAlchemy 包装后
#: ``DBAPIError.orig`` 是 asyncpg 异常，其 ``sqlstate`` 属性带该码。
_DEADLOCK_SQLSTATE = "40P01"


def is_deadlock_error(exc: BaseException) -> bool:
    """判定异常是否为 PG 死锁（沿 ``__cause__`` / ``orig`` / ``sqlstate`` 链找）。

    死锁在异步链路上可能以三种形态出现：SQLAlchemy ``DBAPIError`` 包装、
    asyncpg 原生 ``DeadlockDetectedError``、或事件流里的字符串描述。逐个探测而不是
    只认一类，避免漏判后重试失效（漏判的代价是端点直接 500）。
    """
    seen = 0
    current: BaseException | None = exc
    while current is not None and seen < 6:
        seen += 1
        if getattr(current, "sqlstate", None) == _DEADLOCK_SQLSTATE:
            return True
        if isinstance(current, DBAPIError):
            if getattr(current, "sqlstate", None) == _DEADLOCK_SQLSTATE:
                return True
            orig = getattr(current, "orig", None)
            if orig is not None and orig is not current:
                code = getattr(orig, "sqlstate", None)
                if code == _DEADLOCK_SQLSTATE:
                    return True
                text = str(orig).lower()
                if "deadlock detected" in text:
                    return True
        text = str(current).lower()
        if "deadlock detected" in text or "死锁" in text:
            return True
        current = current.__cause__ or current.__context__
        if current is exc:
            break
    return False


def _backoff_seconds(attempt: int) -> float:
    """指数退避 + 抖动；上限由 ``NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS`` 封顶。

    抖动是必需的：同批离屏刷新的多个事务同时被撞，固定退避会让它们再次同步撞上。
    """
    base = float(settings.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS)
    cap = float(settings.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS)
    delay = min(cap, base * (2 ** max(0, attempt - 1)))
    return delay * (1.0 + random.random() * 0.5)


async def run_with_deadlock_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    label: str,
) -> T:
    """执行 ``operation``，遇 PG 死锁有限退避重试；其他异常与非启用状态原样抛出。

    ``operation`` 每次调用必须自己完成事务边界（服务内部 commit/rollback），
    重试之间不共享半写状态。
    """
    max_attempts = int(settings.NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS)
    if not settings.NOTE_SYNC_DEADLOCK_RETRY_ENABLED:
        return await operation()

    attempt = 0
    while True:
        attempt += 1
        try:
            return await operation()
        except Exception as exc:  # noqa: BLE001 - 下面按类型分流，不是吞异常
            if not is_deadlock_error(exc) or attempt >= max_attempts:
                if is_deadlock_error(exc):
                    logger.error(
                        "%s 死锁重试超限（%d/%d 次），如实失败：%s",
                        label, attempt, max_attempts, exc,
                    )
                raise
            delay = _backoff_seconds(attempt)
            logger.warning(
                "%s 遇 PG 死锁，%0.3fs 后重试（%d/%d）：%s",
                label, delay, attempt, max_attempts, exc,
            )
            await asyncio.sleep(delay)


__all__ = ["is_deadlock_error", "run_with_deadlock_retry"]
