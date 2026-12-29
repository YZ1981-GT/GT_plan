"""子企业单体附注章节保存 → 用到它的合并附注章节标「待更新」（is_stale）。

原属 spec consol-note-mapping-reuse-and-reference-push（V202）：另有值指纹、值确认降级与 stale 汇总端点。规则模板库 / 值确认 /
结构锁整体退役后（spec note-pull-followup-closure R16，V208 删表）只留在用的这一段：按明细映射绑定找到把该子企业作为
来源的合并项目章节，标 ``ConsolNoteData.is_stale``，回报受影响的合并项目（调用方 ``consol_note_stale_handler`` 提交并推
``consol.note_stale`` SSE）。

只标受影响的节点（2026-12-29）：该企业的数据叶子 + 叶子往上的各级汇总节点 + 项目级兼容行。原先整章全部节点都标，
兄弟子企业、差额户也被标待更新；多层集团下汇总户遇到「下级已存来源过期」会整节点不汇总，误标会一路阻断上级。
企业树读不出或树里找不到该企业时退回整章标记（宁可多标不漏标）。

Service 只 flush 不 commit。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

__all__ = ["affected_node_keys", "on_note_section_saved"]


def affected_node_keys(root: Any, entity_project_id: UUID, entity_node_key: str | None = None) -> set[str] | None:
    """企业树里该企业数据叶子及其全部上级节点的 node_key；树里没有该企业返回 None。

    ``entity_node_key`` 给定时（映射绑定记录的叶子）只认这一个叶子；否则认该项目的全部数据叶子
    （前 N 名表不建映射绑定，同一项目在树里可能同时是母公司户与本部户）。
    """
    keys: set[str] = set()

    def walk(node: Any, path: list[str]) -> None:
        here = path + [node.node_key] if getattr(node, "node_key", "") else path
        is_target = (node.node_key == entity_node_key) if entity_node_key else (
            getattr(node, "kind", None) == "data" and getattr(node, "project_id", None) == entity_project_id
        )
        if is_target:
            keys.update(here)
        for child in getattr(node, "children", None) or []:
            walk(child, here)

    walk(root, [])
    return keys or None


async def on_note_section_saved(
    db: AsyncSession,
    *,
    entity_project_id: UUID,
    section_id: str,
    year: int,
    consol_project_ids: list[UUID] | None = None,
    allow_unbound: bool = False,
    trees: dict[UUID, Any] | None = None,
) -> dict[str, Any] | None:
    """子企业保存了与合并章节 ``section_id`` 对应的单体附注 → 合并项目该章节受影响的节点标 is_stale。

    只看已确认 / 结构已变化的绑定（``consol_note_mapping_binding``）；``consol_project_ids`` 给定时只处理这些合并项目。
    ``allow_unbound=True``：章节没有映射绑定时（前 N 名表按单位动态重排，设计上不建绑定）仍按 ``consol_project_ids``
    处理，由调用方保证这些合并项目已有该企业的其他绑定（企业确属该合并范围）。``trees`` 是调用方共享的企业树缓存。
    返回 ``{"affected_projects": [{consol_project_id, section_id, entity_node_key, entity_project_id}]}``；
    没有受影响的合并项目返回 None。
    """
    from app.models.consol_note_data_models import ConsolNoteData
    from app.models.consol_note_mapping_models import ConsolNoteMappingBinding
    from app.services.consol_note_stale_state import ConsolNoteStaleSource, mark_stale

    query = sa.select(ConsolNoteMappingBinding).where(
        ConsolNoteMappingBinding.entity_project_id == entity_project_id,
        ConsolNoteMappingBinding.section_id == section_id,
        ConsolNoteMappingBinding.status.in_(["confirmed", "stale"]),
    )
    if consol_project_ids is not None:
        query = query.where(ConsolNoteMappingBinding.project_id.in_(consol_project_ids))
    targets: list[tuple[UUID, str | None]] = [
        (binding.project_id, binding.entity_node_key) for binding in (await db.execute(query)).scalars().all()
    ]
    if allow_unbound and consol_project_ids:
        bound = {pid for pid, _key in targets}
        targets += [(pid, None) for pid in consol_project_ids if pid not in bound]
    if not targets:
        return None

    cache = trees if trees is not None else {}
    results: list[dict[str, Any]] = []
    for consol_pid, entity_node_key in targets:
        keys = await _node_keys(db, cache, consol_pid, entity_project_id, entity_node_key)
        stmt = sa.select(ConsolNoteData).where(
            ConsolNoteData.project_id == consol_pid,
            ConsolNoteData.year == year,
            ConsolNoteData.section_id == section_id,
        )
        if keys is not None:
            stmt = stmt.where(sa.or_(ConsolNoteData.node_key.in_(sorted(keys)), ConsolNoteData.node_key.is_(None)))
        for record in (await db.execute(stmt)).scalars().all():
            mark_stale(record, ConsolNoteStaleSource.STANDALONE_NOTE_SAVED)
        results.append({
            "consol_project_id": str(consol_pid),
            "section_id": section_id,
            "entity_node_key": entity_node_key,
            "entity_project_id": str(entity_project_id),
        })
    await db.flush()
    return {"affected_projects": results}


async def _node_keys(
    db: AsyncSession, cache: dict[UUID, Any], consol_pid: UUID, entity_project_id: UUID, entity_node_key: str | None,
) -> set[str] | None:
    """受影响节点集合；企业树读不出 / 树里没有该企业 ⇒ None（整章标记）。"""
    if consol_pid not in cache:
        from app.services.consol_tree_service import build_tree

        try:
            async with db.begin_nested():
                cache[consol_pid] = await build_tree(db, consol_pid)
        except Exception as exc:  # noqa: BLE001 —— 读树失败退回整章标记
            logger.warning("单体附注保存标记合并附注：企业树读取失败 project=%s：%s", consol_pid, exc)
            cache[consol_pid] = None
    root = cache[consol_pid]
    return affected_node_keys(root, entity_project_id, entity_node_key) if root is not None else None
