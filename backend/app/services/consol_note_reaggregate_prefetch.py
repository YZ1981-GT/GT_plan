"""合并附注子树重汇总的章节级来源批取。"""
from __future__ import annotations

from typing import Any

from app.services.consol_note_reaggregate_result import ACTION_ELIM, ACTION_PULL, _action
from app.services.consol_note_detail_source_service import load_source_tables
from app.services.consol_note_topn import section_topn_limit


def prepare_section_scope(run: Any, sid: str) -> tuple[set[str] | None, set[str] | None]:
    from app.services.consol_note_confirmed_agg import conflict_error, scoped_leaves, validate_merge
    from app.services.consol_note_formula_service import find_table

    if sid in run.option_conflicts:
        raise conflict_error(run.option_conflicts[sid])
    option = run.agg_options.get(sid)
    if option is None:
        return None, None
    keys = {leaf.node_key for leaf in scoped_leaves(run.tree, option, run.node.node_key)}
    headers = (find_table(run.template_type, sid) or {}).get("headers") or []
    validate_merge(option, headers)
    # 后序标出有入选数据叶的分支，父节点只读这些分支的新结果。
    branches = set(keys)
    for node in run.order:
        if any(c.node_key in branches for c in node.children):
            branches.add(node.node_key)
    # 范围外分支的差额也不重算。入选分支的差额仍沿用现有口径。
    branches.update(c.node_key for node in run.order if node.node_key in branches
                    for c in node.children if _action(c) == ACTION_ELIM)
    return keys, branches


async def prefetch_section_sources(run: Any, section_id: str) -> None:
    """为一次章节重汇总批取全部叶子来源，结果写入 ``run.source_tables``。

    ``run`` 是 `_Run` 编排对象；独立成伴生模块，避免主编排文件越过 800 行门，
    也让「批取一次」成为可单独静态验证的调用边界。
    """
    topn = section_topn_limit(run.template_type, section_id)
    if not topn and section_id not in run.bound_sections:
        return
    source_ids = list(dict.fromkeys(
        node.project_id
        for node in run.order
        if _action(node) == ACTION_PULL and node.project_id is not None
        and (run.scope_keys is None or node.node_key in run.scope_keys)
    ))
    if getattr(run, 'access', None) is not None:
        source_ids = [pid for pid in source_ids if await run.access.can_read(pid)]
    if not source_ids:
        run.source_tables[section_id] = {}
        return
    run.source_tables[section_id] = await load_source_tables(
        run.db,
        source_ids,
        section_id,
        run.year,
        template_type=run.template_type,
        consol_project_id=run.project_id,
    )
