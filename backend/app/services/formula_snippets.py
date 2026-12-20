"""公式片段库服务（迁移 V291，公式管理体检 #2，2026-12-20）。

把原前端 ``useFormulaSnippetLibrary`` 的纯 localStorage 存储（key=gt-formula-snippets:{projectId}）
落库为项目级 + 用户级持久化。与自定义函数（:mod:`formula_custom_functions`，全局 admin-only）不同：
片段是普通审计员的项目级个人数据，门控走项目访问权限。

落库走 **async**（同 :mod:`formula_custom_functions` 先例）：路由 ``Depends(get_db)`` 注入 async 会话，
服务层只 flush、路由统一 commit（平台铁律）。本模块纯 DB 读写，无进程内缓存（片段是个人数据，
每次从库里读，不像自定义函数需注册进引擎）。
"""
from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.formula_snippet_models import FormulaSnippetRow


def _norm_name(name: str) -> str:
    """片段名去首尾空白；空名拒收（与迁移 ck_formula_snippet_name_not_blank 一致）。"""
    trimmed = (name or "").strip()
    if not trimmed:
        raise ValueError("片段名不能为空")
    return trimmed


async def list_snippets(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """列出某项目某用户的全部片段（按更新时间倒序）。"""
    rows = (await db.execute(
        sa.select(FormulaSnippetRow)
        .where(FormulaSnippetRow.project_id == project_id, FormulaSnippetRow.user_id == user_id)
        .order_by(FormulaSnippetRow.updated_at.desc())
    )).scalars().all()
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "expression": r.expression,
            "createdAt": int(r.created_at.timestamp() * 1000) if r.created_at else None,
            "updatedAt": int(r.updated_at.timestamp() * 1000) if r.updated_at else None,
        }
        for r in rows
    ]


async def save_snippet(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID,
                       name: str, expression: str) -> dict[str, Any]:
    """保存片段：同项目同用户同名 ⇒ 覆盖表达式（对应原 localStorage 同名覆盖语义）；否则新增。

    服务层只 flush，路由统一 commit。 Raises: ValueError（空名/空表达式）。"""
    trimmed_name = _norm_name(name)
    trimmed_expr = (expression or "").strip()
    if not trimmed_expr:
        raise ValueError("片段表达式不能为空")

    existing = (await db.execute(
        sa.select(FormulaSnippetRow)
        .where(FormulaSnippetRow.project_id == project_id,
               FormulaSnippetRow.user_id == user_id,
               FormulaSnippetRow.name == trimmed_name)
    )).scalar_one_or_none()

    if existing is not None:
        existing.expression = trimmed_expr  # updated_at 由 onupdate 自动刷新
        await db.flush()
    else:
        row = FormulaSnippetRow(
            project_id=project_id, user_id=user_id,
            name=trimmed_name, expression=trimmed_expr,
        )
        db.add(row)
        await db.flush()

    # 统一在 flush 后重新查询拿最新行（避免 async 上下文访问 ORM 懒加载属性触发 MissingGreenlet）
    fresh = (await db.execute(
        sa.select(FormulaSnippetRow)
        .where(FormulaSnippetRow.id == (existing.id if existing is not None else row.id))
    )).scalar_one()
    return {
        "id": str(fresh.id),
        "name": fresh.name,
        "expression": fresh.expression,
        "createdAt": int(fresh.created_at.timestamp() * 1000) if fresh.created_at else None,
        "updatedAt": int(fresh.updated_at.timestamp() * 1000) if fresh.updated_at else None,
    }


async def delete_snippet(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID,
                         snippet_id: uuid.UUID) -> bool:
    """删除片段（限本人本人项目内）。返回是否删到行。服务层只 flush，路由统一 commit。"""
    result = await db.execute(
        sa.delete(FormulaSnippetRow)
        .where(FormulaSnippetRow.id == snippet_id,
               FormulaSnippetRow.project_id == project_id,
               FormulaSnippetRow.user_id == user_id)
    )
    await db.flush()
    return result.rowcount > 0


async def clear_snippets(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """清空某项目某用户的全部片段。返回删除行数。服务层只 flush，路由统一 commit。"""
    result = await db.execute(
        sa.delete(FormulaSnippetRow)
        .where(FormulaSnippetRow.project_id == project_id, FormulaSnippetRow.user_id == user_id)
    )
    await db.flush()
    return result.rowcount or 0