"""统一刷新任务的提交与重试（spec formula-hub-data-chain-closure R1）。

所有入口（公式管理「数据链路」、项目看板全链路、批量执行、失败重试）都经这里建同一种耐久任务
（operation ``formula_hub_refresh``），不再有第二套执行路径。只 flush 不 commit，由路由提交。
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import platform_job_service as jobs
from app.services.formula_hub.refresh import CONSOLIDATED_SKIP_CODE, resolve_steps
from app.services.formula_hub.refresh_executor import OPERATION


class RetryNotAvailable(LookupError):
    pass


async def enqueue_refresh(
    db: AsyncSession, *, project_id: uuid.UUID, year: int, actor_id: uuid.UUID, steps: Sequence[str] | None,
    runtime_scopes: Sequence[str] = (), confirm_overwrite: bool = False, idempotency_key: str | None = None,
) -> dict[str, Any]:
    """建（或按幂等键取回）刷新任务；返回 ``{job_id, status, created, steps}``。"""
    resolved = resolve_steps(steps)
    job, created = await jobs.create_or_get_job(
        db, operation=OPERATION, project_id=project_id, actor_id=actor_id,
        idempotency_key=idempotency_key or f"hub:{uuid.uuid4().hex}",
        payload_ref={"year": int(year), "steps": resolved, "runtime_scopes": list(dict.fromkeys(runtime_scopes)),
                     "confirm_overwrite": bool(confirm_overwrite)},
        progress_total=len(resolved), max_attempts=3,
    )
    return {"job_id": str(job.id), "status": job.status, "created": created, "steps": resolved}


def wake() -> None:
    try:
        from app.core.worker_wakeup import wake_worker

        wake_worker("platform_job_worker")
    except Exception:  # noqa: BLE001 —— 唤醒失败 worker 轮询也会认领
        pass


async def retry_failed_steps(
    db: AsyncSession, *, project_id: uuid.UUID, job_id: uuid.UUID, actor_id: uuid.UUID,
) -> dict[str, Any]:
    """按原任务的失败 / 因依赖跳过的步骤重建一个任务。"""
    from app.models.platform_job_models import PlatformJob

    job = (await db.execute(sa.select(PlatformJob).where(
        PlatformJob.id == job_id, PlatformJob.project_id == project_id, PlatformJob.operation == OPERATION,
    ))).scalar_one_or_none()
    if job is None:
        raise RetryNotAvailable("刷新任务不存在")
    steps = (job.result_ref or {}).get("steps") or {}
    retry = [k for k, v in steps.items() if isinstance(v, dict) and v.get("status") in ("failed", "skipped", "cancelled")
             and v.get("reason") != "未勾选公式运行时范围" and v.get("skip_code") != CONSOLIDATED_SKIP_CODE]
    if not retry and job.status == "failed":
        retry = list((job.payload_ref or {}).get("steps") or [])
    if not retry:
        raise RetryNotAvailable("该刷新任务没有失败的步骤")
    payload = job.payload_ref or {}
    return await enqueue_refresh(
        db, project_id=project_id, year=int(payload["year"]), actor_id=actor_id, steps=retry,
        runtime_scopes=payload.get("runtime_scopes") or (), confirm_overwrite=bool(payload.get("confirm_overwrite")),
        idempotency_key=f"retry:{job_id}:{uuid.uuid4().hex}",
    )
