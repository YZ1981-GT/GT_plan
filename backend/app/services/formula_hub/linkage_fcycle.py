"""F 循环「检查表值来源」挂钩（取代 ``linkage_f2``，按 :mod:`f_cycle_registry` 对所有登记循环通用）。

F 循环不做审定表行同步（审定表由前端读时现算），不进 ``wp_table_linkage.json`` / ``HANDLERS``；
只把检查表派生值写进值来源库。两个触发点，都 fail-open：

* 统一刷新「底稿表间关联」步骤（``refresh._link_step``）→ :func:`run_f_checklist_sources`：
  逐个登记循环、逐个主底稿读 ``{code}-%`` 条目 → 落库 + 清旧键；
* 底稿保存事件（``table_linkage.on_workpaper_saved`` 的 F 分支）→ :func:`on_f_saved`。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

from app.services.formula_hub.f_cycle_registry import f_codes

logger = logging.getLogger(__name__)


async def read_responses(db: Any, wp_id: uuid.UUID, code: str) -> dict[str, dict[str, Any]]:
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion FROM checklist_responses "
        "WHERE wp_id = :wp AND item_id LIKE :prefix"
    ), {"wp": str(wp_id), "prefix": f"{code}-%"})).all()
    return {r.item_id: {"remark": r.remark, "conclusion": r.conclusion} for r in rows}


async def find_wp_ids(db: Any, project_id: uuid.UUID, code: str) -> list[uuid.UUID]:
    rows = (await db.execute(sa.text(
        "SELECT wp.id FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "WHERE wp.project_id = :pid AND wi.project_id = :pid AND wi.wp_code = :code "
        "AND wp.is_deleted = false AND wi.is_deleted = false"
    ), {"pid": str(project_id), "code": code})).all()
    return [r.id for r in rows]


async def save_checklist_sources(db: Any, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, code: str,
                                 triggered_by: uuid.UUID | None = None) -> int:
    """一张底稿：读条目 → 组记录 → 落库 + 清旧键。返回写入条数（fail-open）。

    读条目包在 SAVEPOINT 里：PG 上一条 SQL 失败会让整个事务 aborted，不能连累统一刷新步骤。
    """
    from app.services.formula_hub import checklist_value_sources

    try:
        async with db.begin_nested():
            responses = await read_responses(db, wp_id, code)
    except Exception as exc:  # noqa: BLE001 —— 来源记录失败不影响业务写入
        logger.warning("%s 检查表条目读取失败 wp=%s: %s", code, wp_id, exc)
        return 0
    if not responses:
        return 0
    return await checklist_value_sources.save_and_prune(db, project_id, year, wp_id, responses, triggered_by, code)


async def run_f_checklist_sources(db: Any, project_id: uuid.UUID, year: int,
                                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    """统一刷新挂钩：逐个登记循环写检查表来源；单循环 / 单底稿失败不影响其他。"""
    out: dict[str, Any] = {}
    for code in f_codes():
        try:
            async with db.begin_nested():
                wp_ids = await find_wp_ids(db, project_id, code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 检查表来源：查底稿失败 project=%s: %s", code, project_id, exc)
            out[code] = {"wp_code": code, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300],
                         "sources_written": 0}
            continue
        written = 0
        for wp_id in wp_ids:
            written += await save_checklist_sources(db, project_id, year, wp_id, code, triggered_by)
        out[code] = {"wp_code": code, "status": "linked" if wp_ids else "skipped",
                     "reason": None if wp_ids else f"项目无 {code} 底稿", "sources_written": written}
    return out


async def on_f_saved(code: str, project_id: Any, year: int, wp_id: Any, actor_id: Any = None) -> int:
    """底稿保存事件挂钩：独立会话写来源并提交。"""
    from app.core.database import async_session

    try:
        async with async_session() as db:
            written = await save_checklist_sources(db, uuid.UUID(str(project_id)), int(year),
                                                   uuid.UUID(str(wp_id)), code, _as_uuid(actor_id))
            await db.commit()
            return written
    except Exception:  # noqa: BLE001
        logger.exception("%s 保存后检查表来源记录失败 project=%s wp=%s", code, project_id, wp_id)
        return 0


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None
