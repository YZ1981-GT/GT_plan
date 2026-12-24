"""E1 货币资金「检查表值来源」挂钩（2026-12-12，spec 公式管理 E1/D1 缺口收口）。

E1 与 D 循环不同：**不做审定表行同步**（E1-1 审定表跨 sheet 取数全在前端读时现算，
``formula_push/bindings/e1.py`` 31 条规则负责四表 → 明细 → 附注的推送），因此不进
``wp_table_linkage.json`` 注册表 / ``table_linkage.HANDLERS``。本模块只补 D 循环已收口、
E1 缺失的那一半：**检查表派生值入值来源库**（:mod:`checklist_value_sources` SPECS["E1"]
+ 聚合器），让公式管理「数据链路 / 值来源」能回答「E1-2 期末折算人民币 / E1-6 调节后余额
是怎么算出来的」。

两个触发点（都 fail-open，来源记录失败不影响业务写入）：
* 统一刷新「底稿表间关联」步骤（``formula_hub/refresh._link_step``，跑完 D/H/I 关联后）：
  逐个 E1 主底稿读 ``E1-%`` 条目 → 组记录 → 落库 + 清旧键；
* 底稿保存事件 ``WORKPAPER_SAVED``（``formula_hub/table_linkage.on_workpaper_saved``
  的 E1 分支 → :func:`on_e1_saved`）：单底稿粒度同上，审计师改完数不点刷新也有来源。

口径铁律见 :mod:`checklist_value_sources` 模块 docstring（宁缺勿造 / 合计行跳过 / round 口径）。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)

#: 本模块读取的条目前缀（checklist_responses 里 E1 各表行 JSON / 标量键）
ITEM_PREFIX = "E1-"


async def read_e1_responses(db: Any, wp_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    """读一张 E1 底稿的全部 ``E1-%`` checklist_responses（与 ``linkage_d1._read_responses`` 同形）。"""
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion, updated_at FROM checklist_responses "
        "WHERE wp_id = :wp AND item_id LIKE :prefix"
    ), {"wp": str(wp_id), "prefix": f"{ITEM_PREFIX}%"})).all()
    return {r.item_id: {"remark": r.remark, "conclusion": r.conclusion} for r in rows}


async def find_e1_wp_ids(db: Any, project_id: uuid.UUID) -> list[uuid.UUID]:
    """本项目全部未删除 E1 主底稿 id（一个项目理论上一张，多张全处理）。"""
    rows = (await db.execute(sa.text(
        "SELECT wp.id FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "WHERE wp.project_id = :pid AND wi.project_id = :pid AND wi.wp_code = 'E1' "
        "AND wp.is_deleted = false AND wi.is_deleted = false"
    ), {"pid": str(project_id)})).all()
    return [r.id for r in rows]


async def save_e1_checklist_sources(db: Any, project_id: uuid.UUID, year: int, wp_id: uuid.UUID,
                                    triggered_by: uuid.UUID | None = None) -> int:
    """一张 E1 底稿：读条目 → 组检查表来源记录 → 落库 + 清旧键。返回写入条数（fail-open）。

    读条目包在 SAVEPOINT 里：PG 上一条 SQL 失败会让整个事务 aborted，不能连累调用方（统一刷新步骤）。
    落库 / 清理在 ``save_and_prune`` 内部各自 fail-open。
    """
    from app.services.formula_hub import checklist_value_sources

    try:
        async with db.begin_nested():
            responses = await read_e1_responses(db, wp_id)
    except Exception as exc:  # noqa: BLE001 —— 来源记录失败不影响业务写入
        logger.warning("E1 检查表条目读取失败 wp=%s: %s", wp_id, exc)
        return 0
    if not responses:
        return 0
    return await checklist_value_sources.save_and_prune(db, project_id, year, wp_id, responses, triggered_by, "E1")


async def _source_health(db: Any, wp_id: uuid.UUID, project_id: uuid.UUID, year: int) -> dict[str, Any]:
    from app.services.formula_hub.e1_source_health import compute_e1_source_health

    return await compute_e1_source_health(db, wp_id, project_id, year)


async def run_e1_checklist_sources(db: Any, project_id: uuid.UUID, year: int,
                                   triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    """统一刷新挂钩（``formula_hub.refresh._link_step``）：逐个 E1 底稿写检查表来源；单底稿失败不影响其他。"""
    try:
        async with db.begin_nested():
            wp_ids = await find_e1_wp_ids(db, project_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("E1 检查表来源：查底稿失败 project=%s: %s", project_id, exc)
        return {"wp_code": "E1", "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300],
                "sources_written": 0}
    written = 0
    failures: list[str] = []
    for wp_id in wp_ids:
        written += await save_e1_checklist_sources(db, project_id, year, wp_id, triggered_by)
        health = await _source_health(db, wp_id, project_id, year)
        if health.get("status") not in {"fresh", "no_source"}:
            failures.append(f"{wp_id}: {health.get('text') or health.get('status')}")
    if failures:
        return {"wp_code": "E1", "status": "failed", "reason": "；".join(failures)[:300],
                "sources_written": written}
    return {"wp_code": "E1", "status": "linked" if wp_ids else "skipped",
            "reason": None if wp_ids else "项目无 E1 底稿", "sources_written": written}


async def rebuild_e1_sources(project_id: Any, year: int, actor_id: Any = None) -> dict[str, Any]:
    """公式推送提交后的项目级重建；独立事务确保读到刚提交的数据。"""
    from app.core.database import async_session

    try:
        async with async_session() as db:
            result = await run_e1_checklist_sources(
                db, uuid.UUID(str(project_id)), int(year), _as_uuid(actor_id),
            )
            if result.get("status") == "failed":
                await db.rollback()
            else:
                await db.commit()
            return result
    except Exception as exc:  # noqa: BLE001 — 主推送已经提交，来源失败由 health 暴露
        logger.exception("公式推送后重建 E1 值来源失败 project=%s year=%s", project_id, year)
        return {"wp_code": "E1", "status": "failed", "reason": type(exc).__name__,
                "sources_written": 0}


async def on_e1_saved(project_id: Any, year: int, wp_id: Any, actor_id: Any = None) -> int | None:
    """独立事务刷新来源：成功返回实际写入数（可为 0），失败返回 None。"""
    from app.core.database import async_session

    try:
        async with async_session() as db:
            pid = uuid.UUID(str(project_id))
            wid = uuid.UUID(str(wp_id))
            written = await save_e1_checklist_sources(db, pid, int(year), wid, _as_uuid(actor_id))
            health = await _source_health(db, wid, pid, int(year))
            if health.get("status") not in {"fresh", "no_source"}:
                await db.rollback()
                logger.warning("E1 保存后来源未同步 project=%s wp=%s: %s", project_id, wp_id,
                               health.get("reason") or health.get("status"))
                return None
            await db.commit()
            return written
    except Exception:  # noqa: BLE001
        logger.exception("E1 保存后检查表来源记录失败 project=%s wp=%s", project_id, wp_id)
        return None


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None