"""合并项目跳过统一刷新里只适用于单体的步骤（缺陷 6.1，2026-12-22）。

重庆医药集团合并项目实测：统一刷新照常执行 generate_reports，按合并项目自己的试算表（0 行）取数，把与单体共用的
financial_report 槽位写成 420 行全 0。修复后：合并项目跳过单体步骤、原因写进步骤结果并指向合并模块全量刷新；
单体报表引擎的写入口拒绝合并项目；公式发布传播对合并项目只标过期不重算。全部 SQLite，不连共享库。
"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.services.formula_hub import refresh as hub_refresh

YEAR = 2025


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def commit(self):
        pass


def _recording_fns(calls: list[tuple[str, uuid.UUID]]):
    def make(name):
        async def run(db, pid, year, ctx):
            calls.append((name, pid))
            return {"done": name}
        return run
    return {s: make(s) for s in hub_refresh.STEPS}


def _endpoint(pid) -> str:
    return f"POST /api/consolidation/{pid}/{YEAR}/refresh-all"


@pytest.mark.asyncio
async def test_consolidated_project_skips_single_entity_steps_with_visible_reason():
    calls: list[tuple[str, uuid.UUID]] = []
    pid = uuid.uuid4()
    result = await hub_refresh.run_refresh(
        project_id=pid, year=YEAR, actor_id=uuid.uuid4(), steps=list(hub_refresh.DEFAULT_STEPS),
        session_factory=_Session, step_fns=_recording_fns(calls), report_scope="consolidated",
    )
    steps = result["steps"]
    gen = steps["generate_reports"]
    assert gen["status"] == "skipped" and gen["skip_code"] == hub_refresh.CONSOLIDATED_SKIP_CODE
    assert "合并模块" in gen["reason"] and _endpoint(pid) in gen["reason"]
    assert gen["summary"]["consolidated_refresh_endpoint"] == _endpoint(pid)
    for step in ("recalc_tb", "push_formulas", "refresh_notes"):
        assert steps[step]["status"] == "skipped" and _endpoint(pid) in steps[step]["reason"], step
    # 底稿表间关联合并项目也可以有，照常执行；单体步骤一个都没跑（报表生成没被调用 ⇒ financial_report 不会被写）
    assert calls == [("link_workpapers", pid)]
    assert steps["link_workpapers"]["status"] == "completed"
    assert result["status"] == "completed"
    assert result["report_scope"] == "consolidated" and _endpoint(pid) in result["consolidated_notice"]


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", [None, "standalone"])
async def test_standalone_project_runs_all_default_steps(scope):
    calls: list[tuple[str, uuid.UUID]] = []
    pid = uuid.uuid4()
    result = await hub_refresh.run_refresh(
        project_id=pid, year=YEAR, actor_id=uuid.uuid4(), steps=list(hub_refresh.DEFAULT_STEPS),
        session_factory=_Session, step_fns=_recording_fns(calls), report_scope=scope,
    )
    assert [name for name, _ in calls] == list(hub_refresh.DEFAULT_STEPS)
    assert all(result["steps"][s]["status"] == "completed" for s in hub_refresh.DEFAULT_STEPS)
    assert "consolidated_notice" not in result and result["status"] == "completed"


@pytest.mark.asyncio
async def test_batch_entry_with_consolidated_project_standalone_still_completes(monkeypatch):
    """批量入口（POST /api/workflow/batch-execute）混有合并项目：两个项目都建任务；执行时合并项目跳过单体步骤，
    单体项目五步照常完成。走真实权限判定与任务落库，只把步骤实现换成记录调用的替身。"""
    import app.routers.chain_workflow as chain_workflow
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.models.platform_job_models import PlatformJob, PlatformJobAttempt
    from app.services import platform_job_service as jobs
    from app.services.formula_hub import refresh_executor, refresh_jobs
    from tests.authz_world import sqlite_world

    calls: list[tuple[str, uuid.UUID]] = []
    monkeypatch.setattr(hub_refresh, "_step_fns", lambda: _recording_fns(calls))

    @asynccontextmanager
    async def _no_lock(*_a, **_k):
        yield

    monkeypatch.setattr(hub_refresh, "project_refresh_lock", _no_lock)
    monkeypatch.setattr(refresh_jobs, "wake", lambda *_a, **_k: None)

    async with sqlite_world(monkeypatch, extra_tables=(PlatformJob.__table__, PlatformJobAttempt.__table__)) as world:
        ident = await world.member("edit", "auditor")
        consol = await world.project(name="【测试】合并项目")
        consol.report_scope = "consolidated"
        await world.member("edit", "auditor", project=consol, user=ident.user)
        await world.db.commit()
        standalone_id, consol_id = world.target.id, consol.id
        async with world.client(chain_workflow.batch_router, user=ident.user) as client:
            resp = await client.post("/api/workflow/batch-execute",
                                     json={"project_ids": [str(consol_id), str(standalone_id)], "year": YEAR})
        body = resp.json()
        body = body.get("data", body)
        assert resp.status_code == 200 and body["success"] == 2, body

        monkeypatch.setattr("app.core.database.async_session",
                            async_sessionmaker(world.db.bind, expire_on_commit=False))
        job_rows = (await world.db.execute(sa.select(PlatformJob))).scalars().all()
        await world.db.commit()
        assert {j.project_id for j in job_rows} == {consol_id, standalone_id}

        async def report(*_a):
            return True

        results = {}
        for job in job_rows:
            claim = jobs.PlatformJobClaim(
                job_id=job.id, operation=job.operation, project_id=job.project_id, actor_id=job.actor_id,
                payload_ref=dict(job.payload_ref), attempt=1, max_attempts=3, lease_token=uuid.uuid4(),
                lease_seconds=60)
            results[job.project_id] = (await refresh_executor.execute_formula_hub_refresh(claim, report)).result_ref

    single = results[standalone_id]
    assert single["status"] == "completed" and "consolidated_notice" not in single
    assert all(single["steps"][s]["status"] == "completed" for s in hub_refresh.DEFAULT_STEPS)
    consolidated = results[consol_id]
    assert consolidated["steps"]["generate_reports"]["status"] == "skipped"
    assert _endpoint(consol_id) in consolidated["steps"]["generate_reports"]["reason"]
    assert ("generate_reports", standalone_id) in calls and ("generate_reports", consol_id) not in calls


@pytest.mark.asyncio
async def test_worker_persists_failed_refresh_with_partial_receipt(monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.models.platform_job_models import PlatformJob, PlatformJobAttempt
    from app.services import platform_job_service as jobs
    from app.services.formula_hub import refresh_executor  # noqa: F401
    from app.workers import platform_job_worker as worker
    from tests.authz_world import sqlite_world

    @asynccontextmanager
    async def no_lock(*_a, **_kw):
        yield

    async def fail_notes(*_a):
        raise RuntimeError('附注回连失败')

    fns = _recording_fns([])
    fns['refresh_notes'] = fail_notes
    monkeypatch.setattr(hub_refresh, '_step_fns', lambda: fns)
    monkeypatch.setattr(hub_refresh, 'project_refresh_lock', no_lock)
    async with sqlite_world(monkeypatch, extra_tables=(PlatformJob.__table__, PlatformJobAttempt.__table__)) as world:
        ident = await world.member('edit', 'auditor')
        sessions = async_sessionmaker(world.db.bind, expire_on_commit=False)
        monkeypatch.setattr('app.core.database.async_session', sessions)
        monkeypatch.setattr(worker, 'async_session', sessions)
        job, _ = await jobs.create_or_get_job(
            world.db, operation='formula_hub_refresh', project_id=world.target.id,
            actor_id=ident.user.id, idempotency_key='partial-receipt', payload_ref={'year': YEAR},
        )
        jid = job.id
        await world.db.commit()
        assert await worker.run_once() is True
        async with sessions() as db:
            snapshot = jobs.job_snapshot(await db.get(PlatformJob, jid))
        assert snapshot['status'] == 'failed'
        assert snapshot['result_ref']['status'] == 'partially_failed'
        assert snapshot['result_ref']['steps']['recalc_tb']['status'] == 'completed'
        assert '附注回连失败' in snapshot['result_ref']['steps']['refresh_notes']['error']


# ── 单体报表引擎写入口拒绝合并项目；公式发布传播只标过期 ──────────────────────────────────────


async def _consolidated_world(factory, *, scope: str):
    from app.models.report_models import FinancialReport
    from tests.formula_settings._env import BS, add_global_row, add_project

    standard = "soe_consolidated" if scope == "consolidated" else "soe_standalone"
    async with factory() as db:
        await add_global_row(db, "BS-039", "TB('1001','期末余额')", standard=standard, row_name="资产总计")
        pid = await add_project(db, "合并报表守卫", report_scope=scope)
        db.add(FinancialReport(project_id=pid, year=YEAR, report_type=BS, row_code="BS-039", row_name="资产总计",
                               current_period_amount=Decimal("8367164773.35"), is_total_row=True))
        await db.commit()
    return pid


async def _fr_state(factory, pid):
    from app.models.report_generation_models import ReportGenerationRun
    from app.models.report_models import FinancialReport

    async with factory() as db:
        rows = (await db.execute(sa.select(FinancialReport).where(FinancialReport.project_id == pid))).scalars().all()
        runs = (await db.execute(sa.select(sa.func.count()).select_from(ReportGenerationRun))).scalar_one()
    return [(r.row_code, r.current_period_amount, r.is_stale) for r in rows], runs


@pytest.mark.asyncio
async def test_report_engine_write_entries_reject_consolidated_project():
    from app.services.report_engine import ConsolidatedReportScopeError, ReportEngine
    from tests.formula_settings._env import make_db

    async with make_db() as factory:
        pid = await _consolidated_world(factory, scope="consolidated")
        before = await _fr_state(factory, pid)
        calls = (
            lambda e: e.generate_all_reports(pid, YEAR, "soe_consolidated"),
            lambda e: e.recalculate_stale_rows(pid, YEAR, applicable_standard="soe_consolidated"),
            lambda e: e.regenerate_affected(pid, YEAR, ["1001"], applicable_standard="soe_consolidated"),
        )
        for call in calls:
            async with factory() as db:
                with pytest.raises(ConsolidatedReportScopeError) as exc_info:
                    await call(ReportEngine(db))
                await db.rollback()
            assert "合并模块" in str(exc_info.value) and _endpoint(pid) in str(exc_info.value)
        assert await _fr_state(factory, pid) == before  # 槽位一行没动、也没留运行记录


@pytest.mark.asyncio
async def test_formula_publish_propagation_only_marks_consolidated_rows_stale(monkeypatch):
    from app.services.event_bus import event_bus
    from app.services.formula_settings import propagation
    from tests.formula_settings._env import make_db

    published = []

    async def fake_publish(payload):
        published.append(payload)

    monkeypatch.setattr(event_bus, "publish", fake_publish)
    async with make_db() as factory:
        consol_pid = await _consolidated_world(factory, scope="consolidated")
        propagation.set_session_factory(factory)
        try:
            out = await propagation.propagate_report(consol_pid, YEAR, ["balance_sheet:BS-039"])
        finally:
            propagation.set_session_factory(None)
        rows, runs = await _fr_state(factory, consol_pid)
    assert out["marked"] == 1 and out["recalculated"] is None and "合并模块" in out["recalc_skipped"]
    assert rows == [("BS-039", Decimal("8367164773.35"), True)] and runs == 0  # 金额保留、只标过期
    assert published == []
