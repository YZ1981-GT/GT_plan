"""D5 / D6 / D7 关联处理器共用的小件：试算表行、项目账龄段、已审批调整读取（D2 / D3 同款写法）。"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)

FAILED = [{"status": "skipped", "reason": "读取已审批调整分录失败（已记日志），本次不带入"}]


async def tb_amounts(db, project_id: uuid.UUID, year: int, codes: tuple[str, ...]) -> dict[str, float] | None:
    """试算表这些标准科目的 ``{unadjusted, opening, audited}`` 之和；一个都没有返回 None。"""
    from app.models.audit_platform_models import TrialBalance

    rows = (await db.execute(sa.select(TrialBalance.unadjusted_amount, TrialBalance.opening_balance,
                                       TrialBalance.audited_amount).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.standard_account_code.in_(codes), TrialBalance.is_deleted.is_(False),
    ))).all()
    if not rows:
        return None
    return {"unadjusted": float(sum(r[0] or 0 for r in rows)), "opening": float(sum(r[1] or 0 for r in rows)),
            "audited": float(sum(r[2] or 0 for r in rows))}


async def segments(db, project_id: uuid.UUID, subject: str) -> list[tuple]:
    """项目账龄配置里该科目的生效段（与前端 useAgingConfig 同源）；读不到用该科目默认段。"""
    from app.services import aging_config_service as acs

    try:
        segs = await acs.get_effective_segments(project_id, subject, db)
    except Exception:  # noqa: BLE001
        segs = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS.get(subject, acs.AgingPreset.FIVE_YEAR)]
    return [(s.key, s.label, s.dayFrom) for s in segs]


async def approved_groups(db, project_id: uuid.UUID, year: int, prefix: str, wp_code: str) -> list[dict[str, Any]] | None:
    """已审批调整分录组；读失败返回 None（不让 PG 事务 aborted；读不到就整步不做，按空列表算会把已带入的冲回）。"""
    from app.services.formula_hub import d1_adjustment_bringin as loader

    try:
        async with db.begin_nested():
            return await loader.load_approved_groups(db, project_id, year, prefix)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s 读取已审批调整（%s）失败，本次不带入: %s", wp_code, prefix, exc)
        return None


def result(wp_code: str, status: str, seeded: dict[str, str], saved: int, *, seed_report=None, adjustments=None,
           gap: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"wp_code": wp_code, "status": status, "written": sorted(seeded), "sources": saved,
            **({"detail_seed": {k: v for k, v in seed_report.items() if v}} if seed_report else {}),
            **({"adjustments": adjustments} if adjustments else {}),
            **({"reason": gap} if gap else {}), **extra}
