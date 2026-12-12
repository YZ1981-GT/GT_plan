"""D7 合同负债「底稿表间关联」处理器（spec d5-d6-d7-formula-hub-linkage §3；与 D3 同构）。

D7-1 审定表在前端读时由 D7-2 明细 SUMIF 现算；关联这一步：

1. D7-2 跟随四表（:mod:`d7_detail_seed`，2205 往来单位辅助余额）；
2. 已审批的 2205 调整分录 → D7-2 单位行期末账项 / 重分类调整（:mod:`d7_adjustment_bringin`）；
3. D7-4 分析表试算表借 / 贷合计 ← 余额表叶子科目（:mod:`d3_analysis_totals` 的 D7 声明）；
   以上写入走底稿 CAS（与 D2 同一 ``_write``）；
4. 按同一模型（:mod:`d7_adjudication`）记录各值来源（:mod:`d7_value_sources`），清掉本次不再产生的旧来源。
"""
from __future__ import annotations

import uuid
from typing import Any

from app.services.formula_hub import linkage_common as lc


async def link_d7(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d2_value_sources, d3_analysis_totals, d7_adjudication, d7_detail_seed
    from app.services.formula_hub import checklist_value_sources
    from app.services.formula_hub import d7_adjustment_bringin as bringin
    from app.services.formula_hub import d7_value_sources
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_hub.linkage_d3 import prune_stale
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D7")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    segments = await lc.segments(db, project_id, "D7")
    seeded, seed_report = await d7_detail_seed.seed_detail(db, project_id, year, remarks, segments)
    remarks.update(seeded)
    groups = await lc.approved_groups(db, project_id, year, bringin.GROSS_PREFIX, "D7")
    adjustment_results: list[dict[str, Any]] = lc.FAILED if groups is None else []
    if groups is not None:
        detail_raw, ledger_raw, adjustment_results = bringin.plan(remarks, groups, segments)
        if detail_raw is not None:
            seeded[d7_adjudication.DETAIL_ITEM] = detail_raw
        if ledger_raw is not None:
            seeded[bringin.LEDGER_ITEM] = ledger_raw
    totals_spec = d3_analysis_totals.D7
    occ = await d3_analysis_totals.occurrence(db, project_id, year, totals_spec)
    seeded.update(d3_analysis_totals.writes(remarks, occ, totals_spec))
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded, wp_code="D7")
        if conflict:
            return {"wp_code": "D7", "status": "conflict", "reason": conflict}
        remarks.update(seeded)
    model = d7_adjudication.totals_from_remarks(remarks, segments)
    analysis = d3_analysis_totals.records(wp_id, occ, totals_spec)
    if not model["hasDetail"] and not any(k.startswith("D7-1-adj-") and k != d7_adjudication.TB_CURRENT for k in remarks):
        saved = await d2_value_sources.save(db, project_id, year, wp_id, analysis, triggered_by, wp_code="D7") \
            if analysis else 0
        return lc.result("D7", "skipped", seeded, saved, gap="明细表还没有行")
    tb = await lc.tb_amounts(db, project_id, year, ("2205",))
    records = d7_value_sources.all_records(wp_id, remarks, tb, segments, seed_report=seed_report) + analysis
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by, wp_code="D7")
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in records},
                      (d7_adjudication.DETAIL_ITEM, d7_value_sources.ADJ_ITEM, *totals_spec.items), "D7")
    # 检查表计算过程入值来源（D7-3 借贷平衡 / D7-7 凭证检查异常率）；fail-open。
    checklist_saved = await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D7")
    return lc.result("D7", "linked" if d7_adjudication.DETAIL_ITEM in seeded else "unchanged", seeded, saved,
                     seed_report=seed_report, adjustments=adjustment_results, gap=d7_adjudication.gap_reason(model),
                     checklist_sources=checklist_saved)
