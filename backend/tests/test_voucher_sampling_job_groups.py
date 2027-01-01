"""一键抽凭任务内缓存与按底稿并发（spec voucher-sampling-batch-hardening R11）。"""
import asyncio
from decimal import Decimal

import pytest

from app.services.voucher_sampling_jobs import group_by_workpaper, run_grouped
from app.services.voucher_sampling_plan import _Calls, batch_job_cache, reconcile_once


def test_group_by_workpaper_keeps_each_paper_in_order():
    assert group_by_workpaper(["D2", "K1", "D2", "K8"]) == [[0, 2], [1], [3]]


@pytest.mark.asyncio
async def test_one_workpaper_stays_serial_and_cancel_stops_it():
    seen = []

    async def worker(index: int):
        seen.append(("start", index))
        await asyncio.sleep(0.01)
        seen.append(("end", index))
        return index != 1  # 第 2 张返回 False：取消，第 3 张不再开

    await run_grouped([[0, 1, 2]], worker, concurrency=2)
    assert seen == [("start", 0), ("end", 0), ("start", 1), ("end", 1)]


@pytest.mark.asyncio
async def test_different_workpapers_run_at_the_same_time():
    started = asyncio.Event()
    release = asyncio.Event()

    async def worker(index: int):
        if index == 0:
            started.set()
            await release.wait()
        else:
            await asyncio.wait_for(started.wait(), timeout=1)
            release.set()
        return True

    await asyncio.wait_for(run_grouped([[0], [1]], worker, concurrency=2), timeout=1)


@pytest.mark.asyncio
async def test_same_probe_is_cached_for_the_job_and_a_different_filter_is_not():
    calls = []

    async def extract(method, params, filters, *, seed, population_mode):
        calls.append(dict(filters))
        return {"probe": {"count": len(calls), "filters": filters}}

    runner = _Calls(extract, seed=1, population_mode=None)
    token = batch_job_cache.set({})
    try:
        first = await runner.probe({"account_codes": ["6601"]}, threshold=Decimal("10"), ks=[2, 3])
        second = await runner.probe({"account_codes": ["6601"]}, threshold=Decimal("10"), ks=[2, 3])
        other = await runner.probe({"account_codes": ["1122"]}, threshold=Decimal("10"), ks=[2, 3])
    finally:
        batch_job_cache.reset(token)
    assert first == second and first["count"] == 1
    assert other["count"] == 2 and len(calls) == 2
    # 没有任务缓存时每次都算
    await runner.probe({"account_codes": ["6601"]}, threshold=Decimal("10"), ks=[2, 3])
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_reconcile_is_cached_across_sessions_inside_a_job():
    calls = []

    async def resolve(db, project_id, year, account_codes, dataset_id):
        calls.append(list(account_codes))
        return {"ok": True}

    token = batch_job_cache.set({})
    try:
        await reconcile_once(None, resolve, "p", 2025, ["6602", "6601"], "ds")
        await reconcile_once(None, resolve, "p", 2025, ["6601", "6602"], "ds")
        await reconcile_once(None, resolve, "p", 2025, ["1122"], "ds")
    finally:
        batch_job_cache.reset(token)
    assert calls == [["6602", "6601"], ["1122"]]
