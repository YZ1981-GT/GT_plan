"""一键抽凭按科目规则两段抽取 run_plan（spec voucher-sampling-subject-rules 任务 4）。

SQLite 真 ORM 序时账 + 真 voucher_extract（make_extract）：总体统计探针、两段金额区间、方向先筛后抽、
截止窗口与结转排除都走生产查询。只把与本任务无关的外部依赖打桩：鉴权、项目阶段、已抽排除
（空）、科目映射（原样）、年审口径（不适用）、完整性核对、辅助维度 / 凭证上下文补全（指纹 = 行 id）、
跨底稿重复检测、自动快照（计数用）。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import ExitStack
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import Materiality, TbAuxLedger, TbLedger
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.services.voucher_sampling_batch import extract_filters, target_by_item
from app.services.voucher_sampling_cutoff_params import CutoffParams
from app.services.voucher_sampling_plan import (
    SamplingPlan,
    cap_threshold,
    cutoff_window,
    make_extract,
    post_ledger_status,
    run_plan,
)

_PID = uuid.uuid4()
_WP = uuid.uuid4()
_YEAR = 2025
_DS = uuid.uuid4()
_END = date(2025, 12, 31)
_R = "app.routers.voucher_sampling"


class _User:
    id = uuid.uuid4()


async def _session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _register(dbapi_conn, _rec):  # noqa: ANN001
        dbapi_conn.create_function(
            "greatest", -1, lambda *a: max((x for x in a if x is not None), default=None))

    async with engine.begin() as conn:
        await conn.run_sync(lambda c: TbLedger.metadata.create_all(c, tables=[
            TbLedger.__table__, TbAuxLedger.__table__, LedgerDataset.__table__, Materiality.__table__]))
        # 截止表读保存参数（read_cutoff_params 的真 SQL，列同 test_voucher_sampling_cutoff_params）
        await conn.execute(sa_text("CREATE TABLE projects (id TEXT PRIMARY KEY, audit_period_end DATE)"))
        await conn.execute(sa_text(
            "CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, wp_id TEXT NOT NULL, item_id TEXT NOT NULL, "
            "conclusion TEXT, remark TEXT, UNIQUE (wp_id, item_id))"))
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _save(db, saved: dict) -> None:
    await db.execute(sa_text("INSERT INTO projects (id, audit_period_end) VALUES (:id, :d)"),
                     {"id": str(_PID), "d": _END})
    for item_id, remark in (saved or {}).items():
        await db.execute(
            sa_text("INSERT INTO checklist_responses (id, wp_id, item_id, remark) VALUES (:i, :w, :k, :r)"),
            {"i": str(uuid.uuid4()), "w": str(_WP), "k": item_id,
             "r": remark if isinstance(remark, str) else json.dumps(remark)})


def _line(no, amount, *, acct="112201", vdate=date(2025, 6, 30), credit=False, vtype="记"):
    value = Decimal(str(amount))
    return TbLedger(
        id=uuid.uuid4(), project_id=_PID, year=_YEAR, company_code="001", voucher_date=vdate,
        voucher_type=vtype, voucher_no=str(no), account_code=acct, dataset_id=_DS,
        debit_amount=None if credit else value, credit_amount=value if credit else None,
    )


def _with_fp(_db, _pid, _year, items):
    return [dict(it, line_fp=str(it.get("id")), voucher_key=f"k-{it.get('voucher_no')}") for it in items]


def _patches(stack: ExitStack) -> AsyncMock:
    from app.services.sampling_population_reconcile import PopulationReconcileFacts
    from app.services.voucher_sampling_exclusion import SamplingExclusions

    async def codes(_db, _pid, c):
        return list(c), False

    snap = AsyncMock(return_value=None)
    for name, value in {
        "_authorize_and_validate_extract": AsyncMock(return_value=None),
        "project_phase": AsyncMock(return_value="preliminary"),
        "collect_exclusions": AsyncMock(return_value=SamplingExclusions()),
        "resolve_effective_codes": AsyncMock(side_effect=codes),
        "resolve_final_population": AsyncMock(return_value=None),
        "resolve_population_reconcile": AsyncMock(return_value=PopulationReconcileFacts(available=False)),
        "enrich_items_with_aux_party": AsyncMock(side_effect=lambda d, p, y, items: items),
        "enrich_voucher_context": AsyncMock(side_effect=_with_fp),
        "cross_workpaper_duplicate_vouchers": AsyncMock(return_value=[]),
    }.items():
        stack.enter_context(patch(f"{_R}.{name}", new=value))
    stack.enter_context(patch(f"{_R}.VersionTrailService.create_snapshot_fire_and_forget", new=snap))
    return snap


async def _run(lines, item_id="D1-sampling-vouching-rows", *, pm=None, codes=("1122",), saved=None,
              anchors=None, **plan_kw):
    engine, factory = await _session_factory()
    try:
        async with factory() as db:
            await _save(db, saved)
            db.add(LedgerDataset(id=_DS, project_id=_PID, year=_YEAR, status=DatasetStatus.active,
                                 source_type="import", activated_at=datetime(2026, 1, 1)))
            db.add_all(lines)
            if pm is not None:
                db.add(Materiality(project_id=_PID, year=_YEAR, benchmark_type="收入", benchmark_amount=0,
                                   overall_percentage=0, overall_materiality=0, performance_ratio=0,
                                   performance_materiality=Decimal(str(pm)), trivial_ratio=0, trivial_threshold=0))
            await db.flush()
            target = target_by_item(item_id)
            seed = plan_kw.pop("seed", 7)
            with ExitStack() as stack:
                snap = _patches(stack)
                result = await run_plan(
                    db=db, project_id=_PID, year=_YEAR, target=target, plan=SamplingPlan(**plan_kw),
                    base_filters=extract_filters(target, list(codes), _END),
                    extract=make_extract(_PID, db, _User(), wp_id=_WP, year=_YEAR),
                    period_end=_END, wp_id=_WP, seed=seed, anchors=anchors,
                )
            return result, snap.await_count
    finally:
        await engine.dispose()


def _mag(item):
    return max(abs(Decimal(str(item.get(k) or 0))) for k in ("debit_amount", "credit_amount"))


def _small_and_big(big=(600, 800, 2000), small=30):
    return [_line(f"B{i}", a) for i, a in enumerate(big)] + [_line(f"S{i}", 10 + i) for i in range(small)]


async def test_pl_detail_defaults_to_excluding_closing_and_can_be_turned_off():
    """损益类细节测试默认排除结转；参数显式关掉后留痕为未排除（R4）。"""
    lines = [_line("A1", 100, acct="660101")]
    on, _ = await _run(lines, "K8-5-amort-rows", codes=("6601",), key_cap=0, method="random", sample_size=1)
    off, _ = await _run(lines, "K8-5-amort-rows", codes=("6601",), key_cap=0, method="random", sample_size=1,
                        exclude_closing=False)
    assert on.plan_resolved["closing"] is True and "closing_excluded" in on.plan_resolved
    assert off.plan_resolved["closing"] is False


async def test_uniform_keeps_table_rules_without_materiality_or_full_check():
    """统一笔数：细节表不按重要性抽关键项目，小总体不改判全查；大额取最大 N 笔；截止留在窗口内；
    期后没账与锚点没往来单位仍按原检查拦下（R6）。"""
    detail, _ = await _run(_small_and_big(), pm=1000, mode="uniform", sample_size=3, method="random")
    assert detail.plan_resolved["mode"] == "uniform" and detail.plan_resolved["kind"] == "detail"
    assert detail.plan_resolved["key_taken"] == 0 and len(detail.items) == 3
    assert all(it.get("why") != "key" for it in detail.items)

    small, _ = await _run([_line("A", 10), _line("B", 20)], mode="uniform", sample_size=5, method="random")
    assert small.plan_resolved["kind"] == "detail" and len(small.items) == 2

    large_lines = [_line(f"N{i}", amt, acct="100201") for i, amt in enumerate((10, 50, 30, 80))]
    large, _ = await _run(large_lines, "E1-largecheck-pack", codes=("1002",), mode="uniform",
                          sample_size=2, method="random")
    assert large.plan_resolved["kind"] == "large"
    assert sorted(_mag(it) for it in large.items) == [50, 80]

    window = [_line("IN", 10, acct="600101", vdate=date(2025, 12, 30)),
              _line("OUT", 10, acct="600101", vdate=date(2025, 6, 1))]
    cutoff, _ = await _run(window, "D4-17-rows", codes=("6001",), mode="uniform", sample_size=5, method="random")
    assert cutoff.plan_resolved["cutoff"]["window"]
    assert {it["voucher_date"][:10] for it in cutoff.items} == {"2025-12-30"}

    post, _ = await _run([_line("A", 10)], "F1-vc-post-rows", mode="uniform", sample_size=1, method="random")
    assert post.status == "no_post_ledger" and post.items == []

    anchored, _ = await _run([_line("A", 10)], "K3-5-row-vouchers", mode="uniform", sample_size=1,
                             anchors=[{"counterparty": ""}], method="random")
    assert anchored.status == "no_anchor_party"


async def test_two_segments_disjoint_and_snapshot_once():
    result, snaps = await _run(_small_and_big(), pm=1000, method="random", sample_size=5)
    key = [it for it in result.items if it["why"] == "key"]
    rest = [it for it in result.items if it["why"] != "key"]
    threshold = Decimal(result.plan_resolved["threshold"])
    assert threshold == Decimal("500.00") and result.plan_resolved["threshold_source"] == "pm"
    assert sorted(_mag(it) for it in key) == [600, 800, 2000]
    assert len(rest) == 5 and all(_mag(it) < threshold for it in rest)
    assert len({it["line_fp"] for it in result.items}) == len(result.items) == 8
    assert result.plan_resolved["size_basis"]["rest_rows"] == 30
    assert snaps == 1  # 探针 + 两段共 3 次 voucher_extract，只建一次快照


async def test_representative_amount_max_stays_below_threshold(monkeypatch):
    """两段金额不相交：代表性样本的上限必须严格小于阈值（等于阈值就会和关键项目段重叠）。"""
    seen: list[dict] = []
    import app.routers.voucher_sampling as sampling

    real = sampling.voucher_extract

    async def wrapped(pid, req, db, user):
        seen.append(dict(req.filters))
        return await real(pid, req, db, user)

    monkeypatch.setattr(sampling, "voucher_extract", wrapped)
    result, _ = await _run(_small_and_big(), pm=1000, method="random", sample_size=5)
    threshold = Decimal(result.plan_resolved["threshold"])
    caps = [Decimal(f["amount_max"]) for f in seen if f.get("amount_max")]
    assert caps and all(cap < threshold for cap in caps)


async def test_tied_amount_at_the_cap_is_not_dropped_from_both_segments():
    """第 k 大与第 k+1 大同额：同额全部进代表性样本，不因截到前 k 笔而两段都漏（R7）。"""
    lines = [_line("A", 1000), _line("B", 800), _line("C", 800), _line("D", 800)]
    lines += [_line(f"S{i}", 10) for i in range(30)]
    result, _ = await _run(lines, pm=1000, key_cap=2, method="random", sample_size=40)
    keys = sorted(_mag(it) for it in result.items if it["why"] == "key")
    rest = sorted(_mag(it) for it in result.items if it["why"] != "key")
    assert keys == [1000]
    assert rest.count(800) == 3


async def test_key_hits_over_ten_times_the_cap_warns_materiality_may_be_low():
    lines = [_line(f"K{i}", 1000) for i in range(12)]
    result, _ = await _run(lines, pm=1000, key_cap=1, method="random", sample_size=1)
    assert any("10 倍" in n and "重要性可能偏小" in n for n in result.plan_resolved["notes"])


def test_cap_threshold_keeps_ties_together():
    assert cap_threshold([2000, 800, 600], 2) == Decimal("800")
    assert cap_threshold([1000, 800, 800, 800], 2) == Decimal("1000")
    assert cap_threshold([800, 800, 800], 2) is None


async def test_raised_threshold_reports_unchecked_count():
    result, _ = await _run(_small_and_big(), pm=1000, key_cap=2, method="random", sample_size=3)
    r = result.plan_resolved
    assert r["threshold_raised_from"] == "500.00" and Decimal(r["threshold"]) == Decimal("800")
    assert (r["key_hits"], r["key_taken"], r["key_unchecked"]) == (3, 2, 1)
    assert any("另有 1 笔超过原阈值未全查" in n for n in r["notes"])
    # 600 那笔不再是关键项目，落进代表性样本区间（< 800）
    assert all(_mag(it) < 800 for it in result.items if it["why"] != "key")


async def test_no_materiality_uses_top_n():
    result, _ = await _run(_small_and_big(), key_top_n=2, method="random", sample_size=4)
    r = result.plan_resolved
    assert r["threshold_source"] == "top_n" and Decimal(r["threshold"]) == Decimal("800")
    assert sorted(_mag(it) for it in result.items if it["why"] == "key") == [800, 2000]
    assert any("请去设置重要性" in n for n in r["notes"])


async def test_small_population_full_check():
    result, _ = await _run([_line(i, 100 + i) for i in range(8)], pm=1)
    assert result.plan_resolved["kind"] == "full" and len(result.items) == 8
    assert {it["why"] for it in result.items} == {"full"}
    assert "总体 8 笔，已全查" in result.plan_resolved["notes"]


async def test_walkthrough_uses_user_count_without_threshold():
    lines = [_line(i, 100 + i, acct="600101") for i in range(40)] + [_line("X", 10**6, acct="600101")]
    result, _ = await _run(lines, "D4-14-transactions", pm=1, codes=("6001",), method="random", sample_size=3)
    assert len(result.items) == 3 and {it["why"] for it in result.items} == {"walkthrough"}
    assert result.plan_resolved["threshold"] is None


async def test_filter_before_sampling_meets_count_or_population():
    """F2-33 只取借方：先筛后抽，写入笔数 = 设定；总体不足时以总体为限并说明。"""
    def lines():
        return [_line(f"D{i}", 10 + i, acct="140301") for i in range(15)] + \
            [_line(f"C{i}", 10 + i, acct="140301", credit=True) for i in range(30)]
    result, _ = await _run(lines(), "F2-33-rows", codes=("1403",), key_cap=0, method="random", sample_size=6)
    assert len(result.items) == 6 and all(it.get("debit_amount") for it in result.items)
    result, _ = await _run(lines(), "F2-33-rows", codes=("1403",), key_cap=0, method="random", sample_size=50)
    assert len(result.items) == 15
    assert any("剩余总体 15 笔，不足设定的 50 笔" in n for n in result.plan_resolved["notes"])


async def test_mus_shortfall_topped_up_to_count():
    """MUS 一笔大额吃掉多个间隔点时命中不足，用随机补齐到设定笔数。"""
    lines = [_line("BIG", 100000)] + [_line(i, 1) for i in range(30)]
    result, _ = await _run(lines, key_cap=0, method="mus", sample_size=5)
    assert len(result.items) == 5
    assert "random" in {it["why"] for it in result.items}


async def test_cutoff_window_and_closing_excluded():
    lines = [
        _line("IN1", 50, acct="660101", vdate=date(2025, 12, 28)),
        _line("IN2", 60, acct="660101", vdate=date(2025, 12, 26)),
        _line("OUT", 70, acct="660101", vdate=date(2025, 12, 20)),
        _line("CL", 80, acct="660101", vdate=date(2025, 12, 31), vtype="转"),
        _line("CL", 80, acct="410301", vdate=date(2025, 12, 31), vtype="转", credit=True),
    ] + [_line(f"W{i}", 5 + i, acct="660101", vdate=date(2025, 12, 30)) for i in range(12)]
    plan = {"cutoff": CutoffParams(days_before=5, days_after=5), "key_cap": 0, "method": "random", "sample_size": 3}
    result, _ = await _run(lines, "I2-13-rows", codes=("6601",), **plan)
    cut = result.plan_resolved["cutoff"]
    assert cut["side"] == "pre" and cut["window"] == ["2025-12-26", "2025-12-31"]
    assert cut["closing_excluded"] == 1 and result.plan_resolved["population_count"] == 14
    assert len(result.items) == 3 and {it["why"] for it in result.items} == {"cutoff"}
    assert all(it["voucher_no"] not in ("OUT", "CL") for it in result.items)


_I2_SAVED = {"I2-13-sample-criteria": {"cutoffDate": "2025-11-30", "daysAfter": 9, "windowSide": "both"}}
_PRE_LINES = [_line(f"P{i}", 10 + i, acct="660101", vdate=date(2025, 11, 28)) for i in range(3)]


async def _cut(item_id, cutoff, saved=None):
    result, _ = await _run(list(_PRE_LINES), item_id, codes=("6601",), saved=saved, cutoff=cutoff,
                           key_cap=0, method="random", sample_size=1)
    return result.plan_resolved["cutoff"]


async def test_cutoff_only_days_given_keeps_saved_date_and_side():
    """只改天数：截止日、取侧、截止日后天数都用该表保存的，不按项目期末 / 模型默认值。"""
    cut = await _cut("I2-13-rows", CutoffParams(days_before=3), _I2_SAVED)
    assert (cut["date"], cut["side"], cut["window"]) == ("2025-11-30", "both", ["2025-11-27", "2025-12-09"])


async def test_cutoff_explicit_date_wins_over_saved():
    cut = await _cut("I2-13-rows", CutoffParams(cutoff_date=date(2025, 12, 15), days_before=3), _I2_SAVED)
    assert (cut["date"], cut["window"]) == ("2025-12-15", ["2025-12-12", "2025-12-24"])


async def test_cutoff_nothing_saved_uses_period_end_and_default_side():
    cut = await _cut("I2-13-rows", CutoffParams(days_before=3))
    assert (cut["date"], cut["side"], cut["window"]) == ("2025-12-31", "pre", ["2025-12-28", "2025-12-31"])


async def test_l8_saved_report_date_and_fixed_side_not_changed_by_plan():
    saved = {"L8-5-reportDate": "2025-12-20", "L8-5-cutoff-window": {"windowSide": "both", "daysAfter": 7}}
    cut = await _cut("L8-5-pre-period", CutoffParams(days_before=2, window_side="both"), saved)
    assert (cut["date"], cut["side"], cut["window"]) == ("2025-12-20", "pre", ["2025-12-18", "2025-12-20"])


async def test_post_table_without_post_ledger():
    result, snaps = await _run([_line(i, 10) for i in range(20)], "D2-vc-post-rows")
    assert result.status == "no_post_ledger" and result.items == [] and snaps == 0
    assert post_ledger_status("post", "", False) == "no_post_ledger"
    assert post_ledger_status("cutoff", "pre", False) == ""


async def test_anchored_without_party_is_empty():
    result, snaps = await _run([_line(i, 10, acct="122101") for i in range(20)], "K3-5-row-vouchers",
                               codes=("1221",))
    assert result.status == "no_anchor_party" and result.items == [] and snaps == 0


def test_cutoff_window_sides():
    params = CutoffParams(days_before=5, days_after=3)
    assert cutoff_window(_END, params, "pre") == (date(2025, 12, 26), _END)
    assert cutoff_window(_END, params, "post") == (date(2026, 1, 1), date(2026, 1, 3))
    assert cutoff_window(_END, params, "both") == (date(2025, 12, 26), date(2026, 1, 3))


@pytest.mark.parametrize("field,value", [("sample_size", 201), ("key_cap", 101), ("key_ratio", 0)])
def test_plan_validation(field, value):
    with pytest.raises(ValueError):
        SamplingPlan(**{field: value})


@settings(max_examples=5, deadline=None)
@given(st.lists(st.integers(min_value=1, max_value=5000), min_size=11, max_size=40),
       st.integers(min_value=1, max_value=4000), st.integers(min_value=0, max_value=20),
       st.sampled_from(["random", "mus"]))
def test_property_segments_disjoint_and_count(amounts, pm, size, method):
    """Property：关键项目全部 ≥ 阈值、代表性样本全部 < 阈值、指纹不重复，代表性样本笔数 = min(设定, 剩余总体)。
    **Validates: Requirements 3.1, 2.3**"""
    # 不用 asyncio.run：它结束时把当前事件循环置空，后面用 get_event_loop() 的旧测试会报错
    loop = asyncio.new_event_loop()
    try:
        result, _ = loop.run_until_complete(_run([_line(i, a) for i, a in enumerate(amounts)], pm=pm * 2,
                                                 method=method, sample_size=size))
    finally:
        loop.close()
    r = result.plan_resolved
    threshold = Decimal(r["threshold"])
    key = [it for it in result.items if it["why"] == "key"]
    rest = [it for it in result.items if it["why"] != "key"]
    assert all(_mag(it) >= threshold for it in key) and all(_mag(it) < threshold for it in rest)
    assert len({it["line_fp"] for it in result.items}) == len(result.items)
    rest_rows = sum(1 for a in amounts if a < threshold)
    assert len(rest) == min(size, rest_rows) == r["sample_size_used"]
    assert r["key_taken"] <= 20 and r["key_unchecked"] == r["key_hits"] - r["key_taken"]
