"""公式目录 + 函数清单路由（spec unified-formula-registry Phase 2/3）。

端点：
- ``GET /api/formula-catalog``          — 本项目有效公式目录（跨 6 域）
- ``GET /api/formula-catalog/stats``    — 按域 / 层级 / 函数的计数摘要
- ``GET /api/formula-catalog/check-rules`` — 全平台校对规则目录（只读，spec formula-governance-coverage-closure R3）
- ``GET /api/formula-functions``        — 已注册函数清单（供前端语法解析器消费）
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access
from app.models.core import User

router = APIRouter(tags=["formula-catalog"])


# ── 公式目录（需项目成员） ────────────────────────────────────────────────────

@router.get("/api/projects/{project_id}/formula-catalog")
async def formula_catalog(
    project_id: uuid.UUID,
    domain: str | None = Query(None, description="逗号分隔域名筛选，如 report,wp"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    """本项目有效公式的扁平目录，可按域筛选。"""
    from app.services.formula_catalog import build_catalog

    domains = [d.strip() for d in domain.split(",") if d.strip()] if domain else None
    entries = await build_catalog(db, project_id, domains=domains)
    return {
        "project_id": str(project_id),
        "total": len(entries),
        "entries": [
            {
                "addr_id": e.addr_id,
                "domain": e.domain,
                "slot_key": e.slot_key,
                "formula_text": e.formula_text,
                "layer": e.layer,
                "function_refs": e.function_refs,
                "target_label": e.target_label,
            }
            for e in entries
        ],
    }


@router.get("/api/projects/{project_id}/formula-catalog/stats")
async def formula_catalog_stats(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    """按域 / 层级 / 函数的计数摘要。"""
    from app.services.formula_catalog import catalog_stats

    return await catalog_stats(db, project_id)


# ── 全平台校对规则目录（登录即可：规则文件与全局设置层，不含项目数据） ──────────────

@router.get("/api/formula-catalog/check-rules")
async def check_rules_catalog(
    source: str | None = Query(None, max_length=40, description="只看一个来源（返回其规则）"),
    q: str = Query("", max_length=100, description="跨来源检索：编号 / 名称 / 公式 / 适用范围"),
    project_id: uuid.UUID | None = Query(None, description="带项目时每类来源附最近一次执行结果 last_run（需项目只读权限）"),
    year: int | None = Query(None, description="审计年度（仅 cross-check 类来源按年度过滤历史）"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """各处校对 / 勾稽 / 质控规则的只读目录（spec formula-governance-coverage-closure R3）。

    不带参数只返回来源清单与计数；``source`` 返回该来源的规则；``q`` 在全部来源里检索。
    每类来源带执行状态 ``execution``（wired / display_only / not_executable）。
    带 ``project_id`` 时再给 ``last_run``（只读，不新增落库；无落库的来源为 null）。
    """
    from app.services.formula_check_catalog import build_check_catalog

    if project_id is not None:
        await assert_project_permission(db, user, project_id, "readonly")
    try:
        return await build_check_catalog(db, source=source or None, keyword=q, project_id=project_id, year=year)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"校对规则来源不存在：{source}") from None


# ── 函数清单（登录即可） ──────────────────────────────────────────────────────

@router.get("/api/formula-functions")
async def formula_functions(
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """已注册函数清单（供前端语法高亮 / 自动补全消费）。"""
    from app.services.formula_engine import _REGISTRY

    functions = []
    for meta in _REGISTRY.list_all():
        arity = meta.get("arity")
        min_args = 0 if arity is None else (arity if isinstance(arity, int) else min(arity))
        max_args = 99 if arity is None else (arity if isinstance(arity, int) else max(arity))
        functions.append({
            "name": meta["name"],
            "arity": arity,
            "minArgs": min_args,
            "maxArgs": max_args,
            "description": meta.get("description") or "",
            "syntax": meta.get("syntax") or "",
            "category": meta.get("category") or "",
        })
    # WP/PREV 的 arity 在 _REGISTRY 里是单值（2），但实际支持 2~3 参
    _MULTI: dict[str, tuple[int, int]] = {"WP": (2, 3), "PREV": (2, 3), "PRIOR": (2, 3)}
    for fn in functions:
        if fn["name"] in _MULTI:
            fn["minArgs"], fn["maxArgs"] = _MULTI[fn["name"]]
    return {"total": len(functions), "functions": functions}


# ── 差异自检（全局静态数据，登录即可；spec tmp_formula_review2 任务 2 / #8） ───────

@router.get("/api/formula-diff-selfcheck")
async def formula_diff_selfcheck(
    subjects: str | None = Query(None, max_length=2000, description="逗号分隔科目代号筛选（缺省全部）"),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """「元数据声明 vs 实际可取数」登记完整性自检（全局静态，不依赖项目/年度）。

    三类判据（运行时可做、不依赖前端源码）：登记完备性 / REALTIME 理由措辞 / 说明措辞。
    PIN 片段对拍依赖前端 AST，留开发侧（``tests/formula_management/meta_parity_skeleton.py``）。
    ``subjects`` 缺省 = 全部已登记科目；返回逐科问题清单与按类计数。"""
    from app.services.formula_diff_selfcheck import selfcheck_all

    codes = [s.strip() for s in subjects.split(",") if s.strip()] if subjects else None
    return selfcheck_all(codes)
