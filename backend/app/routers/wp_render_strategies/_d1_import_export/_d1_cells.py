"""D1 Excel 导入写底稿条目的兼容入口。

D1 调用方保留原函数签名；active 底稿归属、字段白名单、版本推进和跨方言 upsert
统一委派 :mod:`app.services.checklist_response_writer`。提交仍由 D1 编排层负责。
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.checklist_response_writer import (
    ChecklistResponseWorkpaperNotFound,
    ChecklistResponseWriter,
)

_UNSET: Any = object()


async def _writer_scope(
    db: AsyncSession,
    wp_id: Any,
    *,
    expected_project_id: Any | None = None,
) -> ChecklistResponseWriter:
    try:
        return await ChecklistResponseWriter.for_workpaper(
            db,
            wp_id,
            expected_project_id=expected_project_id,
        )
    except ChecklistResponseWorkpaperNotFound as exc:
        raise HTTPException(404, "底稿不存在") from exc


async def wp_project_id(db: AsyncSession, wp_id: Any) -> Any:
    """active 底稿所属项目；不存在或已删除均按既有语义返回 404。"""
    return (await _writer_scope(db, wp_id)).project_id


async def upsert_d1_response(
    db: AsyncSession,
    wp_id: Any,
    item_id: str,
    *,
    remark: Any = _UNSET,
    conclusion: Any = _UNSET,
    project_id: Any = None,
) -> None:
    """兼容 D1 调用；``project_id`` 仅作预期归属校验，不作为写入来源。"""
    values = {
        name: value
        for name, value in (("conclusion", conclusion), ("remark", remark))
        if value is not _UNSET
    }
    if not values:
        raise ValueError("upsert_d1_response 至少要写 remark 或 conclusion")
    scope = await _writer_scope(db, wp_id, expected_project_id=project_id)
    await scope.upsert(item_id, **values)
