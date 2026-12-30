"""公式推送提交后的副作用（由 engine.run_and_commit 拆出，engine 行数已到上限）。

- E1 值来源重建（原 ``rebuild_e1_after_commit``，口径不变）；
- 写进已裁剪页签的格列入回执（spec trim-refresh-sampling-defect-closure R2.2）：推送照常写入，只如实列出。

主事务已提交，两件事都 fail-open：失败只告警，不影响推送结果。
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.services.formula_push.results import RunResult

logger = logging.getLogger("app.services.formula_push.engine")

#: 回执里列出的被裁写入条数上限（总数另给）
TRIMMED_WRITE_LIMIT = 50


async def _rebuild_e1(project_id: UUID, year: int, triggered_by: UUID | None, result: RunResult) -> None:
    touches_e1 = any(
        str(item.get("wp_code") or "").split("-")[0].upper() == "E1"
        and item.get("status") == "pushed"
        for item in getattr(result, "workpapers", ()) if isinstance(item, dict)
    )
    if not touches_e1:
        return
    try:
        from app.services.formula_hub.linkage_e1 import rebuild_e1_sources

        outcome = await rebuild_e1_sources(project_id, year, triggered_by)
        if outcome.get("status") == "failed":
            result.add_warning(f"E1 值来源刷新失败：{outcome.get('reason') or '未知原因'}")
    except Exception as exc:  # noqa: BLE001 — 主推送已经提交，来源失败只告警并由 health 暴露
        logger.exception("公式推送后重建 E1 值来源失败 project=%s year=%s", project_id, year)
        result.add_warning(f"E1 值来源刷新失败：{type(exc).__name__}")


async def annotate_trimmed_writes(db: Any, project_id: UUID, result: RunResult) -> None:
    """底稿域写入的地址是 ``{底稿}/{页签}/{条目}``，页签已裁剪（C 类或粗裁）的记进 ``result.trimmed_writes``。"""
    writes = [i for i in result.items if i.domain == "workpaper" and i.action == "write" and i.addr_id]
    if not writes:
        return
    from app.services.sheet_trim_state import try_load_sheet_trim_state

    state = await try_load_sheet_trim_state(db, project_id)
    if state is None:
        return
    hits: list[dict[str, Any]] = []
    for item in writes:
        parts = str(item.addr_id).split("/", 2)
        if len(parts) < 3:
            continue
        reason = state.reason(parts[1])
        if reason:
            hits.append({"rule_id": item.rule_id, "wp_code": parts[0], "sheet_code": parts[1],
                         "item": parts[2], "addr_id": item.addr_id, "trim_reason": reason})
    if not hits:
        return
    result.trimmed_write_count = len(hits)
    result.trimmed_writes = hits[:TRIMMED_WRITE_LIMIT]
    sheets = sorted({h["sheet_code"] for h in hits})
    shown = "、".join(sheets[:8]) + (" 等" if len(sheets) > 8 else "")
    result.add_warning(f"{len(hits)} 格写进了已裁剪的页签（{shown}）：数值照常推送，页签恢复后可直接使用")


def make_after_commit(
    db: Any, *, project_id: UUID, year: int, triggered_by: UUID | None,
) -> Callable[[RunResult], Awaitable[None]]:
    async def after_commit(result: RunResult) -> None:
        await _rebuild_e1(project_id, year, triggered_by, result)
        try:
            await annotate_trimmed_writes(db, project_id, result)
        except Exception:  # noqa: BLE001 — 只是回执说明，失败不影响推送
            logger.warning("公式推送：标注写入已裁剪页签失败 project=%s", project_id, exc_info=True)

    return after_commit
