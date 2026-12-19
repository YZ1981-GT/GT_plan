"""I 循环「审定表值来源」挂钩（spec i-cycle-formula-second-tier-closure 波次 2）。

I1~I6 与 D 循环不同：**不做审定表行同步**（I1 明细关联走 ``wp_table_linkage.json`` 路径 A，
审定行清单真库全空），因此不进 ``wp_table_linkage.json`` 注册表 / ``table_linkage.HANDLERS``。
本模块只补值来源那一半：把 :mod:`checklist_i_sources` 记的锚点标量落库 + 清旧键，
让公式管理「数据链路 / 值来源」能回答 ``I{c}-1-tb-amount`` / ``I6-adj-*`` 从哪来。

两个触发点（都 fail-open，来源记录失败不影响业务写入）：
* 统一刷新「底稿表间关联」步骤（``formula_hub/refresh._link_step``，跑完 D/H/E1/F 关联后）：
  逐个 I 底稿读 ``I-%`` 条目 → 组记录 → 落库 + 清旧键；
* 底稿保存事件 ``WORKPAPER_SAVED``（``formula_hub/table_linkage.on_workpaper_saved`` 的 I 分支
  → :func:`on_i_saved`）：单底稿粒度同上，审计师改完数不点刷新也有来源。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)

#: 本模块读取的条目前缀（checklist_responses 里 I 各表标量 / 行 JSON）
ITEM_PREFIX = "I%"


async def read_i_responses(db: Any, wp_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    """读一张 I 底稿的全部 ``I-%`` checklist_responses（与 ``linkage_e1.read_e1_responses`` 同形）。"""
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion, updated_at FROM checklist_responses "
        "WHERE wp_id = :wp AND item_id LIKE :prefix"
    ), {"wp": str(wp_id), "prefix": f"{ITEM_PREFIX}%"})).all()
    return {r.item_id: {"remark": r.remark, "conclusion": r.conclusion} for r in rows}


async def find_i_wp_ids(db: Any, project_id: uuid.UUID) -> list[uuid.UUID]:
    """本项目全部未删除 I 主底稿 id（wp_code IN I1~I6）。"""
    rows = (await db.execute(
        sa.text(
            "SELECT wp.id, wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
            "WHERE wp.project_id = :pid AND wi.project_id = :pid AND wi.wp_code IN :codes "
            "AND wp.is_deleted = false AND wi.is_deleted = false"
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"pid": str(project_id), "codes": ["I1", "I2", "I3", "I4", "I5", "I6"]},
    )).all()
    return [r.id for r in rows]


async def _code_of(db: Any, wp_id: uuid.UUID) -> str | None:
    """底稿 wp_code（records 分派用）；查不到返回 None。"""
    from app.services.formula_hub.i_cycle_registry import i_codes

    try:
        row = (await db.execute(sa.text(
            "SELECT wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
            "WHERE wp.id = :wp AND wp.is_deleted = false AND wi.is_deleted = false"
        ), {"wp": str(wp_id)})).first()
    except Exception as exc:  # noqa: BLE001
        logger.warning("I 值来源：查底稿编码失败 wp=%s: %s", wp_id, exc)
        return None
    code = getattr(row, "wp_code", None) or (row[0] if row else None)
    return code if code in i_codes() else None


async def save_i_checklist_sources(db: Any, project_id: uuid.UUID, year: int, wp_id: uuid.UUID,
                                   triggered_by: uuid.UUID | None = None) -> int:
    """一张 I 底稿：读条目 → 组标量来源记录 → 落库 + 清旧键。返回写入条数（fail-open）。

    读条目包在 SAVEPOINT 里：PG 上一条 SQL 失败会让整个事务 aborted，不能连累调用方（统一刷新步骤）。
    落库 / 清理在 ``save_and_prune`` 内部各自 fail-open（I 分支已挂进 ``records`` / ``prune_prefixes``）。
    """
    from app.services.formula_hub import checklist_value_sources

    try:
        async with db.begin_nested():
            responses = await read_i_responses(db, wp_id)
    except Exception as exc:  # noqa: BLE001 —— 来源记录失败不影响业务写入
        logger.warning("I 审定表条目读取失败 wp=%s: %s", wp_id, exc)
        return 0
    if not responses:
        return 0
    code = await _code_of(db, wp_id)
    if code is None:
        return 0
    return await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, responses, triggered_by, code,
    )


async def run_i_checklist_sources(db: Any, project_id: uuid.UUID, year: int,
                                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    """统一刷新挂钩（``formula_hub.refresh._link_step``）：逐个 I 底稿写值来源；单底稿失败不影响其他。"""
    try:
        async with db.begin_nested():
            wp_ids = await find_i_wp_ids(db, project_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("I 值来源：查底稿失败 project=%s: %s", project_id, exc)
        return {"wp_code": "I", "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300],
                "sources_written": 0}
    written = 0
    for wp_id in wp_ids:
        written += await save_i_checklist_sources(db, project_id, year, wp_id, triggered_by)
    return {"wp_code": "I", "status": "linked" if wp_ids else "skipped",
            "reason": None if wp_ids else "项目无 I 底稿", "sources_written": written}


async def on_i_saved(code: str, project_id: Any, year: int, wp_id: Any, actor_id: Any = None) -> int:
    """底稿保存事件挂钩（``table_linkage.on_workpaper_saved`` 的 I 分支）：独立会话写来源并提交。"""
    from app.core.database import async_session

    try:
        async with async_session() as db:
            written = await save_i_checklist_sources(db, uuid.UUID(str(project_id)), int(year),
                                                     uuid.UUID(str(wp_id)), _as_uuid(actor_id))
            await db.commit()
            return written
    except Exception:  # noqa: BLE001
        logger.exception("%s 保存后审定表值来源记录失败 project=%s wp=%s", code, project_id, wp_id)
        return 0


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None
