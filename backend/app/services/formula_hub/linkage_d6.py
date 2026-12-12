"""D6 合同资产「底稿表间关联」处理器（spec d5-d6-d7-formula-hub-linkage §5）。

D6-1 审定表在前端读时由 D6-2（按合同类型）/ D6-3（按计提方式）汇总现算（:mod:`d6_adjudication`）；关联这一步只写
D6-2 / D6-3（跟随 1141 辅助余额、已审批 1141 / 1142 / 1231-05 调整带入，见 :mod:`d6_linkage_parts`），写入走底稿 CAS，
再按同一模型记录来源、清旧来源。
"""
from __future__ import annotations

import uuid
from typing import Any

from app.services.formula_hub import linkage_common as lc


async def link_d6(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d2_value_sources, d6_adjudication
    from app.services.formula_hub import d6_linkage_parts as parts
    from app.services.formula_hub import checklist_value_sources
    from app.services.formula_hub import detail_bringin
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_hub.linkage_d3 import prune_stale
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D6")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    seeded, seed_report = await parts.seed_detail(db, project_id, year, remarks)
    remarks.update(seeded)
    tb_provision = await lc.tb_amounts(db, project_id, year, parts.PROVISION_PREFIXES)
    provision_seeded, provision_seed = parts.seed_provision(remarks, tb_provision)
    seeded.update(provision_seeded)
    remarks.update(provision_seeded)
    adjustment_results: list[dict[str, Any]] = []
    gross_groups = await lc.approved_groups(db, project_id, year, parts.GROSS_PREFIX, "D6")
    provision_groups: list[dict[str, Any]] | None = []
    for prefix in parts.PROVISION_PREFIXES:
        got = await lc.approved_groups(db, project_id, year, prefix, "D6")
        provision_groups = None if got is None or provision_groups is None else provision_groups + got
    for groups, spec in ((gross_groups, parts.gross_bringin_spec()), (provision_groups, parts.provision_bringin_spec())):
        if groups is None:
            adjustment_results += lc.FAILED
            continue
        detail_raw, ledger_raw, results = detail_bringin.plan(spec, remarks, groups)
        adjustment_results += results
        if detail_raw is not None:
            seeded[spec.detail_item] = remarks[spec.detail_item] = detail_raw
        if ledger_raw is not None:
            seeded[spec.ledger_item] = remarks[spec.ledger_item] = ledger_raw
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded, wp_code="D6")
        if conflict:
            return {"wp_code": "D6", "status": "conflict", "reason": conflict}
        remarks.update(seeded)
    model = d6_adjudication.totals_from_remarks(remarks)
    if not model["hasDetail"] and not model["hasProvisionDetail"] and not any(
            k.startswith("D6-1-adj-") for k in remarks):
        return lc.result("D6", "skipped", seeded, 0, gap="明细表还没有行")
    tb_gross = await lc.tb_amounts(db, project_id, year, (parts.GROSS_PREFIX,))
    records = parts.all_records(wp_id, remarks, tb_gross, tb_provision, seed_report)
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by, wp_code="D6")
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in records},
                      (d6_adjudication.DETAIL_ITEM, d6_adjudication.PROVISION_ITEM, parts.ADJ_ITEM), "D6")
    await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D6")
    written_rows = {d6_adjudication.DETAIL_ITEM, d6_adjudication.PROVISION_ITEM} & set(seeded)
    return lc.result("D6", "linked" if written_rows else "unchanged", seeded, saved, seed_report=seed_report,
                     adjustments=adjustment_results, gap=d6_adjudication.gap_reason(model),
                     **({"provision_seed": provision_seed} if provision_seed else {}))
