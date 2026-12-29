from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import HTTPException

from app.models.platform_job_models import PlatformJob
from app.routers import platform_jobs, voucher_sampling_batch as batch
from app.services import platform_job_service as jobs, voucher_sampling_jobs as sampling
from tests.test_platform_jobs_router import factory as sqlite_factory

pytestmark = pytest.mark.asyncio
ITEMS = ['D2-vc-current-rows', 'D2-vc-post-rows']


@pytest_asyncio.fixture(params=['sqlite', pytest.param('postgresql', marks=pytest.mark.pg_only)])
async def factory(request, sqlite_factory):
    if request.param == 'sqlite':
        yield sqlite_factory
        return

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import settings

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            async with conn.begin() as transaction:
                await conn.execute(sa.text("SET LOCAL lock_timeout = '2s'"))
                await conn.execute(sa.text('SET LOCAL search_path TO pg_temp'))
                for name in ('platform_jobs', 'platform_job_attempts'):
                    await conn.execute(sa.text(f'CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)'))
                yield async_sessionmaker(conn, expire_on_commit=False, join_transaction_mode='create_savepoint')
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.mark.pg_only
@pytest.mark.parametrize('factory', ['postgresql'], indirect=True)
async def test_target_list_batches_interim_reads_per_project(factory, monkeypatch):
    pid, first, second, empty = (uuid4() for _ in range(4))
    monkeypatch.setattr(batch, 'assert_project_permission', AsyncMock())
    async with factory() as db:
        for sql in [
            'CREATE TEMP TABLE projects (id uuid, audit_year int, audit_period_start date, audit_period_end date, '
            'interim_cutoff_date date, current_audit_phase text, is_deleted boolean)',
            'CREATE TEMP TABLE working_paper (id uuid, project_id uuid, wp_index_id uuid, is_deleted boolean, updated_at timestamp)',
            'CREATE TEMP TABLE wp_index (id uuid, wp_code text, wp_name text)',
            'CREATE TEMP TABLE workpaper_extraction_log (project_id uuid, workpaper_id uuid, extraction_type text, '
            'extraction_criteria jsonb, filled_count int, is_undone boolean, created_at timestamp)',
            'CREATE TEMP TABLE sampled_vouchers (project_id uuid, working_paper_id uuid, batch_id uuid, phase text, is_deleted boolean)',
            "INSERT INTO projects VALUES (:pid, 2025, NULL, NULL, NULL, 'final', false)",
            "INSERT INTO workpaper_extraction_log VALUES (:pid, :first, 'voucher_sampling', "
            "jsonb_build_object('phase','preliminary','filters',jsonb_build_object('period_range',jsonb_build_array(6))), 3, false, now()), "
            "(:pid, :empty, 'voucher_sampling', jsonb_build_object('phase','preliminary'), 1, true, now()), "
            "(:other, :empty, 'voucher_sampling', jsonb_build_object('phase','preliminary'), 1, false, now())",
            "INSERT INTO sampled_vouchers VALUES (:pid, :second, NULL, 'preliminary', false), "
            "(:pid, :empty, NULL, 'preliminary', true), (:pid, :empty, NULL, 'final', false)",
        ]:
            await db.execute(sa.text(sql), dict(pid=pid, first=first, second=second, empty=empty, other=uuid4()))
        for wp, code in [(first, 'D2'), (second, 'E1'), (empty, 'K1')]:
            await db.execute(sa.text('INSERT INTO wp_index VALUES (:wp, :code, :code)'), dict(wp=wp, code=code))
            await db.execute(sa.text('INSERT INTO working_paper VALUES (:wp, :pid, :wp, false, now())'), dict(wp=wp, pid=pid))
        execute = AsyncMock(wraps=db.execute)
        monkeypatch.setattr(db, 'execute', execute)
        result = await batch.list_batch_targets(pid, db, SimpleNamespace(id=uuid4()))
        assert {r['wp_code']: r['requires_final_population_mode'] for r in result['targets']} == {
            'D2': True, 'E1': True, 'K1': False}
        assert result['population_mode']['workpaper_count'] == 2
        queries = [str(call.args[0]).lower() for call in execute.await_args_list]
        # 按项目各查一次；日志另有一次是上次参数（spec voucher-sampling-subject-rules ADR-5），同样按项目一次
        for table, count in [('projects', 1), ('workpaper_extraction_log', 2), ('sampled_vouchers', 1)]:
            assert sum(f'from {table}' in query for query in queries) == count
        execute.reset_mock()
        scope = await sampling._scope(db, pid)
        assert scope['year'] == 2025 and scope['audit_period_end'] == '2025-12-31'
        assert execute.await_count == 1
        assert not result['population_mode']['remaining_available']
        await db.execute(sa.text('UPDATE sampled_vouchers SET is_deleted = true WHERE working_paper_id = :wp'), {'wp': second})
        refreshed = await batch.list_batch_targets(pid, db, SimpleNamespace(id=uuid4()))
        assert refreshed['population_mode']['workpaper_count'] == 1
        assert refreshed['population_mode']['remaining_available']


async def setup_job(factory, monkeypatch, *, preview=False):
    monkeypatch.setattr(sampling, 'async_session', factory)
    monkeypatch.setattr(sampling, '_scope', AsyncMock(return_value={'phase': 'preliminary'}), raising=False)
    monkeypatch.setattr(sampling, 'assert_project_permission', AsyncMock())
    monkeypatch.setattr(batch, 'assert_project_permission', AsyncMock())
    user = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(sampling, '_actor', AsyncMock(return_value=user))
    pid = uuid4()
    body = batch.BatchJobRequest(operation_id=uuid4(), preview=preview, targets=[
        batch.BatchRunRequest(item_id=i, wp_id=uuid4(), random_seed=n) for n, i in enumerate(ITEMS)
    ])
    async with factory() as db:
        await db.execute(sa.text('CREATE TEMP TABLE samples (item TEXT NOT NULL)'))
        first = await batch.submit_batch(pid, body, db, user)
        assert (await batch.submit_batch(pid, body, db, user))['job_id'] == first['job_id']
        claim = await jobs.claim_next(db, worker_id='test')
        await db.commit()
    return user, claim


async def test_preview_isolated_and_confirmed_once(factory, monkeypatch):
    user, old = await setup_job(factory, monkeypatch)
    pid = old.project_id
    targets = [batch.BatchRunRequest(item_id=i, wp_id=uuid4(), write_mode='replace', random_seed=n)
               for n, i in enumerate(ITEMS)]
    body = batch.BatchJobRequest(operation_id=uuid4(), targets=targets, preview=True)
    async with factory() as db:
        await jobs.finish_success(db, old)
        await db.execute(sa.update(PlatformJob).where(PlatformJob.id == old.job_id).values(
            queued_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await db.commit()
        await batch.submit_batch(pid, body, db, user)
        claim = await jobs.claim_next(db, worker_id='preview')
        await db.commit()
        assert claim.operation == sampling.PREVIEW
        with pytest.raises(HTTPException) as early:
            await batch.confirm_batch(pid, claim.job_id, db, user)
        assert early.value.status_code == 409

    async def process(pid, body, db, actor, *, preview):
        assert preview
        await db.execute(sa.text('INSERT INTO samples VALUES (:id)'), {'id': body.item_id})
        return dict(ok=True, preview=True, sample_count=5, added=5, kept=2, replaced=body.random_seed + 1)

    monkeypatch.setattr(batch, '_process_target', process)
    result = await sampling.execute_batch(claim, AsyncMock(return_value=True))
    async with factory() as db:
        assert not list(await db.scalars(sa.text('SELECT item FROM samples')))
        assert await jobs.finish_success(db, claim, result_ref=result.result_ref)
        await db.commit()
        assert (await sampling.latest(db, pid, user.id)).id == claim.job_id
        with pytest.raises(HTTPException) as denied:
            await batch.confirm_batch(pid, claim.job_id, db, SimpleNamespace(id=uuid4()))
        assert denied.value.status_code == 404
        first = await batch.confirm_batch(pid, claim.job_id, db, user)
        assert first['job_id'] == (await batch.confirm_batch(pid, claim.job_id, db, user))['job_id']
        write = await jobs.claim_next(db, worker_id='write')
        assert write.operation == sampling.OPERATION
        assert [(t['random_seed'], t['expected_replaced']) for t in write.payload_ref['targets']] == [(0, 1), (1, 2)]


async def test_confirm_queues_only_tables_with_preview_samples(factory, monkeypatch):
    user, claim = await setup_job(factory, monkeypatch, preview=True)
    rows = [dict(item_id=item, ok=True, preview=True, sample_count=i, replaced=0)
            for i, item in enumerate(ITEMS)]
    async with factory() as db:
        assert await jobs.finish_success(db, claim, result_ref={'rows': rows})
        await db.commit()
        await batch.confirm_batch(claim.project_id, claim.job_id, db, user)
        write = await jobs.claim_next(db, worker_id='write')
        assert [t['item_id'] for t in write.payload_ref['targets']] == [ITEMS[1]]


async def test_preview_retry_stays_read_only_and_requires_current_scope(factory, monkeypatch):
    user, claim = await setup_job(factory, monkeypatch, preview=True)
    pid = claim.project_id
    calls = []

    async def process(pid, body, db, actor, *, preview):
        assert preview
        calls.append(body.item_id)
        await db.execute(sa.text('INSERT INTO samples VALUES (:id)'), {'id': body.item_id})
        if len(calls) == 2:
            raise HTTPException(409, '预检失败')
        return dict(ok=True, preview=True, sample_count=1, added=1, kept=0, replaced=0)

    monkeypatch.setattr(batch, '_process_target', process)
    with pytest.raises(sampling.BatchFailed):
        await sampling.execute_batch(claim, AsyncMock(return_value=True))
    async with factory() as db:
        await jobs.finish_failure(db, claim, error_code='partial', error_message='partial', retryable=False)
        await db.commit()
        with pytest.raises(HTTPException) as failed:
            await batch.confirm_batch(pid, claim.job_id, db, user)
        assert failed.value.status_code == 409
        await platform_jobs.retry_platform_job(pid, claim.job_id, platform_jobs.RetryBody(operation_id=str(uuid4())), db, user)
        retry = await jobs.claim_next(db, worker_id='retry')
        await db.commit()
        assert retry.operation == sampling.PREVIEW
    result = await sampling.execute_batch(retry, AsyncMock(return_value=True))
    assert calls == [*ITEMS, ITEMS[1]]
    async with factory() as db:
        assert not list(await db.scalars(sa.text('SELECT item FROM samples')))
        assert await jobs.finish_success(db, retry, result_ref=result.result_ref)
        await db.commit()
        batch.assert_project_permission.side_effect = HTTPException(403, '权限已撤销')
        with pytest.raises(HTTPException) as denied:
            await batch.confirm_batch(pid, retry.job_id, db, user)
        assert denied.value.status_code == 403
        batch.assert_project_permission.side_effect = None
        sampling._scope.return_value = {'phase': 'final'}
        with pytest.raises(HTTPException) as changed:
            await batch.confirm_batch(pid, retry.job_id, db, user)
        assert changed.value.status_code == 409
        assert await jobs.claim_next(db, worker_id='write') is None


async def test_partial_failure_rolls_back_only_failed_sheet_and_retry_skips_completed(factory, monkeypatch):
    user, claim = await setup_job(factory, monkeypatch)
    calls = []

    async def process(pid, body, db, actor, *, preview):
        calls.append(body.item_id)
        await db.execute(sa.text('INSERT INTO samples VALUES (:id)'), {'id': body.item_id})
        if len(calls) == 2:
            raise HTTPException(409, '数量变化')
        return {'ok': True, 'sample_count': 1, 'batch_id': body.item_id}

    monkeypatch.setattr(batch, '_process_target', process)
    report = AsyncMock(return_value=True)
    with pytest.raises(sampling.BatchFailed):
        await sampling.execute_batch(claim, report)
    async with factory() as db:
        assert list(await db.scalars(sa.text('SELECT item FROM samples'))) == ITEMS[:1]
        job = await db.get(PlatformJob, claim.job_id)
        assert job.progress_current == 2
        assert [r['ok'] for r in job.result_ref['rows']] == [True, False]
        await jobs.finish_failure(db, claim, error_code='partial', error_message='partial', retryable=False)
        await db.commit()
    async with factory() as db:
        async def retry():
            return await platform_jobs.retry_platform_job(claim.project_id, claim.job_id,
                platform_jobs.RetryBody(operation_id=str(uuid4())), db, user)
        assert (await retry())['job_id'] == (await retry())['job_id']
        retry_claim = await jobs.claim_next(db, worker_id='retry')
        await db.commit()
    result = await sampling.execute_batch(retry_claim, report)
    assert [r['batch_id'] for r in result.result_ref['rows']] == ITEMS
    assert calls == [ITEMS[0], ITEMS[1], ITEMS[1]]


async def expire(factory, claim):
    async with factory() as db:
        job = await db.get(PlatformJob, claim.job_id)
        job.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        await db.commit()
    async with factory() as db:
        next_claim = await jobs.claim_next(db, worker_id='replacement')
        await db.commit()
        return next_claim


async def test_reclaim_continues_from_checkpoint(factory, monkeypatch):
    _, claim = await setup_job(factory, monkeypatch)
    process = AsyncMock(return_value={'ok': True, 'sample_count': 0})
    monkeypatch.setattr(batch, '_process_target', process)
    with pytest.raises(sampling.BatchFailed):
        await sampling.execute_batch(claim, AsyncMock(side_effect=[True, False]))
    next_claim = await expire(factory, claim)
    result = await sampling.execute_batch(next_claim, AsyncMock(return_value=True))
    assert [c.args[1].item_id for c in process.await_args_list] == ITEMS
    assert [r['item_id'] for r in result.result_ref['rows']] == ITEMS


async def test_cancelled_crashed_worker_releases_project(factory, monkeypatch):
    user, claim = await setup_job(factory, monkeypatch)
    async with factory() as db:
        await jobs.request_cancel(db, project_id=claim.project_id, actor_id=user.id, job_id=claim.job_id)
        await db.commit()
    assert await expire(factory, claim) is None
    async with factory() as db:
        assert (await db.get(PlatformJob, claim.job_id)).status == 'cancelled'


async def test_worker_rechecks_actor_before_processing(factory, monkeypatch):
    actor = sampling._actor
    user, claim = await setup_job(factory, monkeypatch)
    monkeypatch.setattr(sampling, '_actor', actor)
    user.is_active = True
    user.is_deleted = False
    monkeypatch.setattr(sa.ext.asyncio.AsyncSession, 'get', AsyncMock(return_value=user))
    sampling.assert_project_permission.side_effect = HTTPException(403, '权限已撤销')
    process = AsyncMock()
    monkeypatch.setattr(batch, '_process_target', process)
    with pytest.raises(HTTPException) as error:
        await sampling.execute_batch(claim, AsyncMock(return_value=True))
    assert error.value.status_code == 403
    process.assert_not_awaited()
    user.is_active = False
    with pytest.raises(sampling.BatchFailed, match='停用'):
        await sampling.execute_batch(claim, AsyncMock(return_value=True))
    process.assert_not_awaited()


async def test_phase_change_requires_new_preview(factory, monkeypatch):
    _, claim = await setup_job(factory, monkeypatch)
    sampling._scope.return_value = {'phase': 'final'}
    process = AsyncMock(return_value={'ok': True, 'sample_count': 0})
    monkeypatch.setattr(batch, '_process_target', process)
    with pytest.raises(sampling.BatchFailed, match='阶段'):
        await sampling.execute_batch(claim, AsyncMock(return_value=True))
    process.assert_not_awaited()


async def test_submission_guards(factory, monkeypatch):
    user, claim = await setup_job(factory, monkeypatch)
    async with factory() as db:
        for targets, code in [([{'item_id': ITEMS[0]}] * 2, 400),
                              ([{'item_id': ITEMS[0], 'write_mode': 'replace'}], 409),
                              ([{'item_id': ITEMS[1]}], 409)]:
            with pytest.raises(HTTPException) as error:
                await batch.submit_batch(claim.project_id, batch.BatchJobRequest(operation_id=uuid4(), targets=targets), db, user)
            assert error.value.status_code == code
        assert await sampling.latest(db, claim.project_id, uuid4()) is None
        assert await sampling.latest(db, uuid4(), user.id) is None


@pytest.mark.parametrize('preview', [False, True])
async def test_cancel_before_commit_rolls_back_current_sheet(factory, monkeypatch, preview):
    user, claim = await setup_job(factory, monkeypatch, preview=preview)
    async def process(pid, body, db, actor, *, preview):
        await db.execute(sa.text('INSERT INTO samples VALUES (:id)'), {'id': body.item_id})
        return {'ok': True, 'sample_count': 1}
    monkeypatch.setattr(batch, '_process_target', process)
    async with factory() as db:
        await jobs.request_cancel(db, project_id=claim.project_id, actor_id=user.id, job_id=claim.job_id)
        await db.commit()
    await sampling.execute_batch(claim, AsyncMock(return_value=True))
    async with factory() as db:
        assert not list(await db.scalars(sa.text('SELECT item FROM samples')))
        assert not (await db.get(PlatformJob, claim.job_id)).result_ref


async def test_repreview_one_table_keeps_other_rows_and_confirm_uses_preview_fingerprints(factory, monkeypatch):
    """改一张表的参数只重新预检这一张（ADR-11），其他表的结果原样保留；确认写入带预检指纹（ADR-10）。"""
    user, claim = await setup_job(factory, monkeypatch, preview=True)
    pid = claim.project_id
    calls = []

    async def process(pid, body, db, actor, *, preview):
        calls.append((body.item_id, body.random_seed, body.plan and body.plan.sample_size))
        fps = [f'{body.item_id}-{body.random_seed}-{n}' for n in range(2)]
        return dict(ok=True, preview=True, sample_count=2, added=2, kept=0, replaced=0, population_count=9,
                    line_fps=fps, line_reasons=['key', 'mus'], dataset_id='ds-1', seed=body.random_seed)

    monkeypatch.setattr(batch, '_process_target', process)
    first = await sampling.execute_batch(claim, AsyncMock(return_value=True))
    async with factory() as db:
        assert await jobs.finish_success(db, claim, result_ref=first.result_ref)
        await db.commit()
        before = {r['item_id']: r for r in first.result_ref['rows']}
        changed = batch.BatchRunRequest(item_id=ITEMS[1], wp_id=uuid4(), random_seed=42,
                                        plan=batch.SamplingPlan(sample_size=7))
        with pytest.raises(HTTPException) as unknown:
            await batch.repreview_target(pid, claim.job_id, batch.RepreviewRequest(
                operation_id=uuid4(), target=batch.BatchRunRequest(item_id='K1-12-voucher-check', wp_id=uuid4(),
                                                                   random_seed=1)), db, user)
        assert unknown.value.status_code == 409
        await batch.repreview_target(pid, claim.job_id, batch.RepreviewRequest(operation_id=uuid4(), target=changed),
                                     db, user)
        again = await jobs.claim_next(db, worker_id='repreview')
        await db.commit()
        assert again.operation == sampling.PREVIEW
    calls.clear()
    result = await sampling.execute_batch(again, AsyncMock(return_value=True))
    assert calls == [(ITEMS[1], 42, 7)]  # 只跑改过的那张
    rows = {r['item_id']: r for r in result.result_ref['rows']}
    assert rows[ITEMS[0]] == before[ITEMS[0]]  # 其他表的预检结果一字不动
    assert rows[ITEMS[1]]['line_fps'] == [f'{ITEMS[1]}-42-0', f'{ITEMS[1]}-42-1']
    async with factory() as db:
        assert await jobs.finish_success(db, again, result_ref=result.result_ref)
        await db.commit()
        await batch.confirm_batch(pid, again.job_id, db, user)
        write = await jobs.claim_next(db, worker_id='write')
        refs = {t['item_id']: t['preview_ref'] for t in write.payload_ref['targets']}
        assert refs[ITEMS[1]]['line_fps'] == rows[ITEMS[1]]['line_fps']
        assert refs[ITEMS[1]]['dataset_id'] == 'ds-1' and refs[ITEMS[1]]['line_reasons'] == ['key', 'mus']
        assert refs[ITEMS[0]]['line_fps'] == before[ITEMS[0]]['line_fps']
        # 客户端不能自己带预检指纹提交写入
        forged = batch.BatchRunRequest(item_id=ITEMS[0], preview_ref=refs[ITEMS[0]])
        with pytest.raises(HTTPException) as denied:
            await batch.submit_batch(pid, batch.BatchJobRequest(operation_id=uuid4(), targets=[forged]), db, user)
        assert denied.value.status_code == 400
