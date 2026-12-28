"""统一刷新的耐久任务 executor（operation ``formula_hub_refresh``）。

执行时重验本项目 edit 权限；持项目刷新锁；逐步上报进度；步骤结果写进 ``result_ref``。
"""
from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from app.services import platform_job_service as jobs
from app.services.platform_job_registry import ExecutorOutcome, ProgressReporter, register_executor

OPERATION = "formula_hub_refresh"


class FormulaHubRefreshError(RuntimeError):
    retryable = False


class FormulaHubRefreshBusyError(RuntimeError):
    """项目刷新锁 / 公式推送锁忙 ⇒ 可重试（不是终态失败）。

    🔴 默认 ``retryable = False`` 会让「稍后再试就好」的忙被判成终态失败，
    耐久任务把 attempt 用尽、用户看到「worker 租约过期且重试次数已耗尽」这种
    误导性文案（2026-12-12 实测 job 2e490fac：卡满 300s 租约后被判死）。
    类型上与 ``refresh.RefreshBusy`` 解耦，避免 executor 模块级导入 refresh 造成循环。
    """

    retryable = True


async def execute_formula_hub_refresh(claim: jobs.PlatformJobClaim, report: ProgressReporter) -> ExecutorOutcome:
    from app.core.database import async_session
    from app.deps import assert_project_permission
    from app.models.core import Project, User
    from app.services.formula_hub.refresh import RefreshBusy, project_refresh_lock, resolve_steps, run_refresh

    payload: dict[str, Any] = claim.payload_ref
    try:
        year = int(payload.get("year"))
    except (TypeError, ValueError) as exc:
        raise FormulaHubRefreshError("刷新任务缺少有效年度") from exc
    steps = resolve_steps(payload.get("steps"))
    async with async_session() as db:
        user = (await db.execute(sa.select(User).where(User.id == claim.actor_id))).scalar_one_or_none()
        if user is None:
            raise FormulaHubRefreshError("刷新任务发起人已不存在")
        await assert_project_permission(db, user, claim.project_id, "edit")
        # 合并项目跳过只适用于单体的步骤（refresh.CONSOLIDATED_SKIP_REASONS）；读库失败照常抛，不当单体放行
        report_scope = (await db.execute(
            sa.select(Project.report_scope).where(Project.id == claim.project_id)
        )).scalar_one_or_none()

    async def progress(current: int, total: int, message: str, stage: str) -> bool:
        return await report(current, total, message, stage)

    try:
        async with project_refresh_lock(claim.project_id, year):
            result = await run_refresh(
                project_id=claim.project_id, year=year, actor_id=claim.actor_id, steps=steps,
                runtime_scopes=payload.get("runtime_scopes") or (),
                confirm_overwrite=bool(payload.get("confirm_overwrite")),
                idempotency_key=f"hub:{claim.job_id}", progress=progress,
                report_scope=report_scope if isinstance(report_scope, str) else None,
            )
    except RefreshBusy as exc:
        raise FormulaHubRefreshBusyError(str(exc)) from exc
    status = result["status"]
    if status != "completed":
        message = "刷新部分完成，请查看失败步骤" if status == "partially_failed" else "刷新失败，请查看步骤回执"
        await report(len(steps), len(steps), message, "finished")
        return ExecutorOutcome(result_ref=result, error_code=f"formula_refresh_{status}", error_message=message)
    await report(len(steps), len(steps), "刷新完成", "finished")
    return ExecutorOutcome(result_ref=result)


register_executor(OPERATION, execute_formula_hub_refresh)
