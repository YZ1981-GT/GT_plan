"""合并附注预取记录的写入目标解析（2026-12-02，spec 平台提速三项之建议 3）。

``fill_by_formula`` 原先每次调用发 2~3 条 ``consol_note_data`` SELECT；子树重汇总已在
``_load_records`` 把全部 (章节, 节点) 记录一次预取（键 ``{chapter, node_key}``，NULL 行
键为 ``None``），却没被复用 —— 13 节点全树一次 463 条 / 372 ms。

本模块提供 :func:`resolve_record`：预取集命中即返回记录（零查询）；语义与原
``_note_data_record`` + ``_note_data_record_exact`` 路径逐值一致：

- 目标键 ``(章节, node_key)`` 未命中且 node_key 非空 ⇒ 库里没有该节点行（预取集覆盖
  全部节点与 NULL），非根节点直接返 None（调用方造新行）、根节点从 legacy NULL 行复制
  （继承手工格，与原路径的 ``_copy_note_data_record`` 触发条件一致）；
- 不传预取集的调用方（路由 / fill_note_sections）照旧走原查询路径，零回归。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.consol_note_data_models import ConsolNoteData

__all__ = ["resolve_record"]


async def resolve_record(
    db: AsyncSession,
    *,
    preloaded: Mapping[tuple[str, str | None], "ConsolNoteData | None"] | None,
    project_id: UUID,
    year: int,
    section_id: str,
    node_key: str | None,
    is_root_consol: bool,
    copy_record: Any,
    query_record: Any,
    query_exact: Any,
) -> "ConsolNoteData | None":
    """解析 ``fill_by_formula`` 的写入目标行。

    ``preloaded`` 非空（批量调用方）：预取集命中即返回（零查询）；未命中 = 库里没有该行
    （预取集覆盖全部节点与 NULL），根节点从 legacy NULL 行复制（继承手工格）。
    ``preloaded`` 为 None（路由 / fill_note_sections 等旧调用方）：照旧逐章查库。
    ``copy_record`` / ``query_record`` / ``query_exact`` = 调用方的既有读写函数（注入避免环）。
    """
    if preloaded is not None:
        source_record = preloaded.get((section_id, node_key))
        if source_record is None and node_key is not None and is_root_consol:
            source_record = preloaded.get((section_id, None))
        record = source_record
        if node_key is None:
            return record
        # 根节点允许从 legacy NULL 行读取，但写入必须落节点专属行（_note_data_record_exact 语义）
        if record is not None and record.node_key is None:
            record = None
        if record is None and source_record is not None and source_record.node_key is None:
            record = await copy_record(
                db, source_record, project_id=project_id, year=year,
                section_id=section_id, node_key=node_key,
            )
        return record
    source_record = await query_record(
        db, project_id, year, section_id, node_key=node_key, is_root_consol=is_root_consol,
    )
    record = source_record
    if node_key is None:
        return record
    # 根节点允许从 legacy NULL 行读取，但写入时必须落到节点专属行。
    record = await query_exact(db, project_id, year, section_id, node_key=node_key)
    if record is None and source_record is not None and source_record.node_key is None:
        record = await copy_record(
            db, source_record, project_id=project_id, year=year,
            section_id=section_id, node_key=node_key,
        )
    return record
