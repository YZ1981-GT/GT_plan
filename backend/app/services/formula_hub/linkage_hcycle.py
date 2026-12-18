"""H 循环「审定表值来源」挂钩（照 :mod:`linkage_fcycle` 样板，按 :mod:`h_cycle_registry` 分派）。

H 循环不做审定表行同步（H2~H10 审定表由前端读时现算），不进 ``wp_table_linkage.json`` / ``HANDLERS``；
H1 走路径 A（``table_linkage`` 既有登记），H7 前端未实现（``Unavailable``）。本模块只把前端已存
审定标量与行清单重算值写进值来源库。两个触发点，都 fail-open：

* 统一刷新「底稿表间关联」步骤（``refresh._link_step``）→ :func:`run_h_checklist_sources`：
  逐个登记循环、逐个主底稿读 ``{code}-%`` 条目 → 落库 + 清旧键；
* 底稿保存事件（``table_linkage.on_workpaper_saved`` 的 H 分支）→ :func:`on_h_saved`。

🔴 prune 前缀不含 ``H1-1-*``（路径 A 责任，见 :mod:`checklist_h_sources` 文件头）。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from app.services.formula_hub.h_cycle_registry import h_codes
from app.services.formula_hub.linkage_fcycle import (
    _as_uuid,
    find_wp_ids,
    save_checklist_sources,
)

logger = logging.getLogger(__name__)


async def run_h_checklist_sources(db: Any, project_id: uuid.UUID, year: int,
                                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    """统一刷新挂钩：逐个登记循环写审定表来源；单循环 / 单底稿失败不影响其他。"""
    out: dict[str, Any] = {}
    for code in h_codes():
        try:
            async with db.begin_nested():
                wp_ids = await find_wp_ids(db, project_id, code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 审定表来源：查底稿失败 project=%s: %s", code, project_id, exc)
            out[code] = {"wp_code": code, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300],
                         "sources_written": 0}
            continue
        written = 0
        for wp_id in wp_ids:
            written += await save_checklist_sources(db, project_id, year, wp_id, code, triggered_by)
        out[code] = {"wp_code": code, "status": "linked" if wp_ids else "skipped",
                     "reason": None if wp_ids else f"项目无 {code} 底稿", "sources_written": written}
    return out


async def on_h_saved(code: str, project_id: Any, year: int, wp_id: Any, actor_id: Any = None) -> int:
    """底稿保存事件挂钩：独立会话写来源并提交。"""
    from app.core.database import async_session

    try:
        async with async_session() as db:
            written = await save_checklist_sources(db, uuid.UUID(str(project_id)), int(year),
                                                   uuid.UUID(str(wp_id)), code, _as_uuid(actor_id))
            await db.commit()
            return written
    except Exception:  # noqa: BLE001
        logger.exception("%s 保存后审定表来源记录失败 project=%s wp=%s", code, project_id, wp_id)
        return 0