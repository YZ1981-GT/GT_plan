"""抽凭台账批量识别：平台耐久任务。

关掉页面不会停。并发默认 2（本机模型同时只跑两路）。一张失败不影响其他张。
取消发生在下一波开始前。重试只带上已成功的凭证，没完成的再跑。
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.deps import assert_project_permission
from app.models.core import User
from app.models.platform_job_models import PlatformJob
from app.services import platform_job_service as jobs
from app.services.platform_job_registry import ExecutorOutcome, ProgressReporter, register_executor

OPERATION = "voucher_evidence_recognize"
CONCURRENCY = 2
_MAX_CONCURRENCY = 4

Recognize = Callable[[str], Awaitable[dict[str, Any]]]
Checkpoint = Callable[[list[dict[str, Any]]], Awaitable[bool]]


class RecognizeFailed(RuntimeError):
    pass


def pending_keys(keys: list[str], rows: list[dict[str, Any]]) -> list[str]:
    done = {str(row.get("voucher_key")) for row in rows if row.get("ok")}
    return [key for key in keys if key not in done]


def next_wave(pending: list[str], concurrency: int = CONCURRENCY) -> tuple[list[str], list[str]]:
    size = min(_MAX_CONCURRENCY, max(1, concurrency))
    return pending[:size], pending[size:]


def carried_rows(keys: list[str], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """重试只保留成功行。全部成功则不能再重试。"""
    ok = [row for row in rows if row.get("ok") and str(row.get("voucher_key")) in set(keys)]
    if keys and len(ok) == len(keys):
        raise jobs.PlatformJobConflict("全部凭证已识别，无需重试")
    return ok


async def run_waves(
    keys: list[str],
    rows: list[dict[str, Any]],
    *,
    recognize: Recognize,
    report: ProgressReporter,
    concurrency: int = CONCURRENCY,
    checkpoint: Checkpoint | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """返回 (结果行, 是否在下一波之前取消)。已成功的行不重跑。"""
    pending = pending_keys(keys, rows)
    out = [row for row in rows if row.get("ok")]
    total = len(keys)
    while pending:
        done = sum(row.get("ok") for row in out)
        if not await report(done, total, f"正在识别，剩余 {len(pending)} 张", "recognize"):
            return out, True
        wave, pending = next_wave(pending, concurrency)
        results = await asyncio.gather(*(recognize(key) for key in wave), return_exceptions=True)
        for key, result in zip(wave, results):
            if isinstance(result, Exception):
                out.append({"ok": False, "voucher_key": key, "message": "识别失败"})
            else:
                out.append(result)
        if checkpoint is not None and not await checkpoint(out):
            return out, True
    return out, False


async def enqueue(
    db: AsyncSession, pid: UUID, user: User, key: str, voucher_keys: list[str],
    *, previous: PlatformJob | None = None,
) -> dict[str, Any]:
    await assert_project_permission(db, user, pid, "edit")
    keys = list(dict.fromkeys(voucher_keys))
    if not keys:
        raise HTTPException(400, "没有要识别的凭证")
    await jobs.acquire_admission_lock(db)
    try:
        job, created = await jobs.create_or_get_job(
            db, operation=OPERATION, project_id=pid, actor_id=user.id, idempotency_key=key,
            payload_ref={"voucher_keys": keys}, progress_total=len(keys),
        )
        if created:
            active = await db.scalar(sa.select(PlatformJob.id).where(
                PlatformJob.operation == OPERATION, PlatformJob.project_id == pid,
                PlatformJob.id != job.id, PlatformJob.status.not_in(jobs.TERMINAL_STATUSES),
            ).limit(1))
            if active:
                raise jobs.PlatformJobConflict("项目已有凭证识别任务运行中，请稍后再试")
            if previous is not None:
                kept = carried_rows(keys, list((previous.result_ref or {}).get("rows") or []))
                job.result_ref = {"rows": kept}
                job.progress_current = len(kept)
        await db.commit()
        return jobs.job_snapshot(job)
    except jobs.PlatformJobConflict as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc


async def _actor(db: AsyncSession, claim: jobs.PlatformJobClaim) -> User:
    user = await db.get(User, claim.actor_id)
    if not user or not user.is_active or user.is_deleted:
        raise RecognizeFailed("任务发起人已停用")
    await assert_project_permission(db, user, claim.project_id, "edit")
    return user


async def _recognize_one(claim: jobs.PlatformJobClaim, voucher_key: str) -> dict[str, Any]:
    from app.services.voucher_sampling_ledger_evidence import recognize_voucher

    async with async_session() as db:
        try:
            user = await _actor(db, claim)
            result = await recognize_voucher(db, claim.project_id, user, voucher_key=voucher_key)
        except HTTPException as exc:
            await db.rollback()
            detail = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
            return {"ok": False, "voucher_key": voucher_key, "message": str(detail or "识别失败")[:300]}
        except Exception:
            await db.rollback()
            return {"ok": False, "voucher_key": voucher_key, "message": "识别失败"}
    return {
        "ok": True, "voucher_key": voucher_key,
        "label": result.get("label") or "", "message": result.get("message") or "",
    }


async def execute(claim: jobs.PlatformJobClaim, report: ProgressReporter) -> ExecutorOutcome:
    keys = [str(key) for key in claim.payload_ref.get("voucher_keys") or []]

    async with async_session() as db:
        saved = await db.scalar(sa.select(PlatformJob.result_ref).where(PlatformJob.id == claim.job_id))
    rows = list((saved or {}).get("rows") or [])

    async def checkpoint(current: list[dict[str, Any]]) -> bool:
        async with async_session() as db:
            await db.execute(sa.update(PlatformJob).where(PlatformJob.id == claim.job_id).values(
                result_ref={"rows": current},
            ))
            await db.commit()
        return True

    final, cancelled = await run_waves(
        keys, rows, recognize=lambda key: _recognize_one(claim, key), report=report, checkpoint=checkpoint,
    )
    if cancelled:
        return ExecutorOutcome(result_ref={"rows": final})
    failed = sum(not row.get("ok") for row in final)
    if failed:
        raise RecognizeFailed(f"{failed} 张凭证识别失败，已完成的保留")
    return ExecutorOutcome(result_ref={"rows": final})


register_executor(OPERATION, execute)
