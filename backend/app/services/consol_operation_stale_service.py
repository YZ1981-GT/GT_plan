"""合并 operation post-vector stale 精确补偿（ADR-CAFC-005）。

operation 完成后若 post-vector 与 request-vector 不一致，对本次实际写入的产物精确标记
stale，使页面、签字门和归档看到的是「结果过时」而非「正常成功」。

补偿按结果引用执行，只动本次 run 写入的行，不误伤其他运行：
  - consol_trial：本次推送范围内全部目标 is_stale=True
  - report_generation_run：本次生成的 run status='stale'
  - financial_report：仅 run_id == 本次 run_id 的行标 is_stale=True
  - consol_note_data 暂不改（附注标 stale 由既有 consol_note_stale_handler 处理）
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def compensate(
    db: AsyncSession,
    *,
    project_id: UUID,
    year: int,
    result_refs: dict[str, Any],
    changed_keys: list[str],
) -> dict[str, Any]:
    """对本次 operation 写入的产物精确标 stale；只 flush，不 commit。

    Returns 补偿摘要（放进 ``result_refs["stale_compensation"]``）。
    """
    summary: dict[str, Any] = {"changed_keys": changed_keys}

    # ── 1. consol_trial：本次推送范围内全部目标 ──
    pushed_projects = result_refs.get("pushed_projects") or []
    target_ids = [UUID(pid) for pid in pushed_projects if pid]
    if target_ids:
        from app.models.consolidation_models import ConsolTrial

        trial_result = await db.execute(
            sa.update(ConsolTrial)
            .where(
                ConsolTrial.project_id.in_(target_ids),
                ConsolTrial.year == year,
                ConsolTrial.is_deleted == sa.false(),
            )
            .values(is_stale=True)
        )
        summary["trial_stale_rows"] = trial_result.rowcount or 0
    else:
        summary["trial_stale_rows"] = 0

    # ── 2. report_generation_run → status='stale' ──
    report_run_ids_raw = result_refs.get("report_run_ids") or {}
    run_ids = [UUID(rid) for rid in report_run_ids_raw.values() if rid]
    if run_ids:
        from app.models.consol_report_run_models import ReportGenerationRun

        await db.execute(
            sa.update(ReportGenerationRun)
            .where(
                ReportGenerationRun.id.in_(run_ids),
                ReportGenerationRun.status == "succeeded",
            )
            .values(status="stale")
        )
        summary["report_runs_stale"] = len(run_ids)
    else:
        summary["report_runs_stale"] = 0

    # ── 3. financial_report：仅 run_id == 本次 run_id 才标 stale ──
    if run_ids:
        from app.models.report_models import FinancialReport

        fr_result = await db.execute(
            sa.update(FinancialReport)
            .where(
                FinancialReport.project_id.in_(target_ids) if target_ids else sa.false(),
                FinancialReport.year == year,
                FinancialReport.is_deleted == sa.false(),
                FinancialReport.run_id.in_(run_ids),
            )
            .values(is_stale=True)
        )
        summary["report_rows_stale"] = fr_result.rowcount or 0
    else:
        summary["report_rows_stale"] = 0

    await db.flush()
    logger.info(
        "stale 补偿：项目=%s 年度=%s 变化键=%s 试算=%d 报表运行=%d 报表行=%d",
        project_id, year, changed_keys,
        summary["trial_stale_rows"], summary["report_runs_stale"], summary["report_rows_stale"],
    )
    return summary
