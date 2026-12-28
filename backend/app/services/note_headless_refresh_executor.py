"""耐久离屏附注刷新 platform job executor（ADR-CAFC-006）。

TRIAL_BALANCE_UPDATED → 自动入队 → platform worker 执行 → headless Node 子进程
→ 写库（同步底稿披露、公式推送、最终附注公式刷新）→ 记结果。

设计要点：
  - 一个 running + 一个 queued 补跑（同项目年度）；worker 每次读最新数据，不保存 TB 快照。
  - 授权主体从 ``durable_task_authorization.resolve_task_actor`` 解析。
  - strict 模式：provider/push/formula 失败使任务失败（manual/locked/ownership 跳过只计数）。
  - 入队失败发 ``sync.failed``，不回退到只跑 formula_push。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import platform_job_service as jobs
from app.services.platform_job_registry import (
    ExecutorOutcome,
    ProgressReporter,
    register_executor,
)

logger = logging.getLogger(__name__)

OPERATION = "headless_note_refresh"
_MAX_RUNNING_PER_KEY = 1
_MAX_QUEUED_PER_KEY = 1


class HeadlessJobError(RuntimeError):
    retryable = False


class HeadlessJobLeaseLost(HeadlessJobError):
    """进度 fence 拒绝。"""


async def enqueue_headless_refresh(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    actor_id: UUID | None = None,
    source_event: str = "TRIAL_BALANCE_UPDATED",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """入队合并：同项目年度最多一个 running + 一个 queued 补跑。

    返回 ``{"job_id": ..., "created": bool, "reused": bool}``。
    """
    from app.services.durable_task_authorization import resolve_task_actor
    from app.services.note_headless_refresh_service import consolidated_project_reason

    skip = await consolidated_project_reason(db, project_id, year)
    if skip:
        return {"job_id": None, "created": False, "reused": False, "skipped": skip}
    if actor_id is None:
        actor_id = await resolve_task_actor(db, project_id)
    if actor_id is None:
        return {"job_id": None, "created": False, "reused": False, "error": "找不到授权主体"}

    key = idempotency_key or f"auto:{source_event}:{uuid4().hex[:12]}"
    payload = {
        "year": year,
        "source_event": source_event,
        "authorization_subject": str(actor_id),
    }
    try:
        job, created = await jobs.create_or_get_job(
            db,
            operation=OPERATION,
            project_id=project_id,
            actor_id=actor_id,
            idempotency_key=key,
            payload_ref=payload,
            max_attempts=2,
        )
        return {"job_id": str(job.id), "created": created, "reused": not created}
    except jobs.PlatformJobConflict:
        # 同键不同请求 → 换一个新键重试
        key = f"auto:{source_event}:{uuid4().hex[:12]}"
        job, created = await jobs.create_or_get_job(
            db,
            operation=OPERATION,
            project_id=project_id,
            actor_id=actor_id,
            idempotency_key=key,
            payload_ref=payload,
            max_attempts=2,
        )
        return {"job_id": str(job.id), "created": created, "reused": not created}


async def execute_headless_note_refresh(
    claim: jobs.PlatformJobClaim,
    report: ProgressReporter,
) -> ExecutorOutcome:
    """platform worker 调用的执行入口。"""
    from app.core.database import async_session
    from app.services.note_headless_refresh_service import (
        HeadlessRefreshError,
        loopback_api_base,
        run_headless_refresh,
    )

    payload = claim.payload_ref
    try:
        year = int(payload.get("year"))
    except (TypeError, ValueError) as exc:
        raise HeadlessJobError("离屏刷新任务缺少有效年度") from exc

    if not await report(0, 3, "校验授权与构建新鲜度", "authorizing"):
        raise HeadlessJobLeaseLost("租约已失效")

    # 授权主体是 claim.actor_id（入队时已解析），这里只验证权限仍有效
    async with async_session() as db:
        from app.services.durable_task_authorization import _can_edit
        from app.services.note_headless_refresh_service import consolidated_project_reason

        if not await _can_edit(db, claim.actor_id, claim.project_id):
            raise HeadlessJobError("授权主体已不具项目 edit 权限，任务失败")
        # 入队后项目改成合并口径、或旧版本入队的任务：执行时再判一次
        skip = await consolidated_project_reason(db, claim.project_id, year)
    if skip:
        return ExecutorOutcome(result_ref={"ok": True, "skipped": True, "reason": skip,
                                           "source_event": payload.get("source_event")})

    if not await report(1, 3, "启动离屏附注刷新", "refreshing"):
        raise HeadlessJobLeaseLost("租约已失效")

    try:
        from app.core.config import settings

        api_base = loopback_api_base(None, default_port=int(getattr(settings, "PORT", 9980)))
        result = await run_headless_refresh(
            project_id=claim.project_id,
            year=year,
            user_id=claim.actor_id,
            section=None,  # 全部章节
            api_base=api_base,
        )
    except HeadlessRefreshError as exc:
        raise HeadlessJobError(str(exc)) from exc

    if not await report(2, 3, "保存结果", "finalizing"):
        raise HeadlessJobLeaseLost("租约已失效")

    ok = result.get("ok", False)
    summary = {
        "ok": ok,
        "elapsed_ms": result.get("elapsed_ms"),
        "provider_count": len(result.get("outcomes") or []),
        "pending_count": len(result.get("pending") or []),
        "source_event": payload.get("source_event"),
    }
    if not ok:
        # strict 模式：非全部成功即失败
        err_msg = result.get("error") or "离屏刷新未全部成功"
        raise HeadlessJobError(f"离屏刷新 strict 失败：{err_msg}")

    return ExecutorOutcome(result_ref=summary)


register_executor(OPERATION, execute_headless_note_refresh)
