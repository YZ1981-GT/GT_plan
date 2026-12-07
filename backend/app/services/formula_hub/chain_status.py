"""链路状态（spec formula-hub-data-chain-closure R4）：四表 → 未审 → 调整 → 审定 → 报表 → 底稿 → 附注。

全部取自现有表、只读；每一环在保存点里查，单环失败只标该环 ``available=false``，不影响其他环。
"""
from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

STAGES = ("four_table", "unadjusted", "adjustment", "audited", "report", "workpaper", "note")
STAGE_LABELS = {
    "four_table": "四表", "unadjusted": "未审数", "adjustment": "调整分录", "audited": "审定数",
    "report": "报表", "workpaper": "底稿", "note": "附注",
}


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


async def _latest_value_run(db: AsyncSession, project_id: uuid.UUID, year: int, triggers: tuple[str, ...]):
    from app.models.formula_value_models import FormulaValueRun as R

    run = (await db.execute(sa.select(R).where(
        R.project_id == project_id, R.year == year, R.trigger.in_(triggers),
    ).order_by(R.started_at.desc()).limit(1))).scalar_one_or_none()
    return None if run is None else {"trigger": run.trigger, "status": run.status, "at": _iso(run.started_at)}


async def _four_table(db, pid, year) -> dict[str, Any]:
    from app.models.audit_platform_models import TbBalance
    from app.services.dataset_query import get_active_filter

    bal = TbBalance.__table__
    flt = await get_active_filter(db, bal, pid, year)
    count = (await db.execute(sa.select(sa.func.count()).select_from(bal).where(flt))).scalar_one()
    return {"count": int(count), "summary": f"余额表 {int(count)} 行（当前生效数据集）"}


async def _unadjusted(db, pid, year) -> dict[str, Any]:
    from app.models.audit_platform_models import TrialBalance as T

    count = (await db.execute(sa.select(sa.func.count()).where(
        T.project_id == pid, T.year == year, T.is_deleted == sa.false()))).scalar_one()
    return {"count": int(count), "summary": f"试算表 {int(count)} 个科目",
            "last_run": await _latest_value_run(db, pid, year, ("recalc_unadjusted",))}


async def _adjustment(db, pid, year) -> dict[str, Any]:
    from app.models.audit_platform_models import Adjustment as A

    rows = (await db.execute(sa.select(A.review_status, sa.func.count(sa.distinct(A.entry_group_id))).where(
        A.project_id == pid, A.year == year, A.is_deleted == sa.false(),
    ).group_by(A.review_status))).all()
    by = {getattr(s, "value", str(s)): int(n) for s, n in rows}
    pending = by.get("pending_review", 0) + by.get("draft", 0)
    return {"count": by.get("approved", 0), "pending": pending,
            "summary": f"已审批 {by.get('approved', 0)} 组，待审批 / 草稿 {pending} 组（只有已审批的计入试算表）",
            "last_run": await _latest_value_run(db, pid, year, ("recalc_adjustments",))}


async def _audited(db, pid, year) -> dict[str, Any]:
    from app.models.audit_platform_models import TrialBalance as T

    published = (await db.execute(sa.select(sa.func.count()).where(
        T.project_id == pid, T.year == year, T.is_deleted == sa.false(), T.wp_published_at.isnot(None)))).scalar_one()
    return {"count": int(published), "summary": f"{int(published)} 个科目由底稿发布了审定数",
            "last_run": await _latest_value_run(db, pid, year, ("recalc_audited", "publish_to_tb", "audited_table_runtime"))}


async def _report(db, pid, year) -> dict[str, Any]:
    from app.models.report_models import FinancialReport as F, ReportGenerationRun as R
    from app.services.report_freshness import stale_clause
    from app.services.report_provenance import run_display_status

    # 过期口径与其他汇总读者一致（is_stale 或计算版本不是当前版本）
    total, stale = (await db.execute(sa.select(
        sa.func.count(), sa.func.count().filter(stale_clause()),
    ).where(F.project_id == pid, F.year == year, F.is_deleted == sa.false()))).one()
    run = (await db.execute(sa.select(R).where(R.project_id == pid, R.year == year, R.operation_id.is_(None))
                            .order_by(R.started_at.desc()).limit(1))).scalar_one_or_none()
    return {"count": int(total), "stale": int(stale), "summary": f"报表 {int(total)} 行，过期 {int(stale)} 行",
            "last_run": None if run is None else {"trigger": run.trigger, "status": run_display_status(run),
                                                  "at": _iso(run.started_at)}}


async def _workpaper(db, pid, year) -> dict[str, Any]:
    from app.models.formula_push_models import FormulaPushRun as R, FormulaPushState as S
    from app.models.workpaper_models import WorkingPaper as W

    total, stale = (await db.execute(sa.select(
        sa.func.count(), sa.func.count().filter(W.prefill_stale.is_(True)),
    ).where(W.project_id == pid, W.is_deleted == sa.false()))).one()
    pending = (await db.execute(sa.select(sa.func.count()).where(
        S.project_id == pid, S.year == year, S.state == "pending_confirm"))).scalar_one()
    run = (await db.execute(sa.select(R).where(R.project_id == pid, R.year == year)
                            .order_by(R.started_at.desc()).limit(1))).scalar_one_or_none()
    return {"count": int(total), "stale": int(stale), "pending": int(pending),
            "summary": f"底稿 {int(total)} 份，待重新取数 {int(stale)} 份，推送待确认 {int(pending)} 项",
            "last_run": None if run is None else {"trigger": run.trigger_source, "status": run.status,
                                                  "at": _iso(run.started_at)}}


async def _note(db, pid, year) -> dict[str, Any]:
    from app.models.note_formula_models import NoteFormulaRun as R
    from app.models.report_models import DisclosureNote as N

    total, stale = (await db.execute(sa.select(
        sa.func.count(), sa.func.count().filter(N.is_stale.is_(True)),
    ).where(N.project_id == pid, N.year == year, N.is_deleted == sa.false()))).one()
    run = (await db.execute(sa.select(R).where(R.project_id == pid, R.year == year)
                            .order_by(R.started_at.desc()).limit(1))).scalar_one_or_none()
    return {"count": int(total), "stale": int(stale), "summary": f"附注 {int(total)} 节，过期 {int(stale)} 节",
            "last_run": None if run is None else {"trigger": run.trigger, "status": run.status,
                                                  "at": _iso(run.started_at)}}


_LOADERS: dict[str, Callable[[AsyncSession, uuid.UUID, int], Awaitable[dict[str, Any]]]] = {
    "four_table": _four_table, "unadjusted": _unadjusted, "adjustment": _adjustment, "audited": _audited,
    "report": _report, "workpaper": _workpaper, "note": _note,
}


async def chain_status(db: AsyncSession, project_id: uuid.UUID, year: int) -> dict[str, Any]:
    stages: list[dict[str, Any]] = []
    for stage in STAGES:
        entry: dict[str, Any] = {"stage": stage, "label": STAGE_LABELS[stage], "available": True}
        try:
            async with db.begin_nested():
                entry.update(await _LOADERS[stage](db, project_id, year))
        except Exception as exc:  # noqa: BLE001 —— 单环失败只标该环
            entry.update(available=False, summary=f"查询失败：{type(exc).__name__}：{str(exc)[:200]}")
        stages.append(entry)
    return {"project_id": str(project_id), "year": year, "stages": stages}
