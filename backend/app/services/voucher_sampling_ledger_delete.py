"""抽凭台账：删除抽凭表里的凭证行。

- 删的是底稿抽凭表里的那一行（台账本身是现读抽凭表，行没了台账里就没了）。
- 行号键存法（每行一个条目）清空该条目内容；数组存法从数组里去掉该元素。
- 写入前核对位置上还是台账里那一行（读台账后页面可能删行、改行），对不上的不删、计入「已变化」。
- 已核对过的行（有勾选 / 核对栏 / 结论）默认不删，返回 409，确认后带 ``force`` 重发。
- 某张凭证在这张底稿里一行都不剩时，软删 ``sampled_vouchers`` 里这张底稿对这张凭证的登记（留痕，不物理删）。
- 某笔分录在这张底稿里一行都不剩时，在原批次日志追加 ``released_line_fps``：这笔分录可以重新被抽。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_identity import VoucherKey
from app.services.voucher_sampling_exclusion import release_line_fps
from app.services.voucher_sampling_ledger import ROW_MISSING, Place, collect
from app.services.voucher_sampling_ledger_evidence import _codes, _writable
from app.services.voucher_sampling_ledger_rows import iter_rows, parse_payload, row_facts, same_voucher_row


@dataclass(frozen=True)
class DeleteTarget:
    wp_id: str
    entry_id: str
    container: str
    index: int
    line_fp: str = ""
    row_id: str = ""


def _loc(wp_id: str, entry_id: str, container: str, index: int) -> tuple[str, str, str, int]:
    return (wp_id, entry_id, container, index)


def drop_rows(stored: str | None, places: list[Place], *, indexed: bool) -> tuple[str | None, int, int]:
    """在一份抽凭表内容里删掉这些行。返回 (新内容, 删了几行, 位置上已不是这一行的个数)。

    行号键存法删掉即返回 ``None``（条目清空）；数组存法删完全部行时返回剩余内容（可能是空数组）。
    删了 0 行时新内容为原样 ``stored``，调用方据删行数判断要不要写。
    """
    payload = parse_payload(stored)
    if indexed:
        place = places[0]
        if isinstance(payload, dict) and same_voucher_row(row_facts(place.facts.container, place.facts.index, payload), place.facts):
            return None, 1, len(places) - 1
        return stored, 0, len(places)
    rows = {(c, i): r for c, i, r in iter_rows(payload)}
    doomed: dict[str, set[int]] = {}
    changed = 0
    for place in places:
        row = rows.get((place.facts.container, place.facts.index))
        if row is None or not same_voucher_row(row_facts(place.facts.container, place.facts.index, row), place.facts):
            changed += 1
            continue
        doomed.setdefault(place.facts.container, set()).add(place.facts.index)
    if not doomed:
        return stored, 0, changed
    for container, indexes in doomed.items():
        array = payload if container == "" else payload[container]
        payload_list = [row for i, row in enumerate(array) if i not in indexes]
        if container == "":
            payload = payload_list
        else:
            payload[container] = payload_list
    return json.dumps(payload, ensure_ascii=False), sum(len(v) for v in doomed.values()), changed


async def _unregister(db: AsyncSession, project_id: UUID, year: int, wp_id: str, keys: set[str]) -> int:
    from app.models.workpaper_models import SampledVoucher as SV

    removed = 0
    for key in keys:
        vk = VoucherKey.from_str(key)
        result = await db.execute(
            sa.update(SV.__table__)
            .where(
                SV.project_id == project_id,
                SV.year == year,
                SV.working_paper_id == UUID(wp_id),
                SV.voucher_no == vk.voucher_no,
                SV.voucher_date == vk.date_value,
                sa.func.coalesce(SV.company_code, "") == (vk.company_code or ""),
                sa.func.coalesce(SV.voucher_type, "") == (vk.voucher_type or ""),
                SV.is_deleted == sa.false(),
            )
            .values(is_deleted=True)
        )
        removed += int(result.rowcount or 0)
    return removed


async def delete_rows(
    db: AsyncSession, project_id: UUID, user: Any, targets: list[DeleteTarget], *, force: bool = False,
) -> dict[str, Any]:
    from app.services.checklist_response_writer import ChecklistResponseWriter
    from app.services.voucher_sampling_batch import target_by_item

    if not targets:
        raise HTTPException(status_code=400, detail="没有要删除的凭证行")
    c = await collect(db, project_id, user)
    by_loc = {_loc(p.wp_id, p.entry_id, p.facts.container, p.facts.index): p
              for p in c.places if p.status != ROW_MISSING and p.entry_id}
    picked: list[Place] = []
    missing = 0
    for t in dict.fromkeys(targets):
        place = by_loc.get(_loc(t.wp_id, t.entry_id, t.container, t.index))
        if place is None or (t.line_fp and place.facts.fp != t.line_fp) or (t.row_id and place.facts.row_id != t.row_id):
            missing += 1
            continue
        picked.append(place)
    checked = [p for p in picked if p.facts.checked]
    if checked and not force:
        raise HTTPException(status_code=409, detail={
            "message": f"有 {len(checked)} 行已经核对过（有勾选、核对栏或结论），确认后再删除",
            "checked_count": len(checked),
            "wp_codes": sorted({p.wp_code for p in checked}),
        })
    writable, denied = await _writable(db, user, list(dict.fromkeys(p.wp_id for p in picked)))
    deleted = 0
    changed = missing
    touched: dict[str, set[str]] = {}
    touched_fps: dict[str, set[str]] = {}
    for wp_id in writable:
        writer = await ChecklistResponseWriter.for_workpaper(
            db, UUID(wp_id), expected_project_id=project_id, updated_by=user.id,
        )
        by_entry: dict[str, list[Place]] = {}
        for p in picked:
            if p.wp_id == wp_id:
                by_entry.setdefault(p.entry_id, []).append(p)
        for entry_id, group in by_entry.items():
            target = target_by_item(group[0].item_id)
            mirror = bool(target and target.mirror_conclusion)
            stored = (await db.execute(
                sa.text("SELECT remark, conclusion FROM checklist_responses WHERE wp_id = CAST(:wp AS uuid) AND item_id = :item"),
                {"wp": wp_id, "item": entry_id},
            )).first()
            if stored is None:
                changed += len(group)
                continue
            new_text, n_deleted, n_changed = drop_rows(
                stored[1] if mirror and stored[1] else stored[0], group,
                indexed=bool(target and target.shape == "indexed"),
            )
            changed += n_changed
            if not n_deleted:
                continue
            deleted += n_deleted
            await writer.upsert(entry_id, remark=new_text)
            if mirror:
                await writer.upsert(entry_id, conclusion=new_text)
            touched.setdefault(wp_id, set()).update(p.key for p in group if p.key)
            touched_fps.setdefault(wp_id, set()).update(p.facts.fp for p in group if p.facts.fp)
    unregistered = released = 0
    if touched:
        after = await collect(db, project_id, user)
        remaining: dict[str, set[str]] = {}
        remaining_fps: dict[str, set[str]] = {}
        for p in after.places:
            if p.status == ROW_MISSING:
                continue
            if p.key:
                remaining.setdefault(p.wp_id, set()).add(p.key)
            if p.facts.fp:
                remaining_fps.setdefault(p.wp_id, set()).add(p.facts.fp)
        for wp_id, keys in touched.items():
            unregistered += await _unregister(db, project_id, c.year, wp_id, keys - remaining.get(wp_id, set()))
            # 这张底稿里已没有这笔分录：在原批次日志记下释放，已抽排除与台账都不再算它（R9.1）
            gone = touched_fps.get(wp_id, set()) - remaining_fps.get(wp_id, set())
            released += await release_line_fps(db, UUID(wp_id), gone)
    await db.commit()
    return {
        "deleted": deleted,
        "changed": changed,
        "unregistered": unregistered,
        "released_logs": released,
        "denied": _codes(picked, denied),
        "message": _message(deleted, changed, denied=len(denied)),
    }


def _message(deleted: int, changed: int, *, denied: int) -> str:
    parts = [f"已删除 {deleted} 行"]
    if changed:
        parts.append(f"{changed} 行在底稿里已变化或已不存在，未删除")
    if denied:
        parts.append(f"{denied} 张底稿没有编辑权限，未删除")
    return "；".join(parts)
