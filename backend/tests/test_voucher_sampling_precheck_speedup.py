"""一键抽凭预检去掉重复统计，样本不变（spec trim-refresh-sampling-defect-closure R9.1 / T10）。

- 多个第 k 大金额一次查询；没有重要性时关键项目笔数用总体统计时算好的（含并列），不再做第二次统计；
- 按规则两段抽取的第 2 次起不再算结转排除笔数、不再重复做总体完整性核对（同一会话复用）。
复用 test_voucher_sampling_plan 的 SQLite 真序时账 + 真 voucher_extract。
"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import app.routers.voucher_sampling as vs
from app.services import voucher_sampling_plan as vsp
from app.services.ledger_sampling_service import LedgerSamplingService
from app.services.ledger_scope_filters import count_at_least, kth_amount, population_stats, top_amounts
from app.services.sampling_population_reconcile import PopulationReconcileFacts
from app.services.voucher_sampling_cutoff_params import CutoffParams
from tests import test_voucher_sampling_plan as base

pytestmark = pytest.mark.asyncio


@pytest.fixture
def counters(monkeypatch):
    """数 voucher_extract 的总体统计次数、结转排除计数、完整性核对次数。"""
    seen = {"probes": 0, "extracts": 0, "closing_counts": 0, "reconcile": 0}
    real_extract, real_stats = vs.voucher_extract, vs.population_stats

    async def extract(pid, req, db, user):
        seen["probes" if vsp.population_probe.get() is not None else "extracts"] += 1
        return await real_extract(pid, req, db, user)

    async def closing_stats(*a, **k):
        seen["closing_counts"] += 1
        return await real_stats(*a, **k)

    monkeypatch.setattr(vs, "voucher_extract", extract)
    monkeypatch.setattr(vs, "population_stats", closing_stats)
    return seen


async def _run(seen, lines, item_id="D1-sampling-vouching-rows", **kw):
    """base._run，另把完整性核对换成计数的桩（后进的 patch 覆盖 base 的同名桩）。"""
    real_patches = base._patches

    def patches(stack: ExitStack):
        snap = real_patches(stack)

        async def reconcile(*_a, **_k):
            seen["reconcile"] += 1
            return PopulationReconcileFacts(available=False)

        stack.enter_context(patch(f"{base._R}.resolve_population_reconcile", new=reconcile))
        return snap

    with patch.object(base, "_patches", patches):
        return (await base._run(lines, item_id, **kw))[0]


async def test_top_n_path_probes_once_and_counts_ties(counters):
    """无重要性：第 2 大金额 800 有并列，关键项目笔数含并列（3 笔），只做一次总体统计。"""
    lines = base._small_and_big(big=(800, 800, 2000))
    result = await _run(counters, lines, key_top_n=2, method="random", sample_size=4)
    r = result.plan_resolved
    assert (r["threshold_source"], Decimal(r["threshold"]), r["key_hits"], r["key_taken"]) == ("top_n", 800, 3, 3)
    assert counters["probes"] == 1


async def test_top_n_with_cap_raises_threshold_from_same_probe(counters):
    lines = base._small_and_big(big=(600, 800, 900, 2000))
    result = await _run(counters, lines, key_top_n=4, key_cap=2, method="random", sample_size=3)
    r = result.plan_resolved
    assert (Decimal(r["threshold_raised_from"]), Decimal(r["threshold"]), r["key_hits"], r["key_unchecked"]) == (
        600, 900, 4, 2)
    assert counters["probes"] == 1


async def test_reconcile_and_closing_count_once_per_table(counters):
    """截止表开结转排除：结转笔数只在总体统计里算，完整性核对只做一次；结果照旧。"""
    lines = [
        base._line("IN1", 50, acct="660101", vdate=date(2025, 12, 28)),
        base._line("CL", 80, acct="660101", vdate=date(2025, 12, 31), vtype="转"),
        base._line("CL", 80, acct="410301", vdate=date(2025, 12, 31), vtype="转", credit=True),
    ] + [base._line(f"W{i}", 5 + i, acct="660101", vdate=date(2025, 12, 30)) for i in range(12)]
    plan = {"cutoff": CutoffParams(days_before=5, days_after=5), "method": "random", "sample_size": 3}
    result = await _run(counters, lines, "I2-13-rows", codes=("6601",), pm=100, key_ratio=Decimal("0.4"), **plan)
    assert result.plan_resolved["cutoff"]["closing_excluded"] == 1
    assert counters["extracts"] >= 2 and counters["closing_counts"] == 0 and counters["reconcile"] == 1


async def test_probe_population_shapes():
    """有阈值时不算 kth_hits（用不到）；没阈值时给出每个第 k 大金额下的笔数。"""
    stats = SimpleNamespace(count=5, amount=Decimal("10"), key_count=2, key_amount=Decimal("7"))
    with patch.object(vsp, "population_stats", AsyncMock(return_value=stats)), \
            patch.object(vsp, "top_amounts", AsyncMock(return_value=[Decimal("9"), Decimal("5"), Decimal("5")])), \
            patch.object(vsp, "count_at_least", AsyncMock(return_value={Decimal("9"): 1, Decimal("5"): 3})) as cnt:
        no_pm = (await vsp.probe_population(None, None, {"threshold": None, "ks": [3, 2, 2, 20]}))["probe"]
        assert no_pm["kth"] == {2: Decimal("5"), 3: Decimal("5"), 20: None}
        assert no_pm["kth_hits"] == {2: 3, 3: 3}
        with_pm = (await vsp.probe_population(None, None, {"threshold": Decimal("6"), "ks": [20]}))["probe"]
        assert with_pm["kth_hits"] == {} and cnt.await_count == 1


@settings(max_examples=5, deadline=None)
@given(st.lists(st.integers(min_value=-5000, max_value=5000).filter(bool), min_size=1, max_size=12),
       st.lists(st.integers(min_value=1, max_value=14), min_size=1, max_size=3))
def test_top_amounts_and_counts_match_single_queries(amounts, ks):
    """Property：前 n 笔第 k 个 = kth_amount(k)；count_at_least = population_stats 在该阈值下的 key_count。"""
    from app.models.dataset_models import DatasetStatus, LedgerDataset
    from app.services.ledger_sampling_service import LedgerQueryFilters

    async def run():
        engine, factory = await base._session_factory()
        try:
            async with factory() as s:
                s.add(LedgerDataset(id=base._DS, project_id=base._PID, year=base._YEAR, status=DatasetStatus.active,
                                    source_type="import", activated_at=datetime(2026, 1, 1)))
                s.add_all(base._line(i, a) for i, a in enumerate(amounts))
                await s.flush()
                f = LedgerQueryFilters(date_start=date(2025, 1, 1), date_end=date(2025, 12, 31),
                                       account_codes=["1122"], amount_basis="magnitude")
                q = await LedgerSamplingService.build_ledger_query(s, base._PID, base._YEAR, f)
                tops = await top_amounts(s, q, max(ks))
                singles = {k: await kth_amount(s, q, k) for k in ks}
                values = [v for v in singles.values() if v is not None]
                counts = await count_at_least(s, q, values)
                expected = {v: (await population_stats(s, q, threshold=v)).key_count for v in values}
                return tops, singles, counts, expected
        finally:
            await engine.dispose()

    loop = asyncio.new_event_loop()
    try:
        tops, singles, counts, expected = loop.run_until_complete(run())
    finally:
        loop.close()
    assert {k: tops[k - 1] if len(tops) >= k else None for k in ks} == singles
    assert counts == expected


async def test_reconcile_once_caches_only_inside_planned_runs():
    resolve = AsyncMock(side_effect=lambda db, pid, year, codes, ds: (tuple(codes), ds))
    db = SimpleNamespace(info={})
    await vsp.reconcile_once(db, resolve, "p", 2025, ["1122"], "d1")
    await vsp.reconcile_once(db, resolve, "p", 2025, ["1122"], "d1")
    assert resolve.await_count == 2 and db.info == {}  # 直接调用（不在两段抽取里）不缓存
    token = vsp.skip_sampling_snapshot.set(True)
    try:
        first = await vsp.reconcile_once(db, resolve, "p", 2025, ["1122", "1221"], "d1")
        again = await vsp.reconcile_once(db, resolve, "p", 2025, ["1221", "1122"], "d1")
        other = await vsp.reconcile_once(db, resolve, "p", 2025, ["1122", "1221"], "d2")  # 账套换了版本
        await vsp.reconcile_once(MagicMock(), resolve, "p", 2025, ["1122"], "d1")  # 替身会话不缓存
    finally:
        vsp.skip_sampling_snapshot.reset(token)
    assert first is again and other == (("1122", "1221"), "d2") and resolve.await_count == 5
