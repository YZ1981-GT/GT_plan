"""D4 营业收入「底稿表间关联」处理器（spec d3-d4-formula-hub-linkage §4.2）。

D4-1 主营 / 其他业务派生行在前端读时由 D4-2 / D4-3 现算，没有要写回的审定行；关联这一步：

1. D4-2 跟随序时账（:mod:`d4_detail_seed`，6001 贷方产品 × 月；没人改过的行换成本次数）；
2. 已审批的 6001 / 6051 调整分录 → D4-2 产品行本期审计调整 / D4-3 项目行账项调整（:mod:`d4_adjustment_bringin`）；
3. D4-6 指标 / D4-7 月度 / 附注披露表试算表缓存跟随最新数（:mod:`d4_analysis_follow`，人工改过的格保留）；
   以上写入走底稿 CAS（与 D2 同一 ``_write``）；
4. 按同一口径（:mod:`d4_adjudication`）记录各值来源（:mod:`d4_value_sources`），清掉本次不再产生的旧来源。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)


async def _tb(db, project_id: uuid.UUID, year: int) -> dict[str, float | None]:
    """试算表 6001 / 6051 本期未审数（损益类 = 本期发生额）；取不到为 None。"""
    from app.models.audit_platform_models import TrialBalance

    rows = (await db.execute(sa.select(TrialBalance.standard_account_code, TrialBalance.unadjusted_amount).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.standard_account_code.in_(("6001", "6051")), TrialBalance.is_deleted.is_(False),
    ))).all()
    found = {str(code): float(value or 0) for code, value in rows}
    return {code: found.get(code) for code in ("6001", "6051")}


async def link_d4(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d1_adjustment_bringin as d1_bringin
    from app.services.formula_hub import (
        d2_value_sources, d4_adjudication, d4_analysis_follow, d4_detail_seed, d4_value_sources,
    )
    from app.services.formula_hub import checklist_value_sources
    from app.services.formula_hub import d4_adjustment_bringin as bringin
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_hub.linkage_d3 import prune_stale
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D4")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    seeded, seed_report = await d4_detail_seed.seed_detail(db, project_id, year, remarks)
    remarks.update(seeded)
    adjustment_results: list[dict[str, Any]] = []
    for prefix, spec in bringin.SPECS.items():
        try:
            async with db.begin_nested():  # 读失败不让 PG 事务 aborted；读不到就整步不做（按空列表算会把已带入的冲回）
                groups = await d1_bringin.load_approved_groups(db, project_id, year, prefix)
        except Exception as exc:  # noqa: BLE001
            logger.warning("D4 读取已审批调整（%s）失败，本次不带入: %s", prefix, exc)
            adjustment_results.append({"status": "skipped", "account": prefix,
                                       "reason": "读取已审批调整分录失败（已记日志），本次不带入"})
            continue
        detail_raw, ledger_raw, results = bringin.plan(spec, remarks, groups)
        if detail_raw is not None:
            seeded[spec.detail_item] = detail_raw
            remarks[spec.detail_item] = detail_raw
        if ledger_raw is not None:
            seeded[spec.ledger_item] = ledger_raw
            remarks[spec.ledger_item] = ledger_raw
        adjustment_results += [{**r, "account": prefix} for r in results]
    analysis, analysis_report = await d4_analysis_follow.writes(db, project_id, year, remarks)  # D4-6 / D4-7 / 披露表缓存
    seeded.update(analysis)
    remarks.update(analysis)
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded, wp_code="D4")
        if conflict:
            return {"wp_code": "D4", "status": "conflict", "reason": conflict}
    model = d4_adjudication.aggregates_from_remarks(remarks)
    if not model["hasDetail"]:
        return {"wp_code": "D4", "status": "skipped", "reason": "明细表还没有行", "written": sorted(seeded),
                **({"analysis": analysis_report} if analysis_report else {}),
                **({"detail_seed": {k: v for k, v in seed_report.items() if v}} if seed_report else {})}
    records = d4_value_sources.all_records(wp_id, remarks, await _tb(db, project_id, year), seed_report)
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by, wp_code="D4")
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in records},
                      (d4_adjudication.MAIN_ITEM, d4_adjudication.OTHER_ITEM, "D4-adj"), "D4")
    # 检查表计算过程入值来源（D4-19 折扣率 / D4-14 穿行覆盖率·异常率·抽样进度）；fail-open。
    checklist_saved = await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D4")
    gaps = [g for g in (d4_adjudication.gap_reason(model, s) for s in ("main", "other")) if g and "还没有行" not in g]
    written = sorted(seeded)
    rows_written = {d4_adjudication.MAIN_ITEM, d4_adjudication.OTHER_ITEM} & set(seeded)
    return {"wp_code": "D4", "status": "linked" if rows_written else "unchanged",
            "written": written, "sources": saved, "checklist_sources": checklist_saved,
            **({"detail_seed": {k: v for k, v in seed_report.items() if v}} if seed_report else {}),
            **({"adjustments": adjustment_results} if adjustment_results else {}),
            **({"analysis": analysis_report} if analysis_report else {}),
            **({"reason": "；".join(gaps)} if gaps else {})}
