"""D3 预收账款「底稿表间关联」处理器（spec d3-d4-formula-hub-linkage §3.2）。

D3-1 审定表在前端读时由 D3-2 明细 SUMIF 现算，没有要写回的审定行；关联这一步：

1. D3-2 跟随四表（:mod:`d3_detail_seed`，2203 客户辅助余额；没人改过的行换成本次四表数）；
2. 已审批的 2203 调整分录 → D3-2 客户行期末账项 / 重分类调整（:mod:`d3_adjustment_bringin`）；
3. D3-4 分析表「试算表总计」借 / 贷方发生额 ← 余额表叶子科目（:mod:`d3_analysis_totals`）；
   以上写入走底稿 CAS（与 D2 同一 ``_write``）；
4. 按同一模型（:mod:`d3_adjudication`）记录各值来源（:mod:`d3_value_sources`），清掉本次不再产生的旧来源。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)


async def _tb_2203(db, project_id: uuid.UUID, year: int) -> dict[str, float] | None:
    from app.models.audit_platform_models import TrialBalance

    row = (await db.execute(sa.select(TrialBalance.unadjusted_amount, TrialBalance.opening_balance).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.standard_account_code == "2203", TrialBalance.is_deleted.is_(False),
    ).limit(1))).first()
    if row is None:
        return None
    return {"unadjusted": float(row[0] or 0), "opening": float(row[1] or 0)}


async def _segments(db, project_id: uuid.UUID) -> list[tuple]:
    """项目账龄配置里 D3 的生效段（与前端 useAgingConfig 同源）；读不到用 D3 默认段。"""
    from app.services import aging_config_service as acs

    try:
        segs = await acs.get_effective_segments(project_id, "D3", db)
    except Exception:  # noqa: BLE001
        segs = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D3"]]
    return [(s.key, s.label, s.dayFrom) for s in segs]


async def prune_stale(db, project_id: Any, year: int, wp_id: Any, keep: set[str], items: tuple[str, ...],
                      wp_code: str) -> int:
    """删掉本底稿这些条目下本次不再产生的来源记录（客户改名、删行、调整撤回后旧值）；失败只记日志。"""
    from app.services.formula_hub.value_provenance import prune_wp_values, wp_value_key

    try:
        async with db.begin_nested():
            return await prune_wp_values(db, project_id, year, [wp_value_key(wp_id, item) + ":" for item in items], keep)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s 来源清理失败: %s", wp_code, exc)
        return 0


async def link_d3(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d1_adjustment_bringin as d1_bringin
    from app.services.formula_hub import checklist_value_sources, d2_value_sources
    from app.services.formula_hub import d3_adjudication, d3_analysis_totals, d3_detail_seed, d3_value_sources
    from app.services.formula_hub import d3_adjustment_bringin as bringin
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D3")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    segments = await _segments(db, project_id)
    seeded, seed_report = await d3_detail_seed.seed_detail(db, project_id, year, remarks, segments)
    remarks.update(seeded)
    adjustment_results: list[dict[str, Any]] = []
    try:
        async with db.begin_nested():  # 读失败不让 PG 事务 aborted；读不到就整步不做（按空列表算会把已带入的冲回）
            groups = await d1_bringin.load_approved_groups(db, project_id, year, bringin.GROSS_PREFIX)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D3 读取已审批调整失败，本次不带入: %s", exc)
        groups = None
        adjustment_results = [{"status": "skipped", "reason": "读取已审批调整分录失败（已记日志），本次不带入"}]
    if groups is not None:
        detail_raw, ledger_raw, adjustment_results = bringin.plan(remarks, groups, segments)
        if detail_raw is not None:
            seeded[d3_adjudication.DETAIL_ITEM] = detail_raw
        if ledger_raw is not None:
            seeded[bringin.LEDGER_ITEM] = ledger_raw
    occ = await d3_analysis_totals.occurrence(db, project_id, year)  # D3-4 试算表借 / 贷方发生额总计
    seeded.update(d3_analysis_totals.writes(remarks, occ))
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded, wp_code="D3")
        if conflict:
            return {"wp_code": "D3", "status": "conflict", "reason": conflict}
        remarks.update(seeded)
    model = d3_adjudication.totals_from_remarks(remarks, segments)
    analysis = d3_analysis_totals.records(wp_id, occ)
    if not model["hasDetail"] and not any(k.startswith("D3-adj-") and k != d3_adjudication.TB_ANCHOR for k in remarks):
        saved = await d2_value_sources.save(db, project_id, year, wp_id, analysis, triggered_by, wp_code="D3") \
            if analysis else 0
        return {"wp_code": "D3", "status": "skipped", "reason": "明细表还没有行", "written": sorted(seeded),
                "sources": saved}
    records = d3_value_sources.all_records(wp_id, remarks, await _tb_2203(db, project_id, year), segments,
                                           seed_report=seed_report) + analysis
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by, wp_code="D3")
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in records},
                      (d3_adjudication.DETAIL_ITEM, "D3-adj", *d3_analysis_totals.ITEMS), "D3")
    # 检查表计算过程入值来源（D3-3 借贷平衡 / D3-4 分拆 / D3-6 行级期末 / D3-7 凭证检查汇总；
    # 伴生模块 d3_checklist_records）；fail-open 同 D2 / D4。
    checklist_saved = await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D3")
    gap = d3_adjudication.gap_reason(model)
    written = sorted(seeded)
    return {"wp_code": "D3", "status": "linked" if d3_adjudication.DETAIL_ITEM in seeded else "unchanged",
            "written": written, "sources": saved, "checklist_sources": checklist_saved,
            **({"detail_seed": {k: v for k, v in seed_report.items() if v}} if seed_report else {}),
            **({"adjustments": adjustment_results} if adjustment_results else {}),
            **({"reason": gap} if gap else {})}
