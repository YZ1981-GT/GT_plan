"""D2 应收账款「底稿表间关联」处理器（spec formula-hub-data-chain-closure §8.8）。

D2-1 审定表在前端读时由 D2-2 明细 SUMIF 现算，没有要写回的审定行；关联这一步只按同一模型
（:mod:`d2_adjudication`）记录各值来源，让公式管理能从附注一路追到 D2-2 明细与试算表。不写底稿 ⇒ 状态恒为
``unchanged`` / ``skipped``，不触发附注刷新。
"""
from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa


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
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D2")
    remarks = {item: value for item, (value, _version) in snapshot.items()}
    model = d2_adjudication.totals_from_remarks(remarks)
    if not model["hasDetail"] and not model["provision"]["hasRows"] and not any(
            k.startswith("D2-adj-") and k != d2_adjudication.TB_AMOUNT_ITEM for k in remarks):
        return {"wp_code": "D2", "status": "skipped", "reason": "明细表还没有行"}
    segments = await _segments(db, project_id)
    records = d2_value_sources.all_records(wp_id, remarks, await _tb_1122(db, project_id, year), segments)
    records += d2_note_sync_sources.movement_records(wp_id, remarks)
    records += d2_note_sync_sources.note_sync_records(wp_id, await _variant(db, project_id), remarks, segments)
    saved = await d2_value_sources.save(db, project_id, year, wp_id, records, triggered_by)
    await d2_note_sync_sources.prune_stale(db, project_id, year, wp_id, {r[0] for r in records})
    gap = d2_adjudication.gap_reason(model)
    return {"wp_code": "D2", "status": "unchanged", "written": [], "sources": saved,
            **({"reason": gap} if gap else {})}
