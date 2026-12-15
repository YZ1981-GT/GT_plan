"""合并项目退出原上级树时的说明（spec consol-note-d1-refresh-integrity D-1，需求 R3.2）。

原上级的合并数只计树内合并项目的已审批分录（``consol_calc_basis.load_tree_entries``），平台不留企业树成员历史：
项目一离开，它及其下级合并项目的已审批分录随之移出原上级，原上级既不计入也不列出。``group_links.sync_group_links``
在调用方传了 ``notices`` 时调本模块，把说明追加给向导保存、拖拽改上级、导出回导、批量建项与挂接子企业（响应头）的结果提示；
批量建项预校验由 ``preview_exit_notices`` 按导入前后两份推导给出预计说明。
shortcut: 只在关系变更提示里写明，不保留成员历史快照；要追溯原上级口径须另立需求做历史快照。
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consolidation_models import EliminationEntry, ReviewStatusEnum
from app.models.core import Project
from app.services.note_section_catalog import normalize_report_scope


async def approved_entry_counts(db: AsyncSession, project_ids: Iterable[UUID], year: int) -> dict[UUID, int]:
    """各合并项目该年度计入合并的分录笔数，口径同 ``consol_calc_basis.load_tree_entries``：已审批、未删、本年度。

    shortcut: 条件与 ``load_tree_entries`` 各写一份（该文件已超行数白名单，不再往里加函数）；口径变动时两处一起改。
    """
    ids = sorted(set(project_ids), key=str)
    if not ids:
        return {}
    rows = (await db.execute(
        sa.select(EliminationEntry.project_id, sa.func.count())
        .where(EliminationEntry.project_id.in_(ids), EliminationEntry.year == year,
               EliminationEntry.is_deleted == sa.false(),
               EliminationEntry.review_status == ReviewStatusEnum.approved)
        .group_by(EliminationEntry.project_id)
    )).all()
    return {pid: int(n) for pid, n in rows if n}


async def consol_exit_notices(
    db: AsyncSession, year: int, records: list[Any], links: dict[UUID, UUID | None],
    updates: list[tuple[UUID, UUID | None]], *, preview: bool = False,
) -> list[str]:
    """``records`` 是改链接前的项目记录（带旧 ``parent_project_id``），``links`` 是新派生链接，``updates`` 是变化行。

    合并项目旧上级非空且旧上级不在新祖先链上 ⇒ 退出；改挂到原上级子树内的其他节点不算。没有已审批分录的不提示。
    ``preview=True``（批量建项预校验）：只读不写，文案改为「导入后将…（预计）」。
    """
    by_id = {rec.id: rec for rec in records}
    children: dict[UUID | None, list[UUID]] = {}
    for child, parent in links.items():
        children.setdefault(parent, []).append(child)

    def new_ancestors(pid: UUID) -> set[UUID]:
        seen: set[UUID] = set()
        cur = links.get(pid)
        while cur is not None and cur not in seen:
            seen.add(cur)
            cur = links.get(cur)
        return seen

    def consol_subtree(pid: UUID) -> list[UUID]:
        out, stack, seen = [], [pid], {pid}
        while stack:
            cur = stack.pop()
            if normalize_report_scope(getattr(by_id.get(cur), "report_scope", None)) == "consolidated":
                out.append(cur)
            for nxt in children.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return out

    moved: list[tuple[UUID, UUID, list[UUID]]] = []
    for pid, _new in updates:
        rec = by_id.get(pid)
        old = getattr(rec, "parent_project_id", None)
        if rec is None or old is None or normalize_report_scope(rec.report_scope) != "consolidated":
            continue
        if old in new_ancestors(pid):
            continue
        moved.append((pid, old, consol_subtree(pid)))
    if not moved:
        return []
    counts = await approved_entry_counts(db, {sid for _p, _o, sub in moved for sid in sub}, year)
    names = {rid: (rec.client_name or "").strip() for rid, rec in by_id.items()}
    missing = {old for _p, old, _s in moved if not names.get(old)}
    if missing:
        rows = (await db.execute(
            sa.select(Project.id, Project.client_name, Project.name).where(Project.id.in_(missing))
        )).all()
        names.update({rid: (client or name or "").strip() for rid, client, name in rows})
    out: list[str] = []
    for pid, old, subtree in moved:
        own = counts.get(pid, 0)
        total = sum(counts.get(sid, 0) for sid in subtree)
        if not total:
            continue
        name = names.get(pid) or "该合并项目"
        parent = names.get(old) or "原上级合并项目"
        who = f"{name}（合并）" if total == own else f"{name}（合并）及其下级合并项目"
        if preview:
            out.append(f"{who}有 {total} 笔已审批分录，导入后将随该项目移出原上级 {parent}，"
                       f"不再计入 {parent} 的合并数（预计，以执行结果为准；平台不保留企业树成员历史）")
            continue
        out.append(f"{who}有 {total} 笔已审批分录，上级变更后已随该项目移出原上级 {parent}，"
                   f"不再计入 {parent} 的合并数（平台不保留企业树成员历史）")
    return out


async def preview_exit_notices(db: AsyncSession, current: Iterable[Any], planned: Iterable[Any]) -> list[str]:
    """批量建项预校验：``current`` / ``planned`` 是导入前 / 导入后的同一批项目（Project-like，带 ``audit_year``）。

    两份派生链接都只用这批项目推导（不读库存的 ``parent_project_id``）：调用方看不见的项目不进来时，
    两边同样缺，不会把可见性截断或库存链接漂移误报成退出。只读，不写库。
    """
    from app.services.consol_group_tree import derive_parent_links, record_from_project

    current, planned = list(current), list(planned)
    out: list[str] = []
    for year in sorted({o.audit_year for o in planned if o.audit_year is not None}):
        before = [record_from_project(o, year) for o in current if o.audit_year == year]
        old = derive_parent_links(before, year)
        new = derive_parent_links([record_from_project(o, year) for o in planned if o.audit_year == year], year)
        records = [replace(rec, parent_project_id=old.get(rec.id)) for rec in before]
        updates = [(rec.id, new.get(rec.id)) for rec in records if new.get(rec.id) != rec.parent_project_id]
        if updates:
            out += await consol_exit_notices(db, year, records, new, updates, preview=True)
    return out
