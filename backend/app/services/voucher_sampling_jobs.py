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
from app.services.voucher_sampling_batch import target_by_item

OPERATION = 'voucher_sampling_batch'
PREVIEW = 'voucher_sampling_preview'
OPERATIONS = (OPERATION, PREVIEW)


class BatchFailed(RuntimeError):
    pass


async def latest(db: AsyncSession, pid: UUID, actor: UUID):
    return await db.scalar(sa.select(PlatformJob).where(
        PlatformJob.operation.in_(OPERATIONS), PlatformJob.project_id == pid, PlatformJob.actor_id == actor,
    ).order_by(PlatformJob.queued_at.desc(), PlatformJob.id.desc()).limit(1))


async def _scope(db: AsyncSession, pid: UUID) -> dict:
    from app.services.project_audit_phase import load_project_audit_phase

    phase = await load_project_audit_phase(db, pid)
    return {**phase.to_dict(), 'year': phase.audit_year}


async def enqueue(db: AsyncSession, pid: UUID, user: User, key: str, targets: list[dict],
                  *, previous: PlatformJob | None = None, preview: bool = False,
                  confirmed: PlatformJob | None = None, replace_item: str | None = None) -> dict:
    """``replace_item``：在 ``previous`` 预检上只重跑这一张表，其他表的结果原样带入新任务（ADR-11）。"""
    await assert_project_permission(db, user, pid, 'edit')
    scope = await _scope(db, pid)
    source = previous or confirmed
    if previous is not None:
        preview = previous.operation == PREVIEW
    if source is not None and source.payload_ref['scope'] != scope:
        raise HTTPException(409, '审计期间或阶段已变更，请重新预检')
    await jobs.acquire_admission_lock(db)
    try:
        job, created = await jobs.create_or_get_job(
            db, operation=PREVIEW if preview else OPERATION, project_id=pid, actor_id=user.id, idempotency_key=key,
            payload_ref={'targets': targets, 'scope': scope}, progress_total=len(targets),
        )
        if created:
            active = await db.scalar(sa.select(PlatformJob.id).where(
                PlatformJob.operation.in_(OPERATIONS), PlatformJob.project_id == pid,
                PlatformJob.id != job.id, PlatformJob.status.not_in(jobs.TERMINAL_STATUSES),
            ).limit(1))
            if active:
                raise jobs.PlatformJobConflict('项目已有抽凭任务运行中，请稍后再试')
            if previous is not None:
                completed = [r for r in (previous.result_ref or {}).get('rows', [])
                             if r['ok'] and r.get('item_id') != replace_item]
                if replace_item is None and len(completed) == len(targets):
                    raise jobs.PlatformJobConflict('全部抽凭表已处理，无需重试')
                job.result_ref = {'rows': completed}
                job.progress_current = len(completed)
        await db.commit()
        return jobs.job_snapshot(job)
    except jobs.PlatformJobConflict as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc


async def _actor(db, claim):
    user = await db.get(User, claim.actor_id)
    if not user or not user.is_active or user.is_deleted:
        raise BatchFailed('任务发起人已停用')
    await assert_project_permission(db, user, claim.project_id, 'edit')
    return user


async def execute_batch(claim: jobs.PlatformJobClaim, report: ProgressReporter) -> ExecutorOutcome:
    from app.routers.voucher_sampling_batch import BatchRunRequest, _process_target

    preview = claim.operation == PREVIEW
    action = '预检' if preview else '抽取'
    targets = claim.payload_ref['targets']
    async with async_session() as db:
        saved = await db.scalar(sa.select(PlatformJob.result_ref).where(PlatformJob.id == claim.job_id))
    rows = list((saved or {}).get('rows', []))
    done = {r['item_id'] for r in rows}
    for raw in targets:
        body = BatchRunRequest(**raw)
        if body.item_id in done:
            continue
        spec = target_by_item(body.item_id)
        if not spec or (not preview and body.write_mode == 'replace' and body.expected_replaced is None):
            raise BatchFailed('抽凭配置已失效，请重新预检')
        if not await report(len(rows), len(targets), f'正在{action} {spec.wp_code} {spec.sheet_name}',
                            'preview' if preview else 'sampling'):
            raise BatchFailed('任务已取消或租约已失效')
        async with async_session() as db:
            user = await _actor(db, claim)
            if await _scope(db, claim.project_id) != claim.payload_ref['scope']:
                raise BatchFailed('审计期间或阶段已变更，请重新预检')
            try:
                if preview:
                    from app.routers.voucher_sampling_batch import preview_batch_target

                    result = await preview_batch_target(claim.project_id, body, db, user)
                    result = {**result, 'write_mode': body.write_mode, 'sampling_method': body.sampling_method,
                              'sample_size': body.sample_size, 'final_population_mode': body.final_population_mode}
                else:
                    result = await _process_target(claim.project_id, body, db, user, preview=False)
                if await _scope(db, claim.project_id) != claim.payload_ref['scope']:
                    raise HTTPException(409, '审计期间或阶段已变更，请重新预检')
            except HTTPException as exc:
                await db.rollback()
                detail = exc.detail.get('message') if isinstance(exc.detail, dict) else exc.detail
                result = {'ok': False, 'message': str(detail or '抽凭失败')[:300]}
            except Exception:
                await db.rollback()
                result = {'ok': False, 'message': '抽凭失败，当前表已回滚，请核查后重试'}
            rows.append({**result, 'item_id': body.item_id, 'wp_code': spec.wp_code, 'sheet_name': spec.sheet_name})
            if not await jobs.update_progress(db, claim, current=len(rows), total=len(targets),
                                              message=f'已处理 {len(rows)}/{len(targets)} 张表'):
                await db.rollback()
                return ExecutorOutcome()
            await db.execute(sa.update(PlatformJob).where(PlatformJob.id == claim.job_id).values(result_ref={'rows': rows}))
            await db.commit()
    failed = sum(not r['ok'] for r in rows)
    if failed:
        raise BatchFailed(f'{failed} 张抽凭表失败，已完成表保留')
    return ExecutorOutcome(result_ref={'rows': rows})


register_executor(OPERATION, execute_batch)
register_executor(PREVIEW, execute_batch)
