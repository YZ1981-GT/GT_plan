"""D1 Excel 导入写底稿条目（``checklist_responses``）的统一入口。

各 sheet 导入原先直接拼 ``INSERT … VALUES (…, NOW()) ON CONFLICT``：漏写 ``project_id``（真库 NOT NULL、无默认；
PG 先校验待插入元组再判冲突 ⇒ 新行、已有行都报 NotNullViolation），``NOW()`` 在 SQLite 不存在 ⇒ D1 各 sheet 的
Excel 导入在真库上一直写不进去。这里按底稿取 ``project_id``，时间用 ``CURRENT_TIMESTAMP``，版本列 +1（页面 CAS
据此认出外部改动，同 ``_confirm_d1_zero``）。
"""
from __future__ import annotations

from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

_UNSET: Any = object()


async def wp_project_id(db: AsyncSession, wp_id: Any) -> Any:
    """底稿所属项目；底稿不存在 ⇒ 404。"""
    row = (await db.execute(sa.text("SELECT project_id FROM working_paper WHERE id = :wp_id"),
                            {"wp_id": str(wp_id)})).first()
    if row is None:
        raise HTTPException(404, "底稿不存在")
    return row[0]


async def upsert_d1_response(db: AsyncSession, wp_id: Any, item_id: str, *, remark: Any = _UNSET,
                             conclusion: Any = _UNSET, project_id: Any = None) -> None:
    """写一个条目的 ``remark`` / ``conclusion``（只写传了的列）；只 flush 语义，提交由调用方负责。"""
    cols = [(name, value) for name, value in (("conclusion", conclusion), ("remark", remark)) if value is not _UNSET]
    if not cols:
        raise ValueError("upsert_d1_response 至少要写 remark 或 conclusion")
    if project_id is None:
        project_id = await wp_project_id(db, wp_id)
    names = ", ".join(n for n, _ in cols)
    binds = ", ".join(f":{n}" for n, _ in cols)
    sets = ", ".join(f"{n} = excluded.{n}" for n, _ in cols)
    await db.execute(
        sa.text(
            f"INSERT INTO checklist_responses (id, project_id, wp_id, item_id, {names}, updated_at) "  # noqa: S608 — 列名为本函数常量
            f"VALUES (:id, :project_id, :wp_id, :item_id, {binds}, CURRENT_TIMESTAMP) "
            f"ON CONFLICT (wp_id, item_id) DO UPDATE SET {sets}, updated_at = CURRENT_TIMESTAMP, "
            "content_version = checklist_responses.content_version + 1"
        ),
        {"id": str(uuid4()), "project_id": project_id, "wp_id": str(wp_id), "item_id": item_id, **dict(cols)},
    )
