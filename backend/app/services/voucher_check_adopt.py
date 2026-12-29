"""把核对建议采纳进抽凭行（spec voucher-evidence-recognition-ai R3.4–R3.6）。

单行采纳写入建议值并记人与时间。批量采纳在服务端再看：建议是「是」、这张凭证有附件、
附件上有识别字段、比对依据齐全。不满足的列跳过并列出，不改核对列，也不写结论。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_check_criteria import (
    adopt_suggestions,
    basis_from_attachments,
    mark_attachment_opened,
    suggestion_keys,
)
from app.services.voucher_sampling_ledger import ROW_MISSING, Place
from app.services.voucher_sampling_ledger_rows import iter_rows, parse_payload, row_facts, same_voucher_row


def actor_name(user: Any) -> str:
    for attr in ("full_name", "username"):
        text = getattr(user, attr, None)
        if isinstance(text, str) and text.strip():
            return text.strip()
    return str(getattr(user, "id", "") or "未知")


def stamp_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _locate(payload: Any, place: Place, *, indexed: bool) -> dict | None:
    if indexed:
        rows = [(place.facts.container, 0, payload)] if isinstance(payload, dict) else []
    else:
        rows = iter_rows(payload)
    row = next((item for container, index, item in rows
                if container == place.facts.container and index == place.facts.index), None)
    if row is None or not same_voucher_row(row_facts(place.facts.container, place.facts.index, row), place.facts):
        return None
    return row


def adopt_payload(
    stored: str | None,
    places: list[Place],
    *,
    indexed: bool,
    mode: str,
    by: str,
    at: str,
    basis_for,
    keys_for,
) -> tuple[str | None, list[dict]]:
    """在一份已保存的抽凭表内容里采纳。返回 (新内容或 None=一行都没改, 每行结果)。"""
    payload = parse_payload(stored)
    results: list[dict] = []
    changed = False
    for place in places:
        row = _locate(payload, place, indexed=indexed)
        label = {"wp_code": place.wp_code, "entry_id": place.entry_id, "voucher_no": place.facts.voucher_no}
        if row is None:
            results.append({**label, "adopted": [], "skipped": [{"key": "", "reason": "底稿里这一行已变化或不存在"}]})
            continue
        keys = list(keys_for(place) or suggestion_keys(row))
        outcome = adopt_suggestions(row, keys, by=by, at=at, mode=mode, basis=basis_for(place, row))
        if outcome["adopted"]:
            changed = True
        results.append({**label, **outcome})
    text = json.dumps(payload, ensure_ascii=False) if changed else None
    return text, results


def mark_opened_payload(stored: str | None, places: list[Place], *, indexed: bool) -> tuple[str | None, int]:
    """把「打开过附件」记进行元数据。核对列和结论保持原样。"""
    payload = parse_payload(stored)
    marked = 0
    for place in places:
        row = _locate(payload, place, indexed=indexed)
        if row is None:
            continue
        checks = json.dumps({k: v for k, v in row.items() if k != "_gt"}, ensure_ascii=False, default=str)
        if mark_attachment_opened(row):
            after = json.dumps({k: v for k, v in row.items() if k != "_gt"}, ensure_ascii=False, default=str)
            if after != checks:
                raise RuntimeError("打开附件改动了核对列")
            marked += 1
    text = json.dumps(payload, ensure_ascii=False) if marked else None
    return text, marked


def _loc(place: Place) -> tuple[str, str, str, int]:
    return (place.wp_id, place.entry_id, place.facts.container, place.facts.index)


async def _stored_text(db: AsyncSession, wp_id: str, entry_id: str, *, mirror: bool) -> str | None:
    stored = (await db.execute(
        sa.text(
            "SELECT remark, conclusion FROM checklist_responses "
            "WHERE wp_id = CAST(:wp AS uuid) AND item_id = :item"
        ),
        {"wp": wp_id, "item": entry_id},
    )).first()
    if stored is None:
        return None
    return stored[1] if mirror and stored[1] else stored[0]


async def _write_back(db: AsyncSession, project_id: UUID, user: Any, wp_id: str, entry_id: str, text: str, *, mirror: bool) -> None:
    from app.services.checklist_response_writer import ChecklistResponseWriter

    writer = await ChecklistResponseWriter.for_workpaper(
        db, UUID(wp_id), expected_project_id=project_id, updated_by=user.id,
    )
    await writer.upsert(entry_id, remark=text)
    if mirror:
        await writer.upsert(entry_id, conclusion=text)


async def adopt_ledger(
    db: AsyncSession,
    project_id: UUID,
    user: Any,
    *,
    mode: str,
    targets: list[dict] | None = None,
    batch_ids: list[UUID] | None = None,
) -> dict[str, Any]:
    """采纳台账范围内的核对建议。``targets`` 为空且 mode=batch 时处理当前范围的全部行。"""
    from app.services.voucher_sampling_batch import target_by_item
    from app.services.voucher_sampling_ledger import collect, voucher_evidence
    from app.services.voucher_sampling_ledger_evidence import _codes, _writable

    if mode == "one" and not targets:
        raise HTTPException(status_code=400, detail="没有要采纳的行")
    collected = await collect(db, project_id, user, batch_ids=batch_ids or None)
    live = [p for p in collected.places if p.status != ROW_MISSING and p.entry_id]
    if targets:
        wanted = {
            (str(t["wp_id"]), t["entry_id"], t.get("container") or "", int(t.get("index") or 0)): t
            for t in targets
        }
        picked = [p for p in live if _loc(p) in wanted]
        missing = len(wanted) - len(picked)
    else:
        wanted = {}
        picked = live
        missing = 0
    writable, denied = await _writable(db, user, list(dict.fromkeys(p.wp_id for p in picked)))
    allowed = {p for p in picked if p.wp_id in writable}
    keys = sorted({p.key for p in allowed if p.key})
    evidence = await voucher_evidence(db, project_id, keys, collected.visible)
    by = actor_name(user)
    at = stamp_now()
    results: list[dict] = []
    adopted_n = 0

    def keys_for(place: Place) -> list[str] | None:
        spec = wanted.get(_loc(place)) if wanted else None
        raw = (spec or {}).get("keys") or []
        return list(raw) or None

    def basis_for(place: Place, row: dict) -> dict:
        base = basis_from_attachments(evidence.get(place.key) or [], None)
        base["compare_complete"] = True
        return base

    by_wp: dict[str, list[Place]] = {}
    for place in allowed:
        by_wp.setdefault(place.wp_id, []).append(place)
    for wp_id, group in by_wp.items():
        by_entry: dict[str, list[Place]] = {}
        for place in group:
            by_entry.setdefault(place.entry_id, []).append(place)
        for entry_id, rows in by_entry.items():
            target = target_by_item(rows[0].item_id)
            mirror = bool(target and target.mirror_conclusion)
            indexed = bool(target and target.shape == "indexed")
            stored = await _stored_text(db, wp_id, entry_id, mirror=mirror)
            if stored is None:
                missing += len(rows)
                continue
            new_text, part = adopt_payload(
                stored, rows, indexed=indexed, mode=mode, by=by, at=at,
                basis_for=basis_for, keys_for=keys_for,
            )
            results.extend(part)
            adopted_n += sum(len(item["adopted"]) for item in part)
            if new_text is not None:
                await _write_back(db, project_id, user, wp_id, entry_id, new_text, mirror=mirror)
    if missing:
        results.append({"adopted": [], "skipped": [{"key": "", "reason": f"{missing} 行在底稿里已变化或不存在"}]})
    await db.commit()
    skipped = [item for row in results for item in row.get("skipped") or []]
    return {
        "adopted": adopted_n,
        "skipped": [
            {"key": item.get("key") or "", "reason": item.get("reason") or "",
             "wp_code": row.get("wp_code") or "", "voucher_no": row.get("voucher_no") or ""}
            for row in results for item in (row.get("skipped") or [])
        ],
        "denied": _codes(picked, denied),
        "by": by,
        "at": at,
        "message": f"采纳 {adopted_n} 项，跳过 {len(skipped)} 项",
    }


async def mark_opened_ledger(
    db: AsyncSession, project_id: UUID, user: Any, *, wp_id: str, line_fp: str = "", row_id: str = "",
) -> dict[str, Any]:
    """按底稿 + 分录指纹或行号，把打开附件记进对应抽凭行。"""
    from app.services.voucher_sampling_batch import target_by_item
    from app.services.voucher_sampling_ledger import collect
    from app.services.voucher_sampling_ledger_evidence import _writable

    if not line_fp and not row_id:
        raise HTTPException(status_code=400, detail="缺少行标识")
    collected = await collect(db, project_id, user)
    picked = [
        p for p in collected.places
        if p.wp_id == wp_id and p.status != ROW_MISSING and p.entry_id
        and ((line_fp and p.facts.fp == line_fp) or (row_id and p.facts.row_id == row_id))
    ]
    writable, _denied = await _writable(db, user, [wp_id])
    if wp_id not in writable:
        raise HTTPException(status_code=403, detail="没有这张底稿的编辑权限")
    marked = 0
    by_entry: dict[str, list[Place]] = {}
    for place in picked:
        by_entry.setdefault(place.entry_id, []).append(place)
    for entry_id, rows in by_entry.items():
        target = target_by_item(rows[0].item_id)
        mirror = bool(target and target.mirror_conclusion)
        indexed = bool(target and target.shape == "indexed")
        stored = await _stored_text(db, wp_id, entry_id, mirror=mirror)
        if stored is None:
            continue
        new_text, n = mark_opened_payload(stored, rows, indexed=indexed)
        marked += n
        if new_text is not None:
            await _write_back(db, project_id, user, wp_id, entry_id, new_text, mirror=mirror)
    await db.commit()
    return {"marked": marked, "message": f"已记录打开附件 {marked} 笔" if marked else "没有需要更新的行"}
