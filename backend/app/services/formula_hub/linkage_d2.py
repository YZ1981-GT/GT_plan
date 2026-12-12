"""D2 应收账款「底稿表间关联」处理器（spec formula-hub-data-chain-closure §8.8）。

D2-1 审定表在前端读时由 D2-2 明细 SUMIF 现算，没有要写回的审定行；关联这一步只按同一模型
（:mod:`d2_adjudication`）记录各值来源，让公式管理能从附注一路追到 D2-2 明细与试算表。不写底稿 ⇒ 状态恒为
``unchanged`` / ``skipped``，不触发附注刷新。
"""
from __future__ import annotations

import uuid
from typing import Any

import logging

import sqlalchemy as sa

logger = logging.getLogger(__name__)


async def _tb_1122(db, project_id: uuid.UUID, year: int) -> dict[str, float] | None:
    from app.models.audit_platform_models import TrialBalance

    row = (await db.execute(sa.select(TrialBalance.unadjusted_amount, TrialBalance.opening_balance).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.standard_account_code == "1122", TrialBalance.is_deleted.is_(False),
    ).limit(1))).first()
    if row is None:
        return None
    return {"unadjusted": float(row[0] or 0), "opening": float(row[1] or 0)}


async def _segments(db, project_id: uuid.UUID) -> list[tuple[str, str]]:
    """项目账龄配置里 D2 的生效段（与前端 useAgingConfig 同源）；读不到用 D2 默认 5 年段。"""
    from app.services import aging_config_service as acs

    try:
        segs = await acs.get_effective_segments(project_id, "D2", db)
    except Exception:  # noqa: BLE001
        segs = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D2"]]
    return [(s.key, s.label, s.dayFrom) for s in segs]


async def _variant(db, project_id: uuid.UUID) -> str:
    """附注口径：项目模板 ``soe`` → 八、5、``listed`` → 五、5（与离屏同步同一判定）。"""
    from app.models.core import Project

    value = (await db.execute(sa.select(Project.template_type).where(Project.id == project_id))).scalar_one_or_none()
    return str(getattr(value, "value", value) or "")


async def link_d2(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    from app.services.formula_hub import d2_adjudication, d2_note_sync_sources, d2_value_sources
    from app.services.formula_hub import checklist_value_sources
    from app.services.formula_push.engine import _read_entries

    from app.services.formula_hub import d1_adjustment_bringin as d1_bringin
    from app.services.formula_hub import d2_adjustment_bringin as bringin
    from app.services.formula_hub import d2_detail_seed
    from app.services.formula_hub import d2_provision_bringin as provision

    snapshot = await _read_entries(db, wp_id, "D2")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    segments = await _segments(db, project_id)
    # D2-2 跟随四表（新增客户 / 没人改过的行换成本次四表数），写入走底稿 CAS
    seeded, seed_report = await d2_detail_seed.seed_detail(db, project_id, year, remarks, segments)
    remarks.update(seeded)
    # 已审批的 1122 调整分录 → D2-2 客户行 AJE / RJE（分配无歧义的部分；台账防重复带入）
    async def approved(prefix: str):
        try:
            async with db.begin_nested():  # 读失败不让 PG 事务 aborted；读不到就整步不做（按空列表算会把已带入的冲回）
                return await d1_bringin.load_approved_groups(db, project_id, year, prefix)
        except Exception as exc:  # noqa: BLE001
            logger.warning("D2 读取已审批调整（%s）失败，本次不带入: %s", prefix, exc)
            return None

    failed = [{"status": "skipped", "reason": "读取已审批调整分录失败（已记日志），本次不带入"}]
    groups = await approved(bringin.GROSS_PREFIX)
    detail_raw, ledger_raw, adjustment_results = (
        bringin.plan(remarks, groups, segments) if groups is not None else (None, None, failed))
    if detail_raw is not None:
        seeded[d2_adjudication.DETAIL_ITEM] = detail_raw
    if ledger_raw is not None:
        seeded[bringin.LEDGER_ITEM] = ledger_raw
    # 坏账准备-应收账款（1231-02）调整 → D2-3（只按分录行的明细维度定目标，不猜）
    provision_groups = await approved(provision.PROVISION_PREFIX)
    provision_writes, provision_results = (
        provision.plan(remarks, provision_groups, segments) if provision_groups is not None else ({}, failed))
    seeded.update(provision_writes)
    if seeded:
        conflict = await _write(db, project_id, year, wp_id, snapshot, seeded)
        if conflict:
            return {"wp_code": "D2", "status": "conflict", "reason": conflict}
        remarks.update(seeded)
    model = d2_adjudication.totals_from_remarks(remarks)
    if not model["hasDetail"] and not model["provision"]["hasRows"] and not any(
            k.startswith("D2-adj-") and k != d2_adjudication.TB_AMOUNT_ITEM for k in remarks):
        return {"wp_code": "D2", "status": "skipped", "reason": "明细表还没有行"}
    records = d2_value_sources.all_records(wp_id, remarks, await _tb_1122(db, project_id, year), segments,
                                           seed_report=seed_report)
    records += d2_note_sync_sources.movement_records(wp_id, remarks)
    records += d2_note_sync_sources.note_sync_records(wp_id, await _variant(db, project_id), remarks, segments)
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by)
    await d2_note_sync_sources.prune_stale(db, project_id, year, wp_id, {r[0] for r in records})
    # 检查表计算过程入值来源（D2-9 ECL / D2-10 迁徙 / D2-12 质押与保理 / D2-7 抽凭统计）；
    # 失败只记日志、不影响上面的关联写入（fail-open 同 D1/D5/D6）。
    checklist_saved = await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, remarks, triggered_by, "D2")
    gap = d2_adjudication.gap_reason(model)
    written = sorted(seeded)
    rows_written = {d2_adjudication.DETAIL_ITEM, *provision.ITEMS.values()} & set(seeded)
    return {"wp_code": "D2", "status": "linked" if rows_written else "unchanged",
            "written": written, "sources": saved, "checklist_sources": checklist_saved,
            **({"detail_seed": {k: v for k, v in seed_report.items() if v}} if seed_report else {}),
            **({"adjustments": adjustment_results} if adjustment_results else {}),
            **({"provision_adjustments": provision_results} if provision_results else {}),
            **({"reason": gap} if gap else {})}


async def _write(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, snapshot: dict, writes: dict[str, str], *,
                 wp_code: str = "D2") -> str | None:
    """底稿 CAS 写入（版本取读入时的快照）；有人刚改过 ⇒ 回滚本次写入、返回原因。"""
    from app.services.formula_runtime.adapters.workpaper import (
        RAW_CELL, VersionConflict, WorkpaperMutationAdapter, _version_from_timestamp,
    )
    from app.services.formula_runtime.contracts import CanonicalFormulaTarget, FormulaMutation

    mutations = []
    for item, after in writes.items():
        before, version = snapshot.get(item, (None, None))
        mutations.append(FormulaMutation(
            target=CanonicalFormulaTarget(
                domain="workpaper", project_id=project_id, year=year, addr_id=f"{wp_code}/*/{item}", wp_id=wp_id,
                locator={"wp_id": str(wp_id), "item": item, "cell": RAW_CELL, "storage_field": "remark"}),
            before_value=before, after_value=after, expected_version=version or _version_from_timestamp(None)))
    savepoint = await db.begin_nested()
    try:
        await WorkpaperMutationAdapter(db).apply_many(mutations)
    except VersionConflict as exc:
        await savepoint.rollback()
        return f"条目 {exc.target.locator.get('item')} 刚被其他人修改，下次刷新再关联"
    except BaseException:
        await savepoint.rollback()
        raise
    await savepoint.commit()
    return None
