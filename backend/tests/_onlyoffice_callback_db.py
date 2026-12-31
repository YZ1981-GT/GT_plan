"""OnlyOffice 旧式回调用例的数据库替身：按语句分派，不按调用次序。

回调在加载底稿之前，先查一次 sheet-open binding 状态
（`legacy_drain_ledger.verify_draining_callback`，spec
workpaper-html-onlyoffice-bidirectional-writeback-closure 4.3）。原用例按调用次序给两条结果，
多出的这次查询把底稿结果吃掉了，加载底稿时就 `StopAsyncIteration`。按语句形态分派后，
回调里再多查一条辅助数据也不会让用例崩在与被测行为无关的地方。
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock


def empty_result() -> MagicMock:
    """查到但为空：`.first()` / `.scalar()` / `.scalar_one_or_none()` 都是 None。"""
    result = MagicMock()
    result.first.return_value = None
    result.scalar.return_value = None
    result.scalar_one_or_none.return_value = None
    result.scalars.return_value.all.return_value = []
    result.scalars.return_value.first.return_value = None
    return result


def callback_db(wp_result, proj_result) -> AsyncMock:
    """`_load_wp_or_404` 的两次查询给定结果；binding 查询为空（没有 binding = 非 draining，照常放行）。"""

    async def _execute(stmt, *_args, **_kwargs):
        sql = str(stmt)
        if "FROM projects" in sql:
            return proj_result
        if "FROM working_paper JOIN wp_index" in sql:
            return wp_result
        return empty_result()

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=_execute)
    return db
