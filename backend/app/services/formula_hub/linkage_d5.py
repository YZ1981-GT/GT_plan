"""D5 应收款项融资「底稿表间关联」处理器（spec d5-d6-d7-formula-hub-linkage §4）。

D5-1 审定表在前端读时由 D5-2 明细按类别 SUMIF 现算（:mod:`d5_adjudication`）；关联这一步只写 D5-2（跟随 1124 辅助
余额、已审批 1124 调整带入，见 :mod:`d5_linkage_parts`），写入走底稿 CAS，再按同一模型记录来源、清旧来源。
"""
from __future__ import annotations

import uuid
from typing import Any

from app.services.formula_hub import linkage_common as lc


async def link_d5(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d2_value_sources, d5_adjudication
    from app.services.formula_hub import d5_linkage_parts as parts
    from app.services.formula_hub import checklist_value_sources
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_hub.linkage_d3 import prune_stale
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D5")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    seeded, seed_report = await parts.seed_detail(db, project_id, year, remarks)
    remarks.update(seeded)
    groups = await lc.approved_groups(db, project_id, year, parts.GROSS_PREFIX, "D5")
    adjustment_results: list[dict[str, Any]] = lc.FAILED if groups is None else []
    if groups is not None:
        detail_raw, ledger_raw, adjustment_results = parts.plan_bringin(remarks, groups)
        if detail_raw is not None:
            seeded[d5_adjudication.DETAIL_ITEM] = detail_raw
        if ledger_raw is not None:
            seeded[parts.LEDGER_ITEM] = ledger_raw
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded, wp_code="D5")
        if conflict:
            return {"wp_code": "D5", "status": "conflict", "reason": conflict}
        remarks.update(seeded)
    model = d5_adjudication.totals_from_remarks(remarks)
    if not model["hasDetail"] and not any(k.startswith("D5-1-adj-") for k in remarks):
        return lc.result("D5", "skipped", seeded, 0, gap="明细表还没有行")
    tb = await lc.tb_amounts(db, project_id, year, (parts.GROSS_PREFIX,))
    records = parts.all_records(wp_id, remarks, tb, seed_report)
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by, wp_code="D5")
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in records},
                      (d5_adjudication.DETAIL_ITEM, parts.ADJ_ITEM), "D5")
    await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D5")
    return lc.result("D5", "linked" if d5_adjudication.DETAIL_ITEM in seeded else "unchanged", seeded, saved,
                     seed_report=seed_report, adjustments=adjustment_results, gap=d5_adjudication.gap_reason(model))
