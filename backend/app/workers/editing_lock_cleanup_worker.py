"""Editing lock cleanup worker — 过期编辑锁批量释放（2026-12-23 共享库深查产出）。

每小时把 ``heartbeat_at`` 超过 1 小时、``released_at`` 仍为 NULL 的编辑锁
（editing_locks + note_section_locks + adjustment_editing_locks）批量置
``released_at = now()``。

为什么需要：现有清理是**惰性**的（``editing_lock_service._expire_stale_locks``
只在同一 ``(resource_type, resource_id)`` 被 acquire 时才清那一条），没人再碰的资源
永远保持 released_at IS NULL —— 共享库实测 161 条最老 206 天。判定口径（有效锁 =
heartbeat 5 分钟内）不变，本 worker 只是把「已死」的锁正式标记掉，让
``released_at IS NULL`` 尽量只代表「真的还活着」，减少表膨胀与排查噪音。

Worker 模式：``async def run(stop_event)`` — 与 staged_orphan_cleaner 同构
（首跑延迟、异常不影响主应用、单批上限）。
"""

from __future__ import annotations

import asyncio
import logging

import sqlalchemy as sa

logger = logging.getLogger("editing_lock_cleanup_worker")

# 每小时跑一次；首次延迟 600s 避开启动高峰
_INTERVAL_SECONDS = 3600
_INITIAL_DELAY_SECONDS = 600
#: 与业务判定一致的宽限：heartbeat 超过 1 小时 = 持有端已死（业务判定 5 分钟过期，
#: 这里多留余量避免与惰性清理抢写）
_STALE_HOURS = 1
_BATCH_LIMIT = 500


async def run(stop_event: asyncio.Event) -> None:
    """主循环：每 1h 跑一次 _sweep，直到 stop_event 触发。"""
    logger.info(
        "[EDITING_LOCK_CLEANUP] started, interval=%ds, first run in %ds",
        _INTERVAL_SECONDS,
        _INITIAL_DELAY_SECONDS,
    )
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=_INITIAL_DELAY_SECONDS)
        return
    except asyncio.TimeoutError:
        pass

    while not stop_event.is_set():
        try:
            await _sweep()
        except asyncio.CancelledError:
            break
        except Exception as e:  # noqa: BLE001
            logger.warning("[EDITING_LOCK_CLEANUP] loop error: %s", e, exc_info=True)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=_INTERVAL_SECONDS)
            break
        except asyncio.TimeoutError:
            pass


async def _sweep() -> None:
    """一轮：把三类锁表里 heartbeat 早已停、released_at 还空着的行批量置释放。"""
    from app.core.database import async_session

    cutoff = sa.text(f"CURRENT_TIMESTAMP - INTERVAL '{_STALE_HOURS} hours'")
    # 表名 → SQL 模板（表间列名一致：heartbeat_at / released_at；adjustment 表也是同一形态）
    targets = {
        "editing_locks": "UPDATE editing_locks SET released_at = CURRENT_TIMESTAMP "
                        "WHERE released_at IS NULL AND heartbeat_at < {cutoff}",
        "note_section_locks": "UPDATE note_section_locks SET released_at = CURRENT_TIMESTAMP "
                              "WHERE released_at IS NULL AND heartbeat_at < {cutoff}",
        "adjustment_editing_locks": "UPDATE adjustment_editing_locks SET released_at = CURRENT_TIMESTAMP "
                                    "WHERE released_at IS NULL AND heartbeat_at < {cutoff}",
    }
    async with async_session() as db:
        total = 0
        for table, tpl in targets.items():
            exists = (await db.execute(
                sa.text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{table}"}
            )).scalar()
            if not exists:
                continue
            result = await db.execute(sa.text(tpl.format(cutoff=cutoff.text)))
            count = result.rowcount or 0
            if count:
                logger.info("[EDITING_LOCK_CLEANUP] %s: released %d stale locks", table, count)
            total += count
            if total >= _BATCH_LIMIT:
                break
        await db.commit()
    if total:
        logger.info("[EDITING_LOCK_CLEANUP] round complete: released=%d", total)
