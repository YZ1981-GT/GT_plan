"""试算表写入的项目年度串行锁。

试算表重算都是「先按调整分录 / 四表汇总，再把结果整值写回试算表行」。两个事务同时做时，
后写的一方会用自己汇总时的旧结果覆盖另一方刚提交的值（2027-01-01 重药安徽连续批准 13 笔，
一笔借 2001 / 贷 1002 的分录批准成功却没进试算表；复现见 tests/test_trial_balance_recalc_concurrency_pg.py）。

写试算表的入口（未审数 / 调整列 / 审定数重算、审定表发布）进门先取本锁，事务结束释放。
报表生成会在锁内做全量重算，所以它也要在报表锁之前先取本锁，保证所有路径都是
「试算表锁 → 报表锁」的顺序，不会互相等死。同一事务重复取是可重入的。SQLite 不加锁。
"""
from __future__ import annotations

import inspect
from typing import Any
from uuid import UUID

import sqlalchemy as sa


def _dialect_name(db: Any) -> str | None:
    try:
        bind = db.get_bind()
    except Exception:  # noqa: BLE001 — 测试替身没有绑定：按非 PG 处理
        return None
    if inspect.isawaitable(bind):  # AsyncMock 替身的 get_bind 是协程
        close = getattr(bind, "close", None)
        if callable(close):
            close()
        return None
    return getattr(getattr(bind, "dialect", None), "name", None)


async def lock_trial_balance(db: Any, project_id: UUID, year: int) -> None:
    """取本项目本年度试算表的事务级咨询锁（PostgreSQL）；其他方言直接返回。"""
    if _dialect_name(db) != "postgresql":
        return
    await db.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"trial_balance_write:{project_id}:{year}"},
    )
