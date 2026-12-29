"""合并 operation post-vector stale 精确补偿（ADR-CAFC-005）。

operation 完成后若 post-vector 与 request-vector 不一致，对本次实际写入的产物精确标记
stale，使页面、签字门和归档看到的是「结果过时」而非「正常成功」。

补偿按结果引用执行，只动本次 run 写入的行，不误伤其他运行：
  - consol_trial：仅完整推送（实际执行了 notes 以外步骤）才对本次推送范围内全部目标
    is_stale=True；仅附注刷新不改试算金额，跳过（误标曾致合并试算 216 行假 stale）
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

    # ── 1. consol_trial：仅完整推送才对本次推送范围内全部目标标 stale ──
    # 仅附注刷新不改试算金额；若只看 pushed_projects 非空就把整个试算标过期，
    # 一次附注级重推会让金额未变的合并试算整体假 stale（2026-12-23 真实集团 216 行）。
    # 判据取本次实际执行的步骤（runner 记入 refs["push_steps"]）：只有附注步骤 ⇒
    # 跳过试算补偿；无步骤信息保守按完整处理。
    executed_steps = {
        str(item.get("step") or "")
        for item in (result_refs.get("push_steps") or [])
        if isinstance(item, dict)
    }
    notes_only = bool(executed_steps) and executed_steps <= {"notes"}
    pushed_projects = result_refs.get("pushed_projects") or []
    target_ids = [UUID(pid) for pid in pushed_projects if pid]
    if target_ids and notes_only:
        summary["trial_stale_skipped_notes_only"] = True
        target_ids = []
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
    # 中间层节点运行与根运行同一次物化，输入变了一起过期（spec consol-five-feature-closure R2.6）
    for per_project in (result_refs.get("node_report_run_ids") or {}).values():
        if isinstance(per_project, dict):
            run_ids.extend(UUID(rid) for rid in per_project.values() if rid)
    if run_ids:
        from app.models.report_models import ReportGenerationRun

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
    # 注意：notes_only 跳过试算时 target_ids 已清空，此处用原始 pushed_projects 判定，
    # 避免报表行漏标——但本次 run 若只跑了附注，report 步骤必然未执行（附注在报表之后），
    # run_ids 为空 ⇒ 本段整体不触发，语义天然正确。
    if run_ids and pushed_projects:
        from app.models.report_models import FinancialReport

        original_target_ids = [UUID(pid) for pid in pushed_projects if pid]
        fr_result = await db.execute(
            sa.update(FinancialReport)
            .where(
                FinancialReport.project_id.in_(original_target_ids),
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