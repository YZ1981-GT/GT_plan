"""一键抽凭后端接线（spec voucher-sampling-subject-rules 任务 5）。

- 统一笔数：与改前同一组 voucher_extract 调用、同一后处理（R3.3）；F2-33 / F2-34 除外——它们的方向在任务 1
  写进了 side（R1.2 缺陷修复），统一笔数方式也按方向抽，样本本就该变。
- 参数越界 422 中文说明（R2.7）；上次参数回显（ADR-5）；期后表不可选（R3.4）。
- 确认写入按预检指纹取回、与预检逐笔相同；换账套 / 分录不在了拒写（ADR-10）。
"""

from __future__ import annotations

import json
import random
import uuid
from contextlib import ExitStack
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler

from app.core.database import get_db
from app.deps import get_current_user
from app.middleware.error_handler import validation_exception_handler
from app.models.audit_platform_models import TbLedger, WorkpaperExtractionLog
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.routers import voucher_sampling_batch as batch
from app.services import voucher_sampling_batch_plan as bp
from app.services.ledger_sampling_service import _ledger_row_to_item, enrich_voucher_context
from app.services.voucher_sampling_batch import BATCH_TARGETS, select_samples, target_by_item
from app.services.voucher_sampling_plan import SamplingPlan
from tests import test_voucher_sampling_plan as plan_t

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

PID = uuid.uuid4()
WP = uuid.uuid4()
END = date(2025, 12, 31)
# 任务 1 才把方向写进 side 的两张表：统一笔数方式下样本按设计改变，不参与「与改前一致」
SIDE_FIXED_IN_TASK1 = {"F2-33-rows", "F2-34-rows"}


# ─── 统一笔数：与改前一致 ────────────────────────────────────────────────────


def _legacy_filters(target, codes, end, *, post=False):
    """改前 `_process_target` 用的序时账条件（冻结副本，HEAD 的 extract_filters）。"""
    filters = {"account_codes": list(codes)}
    if target.side in ("debit", "credit"):
        filters["direction_filter"] = target.side
    if (post or target.period == "post") and end is not None:
        filters["date_from"] = (end + timedelta(days=1)).isoformat()
        filters["date_to"] = (end + timedelta(days=90)).isoformat()
    return filters


def _fake_extract(seed: int, calls: list, tags: list | None = None):
    """同条件同种子出同一批样本（模拟 voucher_extract 的可重现性），跨期、借贷都有。

    ``cutoff_item_id``（截止表另排除页面截止已抽，任务 7）只影响已抽排除、不是取数条件：单独记进 ``tags``。
    """
    async def extract(filters, mode):
        filters = dict(filters)
        tag = filters.pop("cutoff_item_id", None)
        if tags is not None:
            tags.append(tag)
        calls.append((json.dumps(filters, sort_keys=True), mode))
        rng = random.Random(f"{seed}|{json.dumps(filters, sort_keys=True)}|{mode}")
        items = []
        for n in range(6):
            day = END + timedelta(days=rng.randint(-40, 40))
            credit = rng.random() < 0.5
            amount = str(rng.randint(1, 9999))
            items.append({"voucher_date": day.isoformat(), "voucher_no": f"记-{n}", "line_fp": f"fp-{rng.random()}",
                          "debit_amount": None if credit else amount, "credit_amount": amount if credit else None})
        items.append(dict(items[0]))  # 期后段与本期段重复的分录只留一次
        return {"items": items, "stats": {"population_count": 40}, "cross_workpaper_duplicates": []}
    return extract


async def _legacy_run(target, codes, end, final_mode, extract):
    mode = "full_minus_interim" if target.period == "post" else final_mode
    extracted = await extract(_legacy_filters(target, codes, end), mode)
    items = list(extracted["items"])
    population = extracted["stats"]["population_count"]
    if (target.post_key or target.shape == "g6_rows") and end is not None:
        post = await extract(_legacy_filters(target, codes, end, post=True), "full_minus_interim")
        seen = {it.get("line_fp") for it in items if it.get("line_fp")}
        items += [it for it in post["items"] if not it.get("line_fp") or it["line_fp"] not in seen]
        population += post["stats"]["population_count"]
    return select_samples(items, target.side, target.period, str(end)[:10]), population


@pytest.mark.asyncio
@pytest.mark.parametrize("final_mode", [None, "remaining"])
async def test_uniform_mode_same_calls_and_samples_as_before(final_mode):
    checked = 0
    for target in BATCH_TARGETS:
        if target.item_id in SIDE_FIXED_IN_TASK1:
            continue
        old_calls, new_calls, tags = [], [], []
        old_items, old_pop = await _legacy_run(target, ["1122"], END, final_mode, _fake_extract(7, old_calls))
        ex = await bp.uniform_extract(target, ["1122"], END, final_mode, _fake_extract(7, new_calls, tags))
        assert new_calls == old_calls, target.item_id
        assert set(tags) == {target.item_id if target.kind == "cutoff" else None}, target.item_id
        assert ex.items == old_items and ex.population == old_pop, target.item_id
        checked += 1
    assert checked == len(BATCH_TARGETS) - len(SIDE_FIXED_IN_TASK1)


# ─── 参数越界 422 中文说明 ──────────────────────────────────────────────────


def _client():
    app = FastAPI()
    app.include_router(batch.router)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    async def _db():
        yield None

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid.uuid4())
    return TestClient(app)


@pytest.mark.parametrize(("plan", "text"), [
    ({"sample_size": 201}, "代表性样本笔数须在 0~200 之间"),
    ({"key_cap": 101}, "关键项目上限笔数须在 0~100 之间"),
    ({"key_ratio": 0.005}, "关键项目阈值系数须在 1%~100% 之间"),
    ({"cutoff": {"days_before": 61}}, "截止日前天数须在 1~60 之间"),
    ({"cutoff": {"days_after": 0}}, "截止日后天数须在 1~60 之间"),
])
@pytest.mark.parametrize("where", ["batch", "target"])
def test_out_of_range_plan_is_422_with_chinese_reason(plan, text, where):
    target = {"item_id": "D1-sampling-vouching-rows", "wp_id": str(uuid.uuid4()), "random_seed": 1}
    body = {"operation_id": str(uuid.uuid4()), "preview": True, "targets": [target]}
    if where == "batch":
        body["plan"] = plan
    else:
        target["plan"] = plan
    response = _client().post(f"/api/projects/{PID}/sampling/batch-jobs", json=body)
    assert response.status_code == 422
    assert text in json.dumps(response.json(), ensure_ascii=False)


@pytest.mark.asyncio
async def test_shared_plan_goes_to_targets_and_target_plan_wins(monkeypatch):
    enqueue = AsyncMock(return_value={"job_id": "j"})
    monkeypatch.setattr(batch.sampling_jobs, "enqueue", enqueue)
    own = SamplingPlan(mode="custom", sample_size=3)
    body = batch.BatchJobRequest(operation_id=uuid.uuid4(), preview=True, plan=SamplingPlan(risk="high"), targets=[
        batch.BatchRunRequest(item_id="D1-sampling-vouching-rows", wp_id=uuid.uuid4(), random_seed=1),
        batch.BatchRunRequest(item_id="D5-2-rows", wp_id=uuid.uuid4(), random_seed=2, plan=own),
    ])
    await batch.submit_batch(PID, body, None, SimpleNamespace(id=uuid.uuid4()))
    targets = enqueue.await_args.args[4]
    assert targets[0]["plan"]["risk"] == "high" and targets[1]["plan"]["sample_size"] == 3
    assert targets[1]["plan"]["mode"] == "custom"


# ─── 列表：上次参数、期后表不可选 ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_last_plan_is_latest_not_undone_batch_log_per_table():
    engine, factory = await plan_t._session_factory()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: WorkpaperExtractionLog.__table__.create(c))
        other_wp = uuid.uuid4()

        def log(wp, item, plan, minutes, *, undone=False, source="batch"):
            criteria = {"item_id": item, "source": source, **({"plan": plan} if plan is not None else {})}
            return WorkpaperExtractionLog(
                id=uuid.uuid4(), project_id=PID, workpaper_id=wp, user_id=uuid.uuid4(),
                extraction_type="voucher_sampling", extraction_criteria=criteria, total_matched=1,
                filled_count=1, fill_mode="append", is_undone=undone,
                created_at=datetime(2026, 1, 1) + timedelta(minutes=minutes))

        async with factory() as db:
            db.add_all([
                log(WP, "K1-12-voucher-check", {"risk": "low"}, 1),
                log(WP, "K1-12-voucher-check", {"risk": "high", "sample_size": 9}, 2),
                log(WP, "K1-12-voucher-check", {"risk": "medium"}, 3, undone=True),
                log(WP, "K1-12-voucher-check", {"risk": "medium"}, 4, source="page"),
                log(other_wp, "K1-12-voucher-check", None, 5),
            ])
            await db.flush()
            plans = await bp.last_plans(db, PID)
        assert plans[(str(WP), "K1-12-voucher-check")] == {"risk": "high", "sample_size": 9}
        assert plans[(str(other_wp), "K1-12-voucher-check")] is None  # 上次是统一笔数：没有 plan
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_list_returns_rule_defaults_last_plan_and_blocks_post_tables(monkeypatch):
    rows = [{"wp_code": "D2", "wp_id": str(WP), "wp_name": "应收账款"},
            {"wp_code": "I2", "wp_id": str(uuid.uuid4()), "wp_name": "研发费用"}]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        mappings=lambda: SimpleNamespace(all=lambda: rows))))
    monkeypatch.setattr(batch, "assert_project_permission", AsyncMock())
    monkeypatch.setattr(batch.sampling_jobs, "latest", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "load_project_audit_phase", AsyncMock(return_value=SimpleNamespace(
        audit_year=2025, phase="preliminary", audit_period_end=END)))
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "_project_codes", AsyncMock(return_value=["6602"]))
    monkeypatch.setattr(bp, "last_plans", AsyncMock(return_value={(str(WP), "D2-vc-current-rows"): {"risk": "low"}}))
    has_post = AsyncMock(return_value=False)
    monkeypatch.setattr(bp, "has_post_ledger", has_post)
    from app.services import voucher_sampling_cutoff_params as cp
    monkeypatch.setattr(cp, "_stored_value", AsyncMock(return_value=None))
    monkeypatch.setattr(cp, "project_period_end", AsyncMock(return_value=END))
    class _Nested:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    db.begin_nested = lambda: _Nested()
    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid.uuid4()))
    by_item = {r["item_id"]: r for r in result["targets"]}
    cur, post = by_item["D2-vc-current-rows"], by_item["D2-vc-post-rows"]
    assert cur["ready"] is True and cur["last_plan"] == {"risk": "low"}
    assert cur["rule"] == {"kind": "detail", "label": "细节测试"} and cur["defaults"]["method"] == "mus"
    assert "sample_size_used" not in cur and cur["defaults"]["sample_size"] is None  # 列表不算默认笔数（ADR-2）
    assert post["population_status"] == "no_post_ledger" and post["ready"] is False
    assert post["rule"]["label"] == "期后测试" and post["last_plan"] is None
    assert post["population_status_label"] == "需导入期后序时账"
    # 截止表：参数按页面保存读（没保存给默认 5/5 与该表默认取侧）；单据到账那张取期后段，同样不可选
    pre, after = by_item["I2-13-rows"], by_item["I2-14-rows"]
    assert pre["cutoff_params"]["days_before"] == 5 and pre["cutoff_params"]["window_side"] == "pre"
    assert pre["ready"] is True and pre["post_data"] is None
    assert after["cutoff_params"]["window_side"] == "post" and after["population_status"] == "no_post_ledger"
    assert has_post.await_count == 1  # 同一日期只查一次
    assert result["rules"]["version"]


# ─── 确认写入：按预检指纹取回 ────────────────────────────────────────────────


async def _ledger_world(factory, lines):
    async with factory() as db:
        db.add(LedgerDataset(id=plan_t._DS, project_id=plan_t._PID, year=2025, status=DatasetStatus.active,
                             source_type="import", activated_at=datetime(2026, 1, 1)))
        db.add_all(lines)
        await db.commit()


async def _fingerprints(db, lines):
    items = [_ledger_row_to_item(line) for line in lines]
    return [it["line_fp"] for it in await enrich_voucher_context(db, plan_t._PID, 2025, items)]


@pytest.mark.asyncio
async def test_confirm_fetches_exactly_the_preview_lines_and_rejects_changes():
    engine, factory = await plan_t._session_factory()
    try:
        lines = [plan_t._line(f"V{i}", 100 + i) for i in range(6)]
        await _ledger_world(factory, lines)
        async with factory() as db:
            fps = await _fingerprints(db, lines)
            chosen = [fps[4], fps[1], fps[3]]
            ref = bp.PreviewRef(line_fps=chosen, line_reasons=["key", "mus", None], dataset_id=str(plan_t._DS))
            items = await bp.fetch_preview_lines(db, plan_t._PID, 2025, ref)
            assert [it["line_fp"] for it in items] == chosen  # 逐笔相同、顺序与预检一致
            assert [it["voucher_no"] for it in items] == ["V4", "V1", "V3"]
            assert [it.get("why") for it in items] == ["key", "mus", None]
            with pytest.raises(bp.PreviewStale, match="换版本"):
                await bp.fetch_preview_lines(db, plan_t._PID, 2025, ref.model_copy(update={"dataset_id": "x"}))
            await db.execute(sa.update(TbLedger).where(TbLedger.id == lines[1].id).values(is_deleted=True))
            with pytest.raises(bp.PreviewStale, match="1 笔已不存在"):
                await bp.fetch_preview_lines(db, plan_t._PID, 2025, ref)
    finally:
        await engine.dispose()


def _target_db(*extra):
    return SimpleNamespace(execute=AsyncMock(side_effect=[
        Mock(first=lambda: (2025, END)), Mock(first=lambda: (str(WP),)), *extra]), begin_nested=AsyncMock())


def _item(no, fp):
    return {"voucher_no": no, "voucher_date": "2025-06-01", "debit_amount": "10", "credit_amount": None,
            "line_fp": fp, "voucher_key": f"k-{no}", "summary": "测试"}


@pytest.mark.asyncio
async def test_confirm_writes_preview_samples_without_reextracting(monkeypatch):
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    monkeypatch.setattr(batch, "project_phase", AsyncMock(return_value="preliminary"))
    monkeypatch.setattr(batch.VersionTrailService, "create_snapshot_fire_and_forget", AsyncMock())
    extract = AsyncMock(side_effect=AssertionError("确认写入不应重抽"))
    monkeypatch.setattr(batch, "voucher_extract", extract)
    fetched = [_item("记-1", "fa"), _item("记-2", "fb")]
    fetch = AsyncMock(return_value=fetched)
    monkeypatch.setattr(bp, "fetch_preview_lines", fetch)
    fill = AsyncMock(return_value={"batch_id": str(uuid.uuid4())})
    monkeypatch.setattr(batch, "stage_cutoff_fill", fill)
    writer = SimpleNamespace(upsert=AsyncMock())
    monkeypatch.setattr(batch.ChecklistResponseWriter, "for_workpaper", AsyncMock(return_value=writer))
    plan = SamplingPlan(risk="high")
    ref = bp.PreviewRef(line_fps=["fa", "fb"], line_reasons=["key", "mus"], dataset_id="ds", seed=5,
                        population_count=30, plan_resolved={"kind": "detail", "method": "mus"})
    body = batch.BatchRunRequest(item_id="D1-sampling-vouching-rows", wp_id=WP, random_seed=5, plan=plan,
                                 preview_ref=ref)
    db = _target_db(Mock(), Mock(first=lambda: None), Mock(scalar=lambda: None))  # FOR UPDATE；读原表；读方法学
    result = await batch._process_target(PID, body, db, SimpleNamespace(id=uuid.uuid4()), preview=False)
    assert result["ok"] and result["sample_count"] == 2 and result["population_count"] == 30
    extract.assert_not_awaited()
    # 方法学条读的条目也写了：本次方法、总体、种子（R6.1）
    m_call = writer.upsert.await_args_list[-1]
    assert m_call.args[0] == "D1-sampling-methodology"
    methodology = json.loads(m_call.kwargs["remark"])
    assert methodology["samplingMethod"] == "mus" and methodology["populationCount"] == 30
    assert methodology["sampleSize"] == 2 and methodology["randomSeed"] == "5" and methodology["datasetId"] == "ds"
    assert methodology["tables"][0]["itemId"] == "D1-sampling-vouching-rows"
    request = fill.await_args.args[1]
    assert request.filled_line_fps == ["fa", "fb"]
    criteria = request.extraction_criteria
    assert criteria["plan"]["risk"] == "high" and criteria["plan_resolved"] == {"kind": "detail", "method": "mus"}
    assert criteria["random_seed"] == 5 and criteria["sampling_method"] == "mus"
    # 预检后账套换了版本：这张表不写
    fetch.side_effect = bp.PreviewStale("预检后账套已换版本，这张表未写入，请重新预检")
    fill.reset_mock()
    with pytest.raises(batch.HTTPException) as stale:
        await batch._process_target(PID, body, _target_db(Mock()), SimpleNamespace(id=uuid.uuid4()), preview=False)
    assert stale.value.status_code == 409 and "重新预检" in stale.value.detail
    fill.assert_not_awaited()


@pytest.mark.asyncio
async def test_preview_result_carries_plan_samples_seed_and_fingerprints(monkeypatch):
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    monkeypatch.setattr(batch, "project_phase", AsyncMock(return_value="preliminary"))
    items = [dict(_item(f"记-{n}", f"fp{n}"), why="key" if n == 0 else "mus") for n in range(3)]
    planned = AsyncMock(return_value=bp.Extracted(
        items, 50, {"dataset_id": "ds-9"}, [{"voucher_key": "k-记-1", "wp_codes": ["K1"]}],
        plan_resolved={"kind": "detail", "method": "mus", "threshold": "500.00"}, seed=11))
    monkeypatch.setattr(bp, "planned_extract", planned)
    body = batch.BatchRunRequest(item_id="D1-sampling-vouching-rows", wp_id=WP, random_seed=11,
                                 plan=SamplingPlan())
    result = await batch._process_target(PID, body, _target_db(Mock(first=lambda: None)),
                                         SimpleNamespace(id=uuid.uuid4()), preview=True)
    assert result["plan_resolved"]["threshold"] == "500.00" and result["seed"] == 11
    assert result["line_fps"] == ["fp0", "fp1", "fp2"] and result["dataset_id"] == "ds-9"
    assert [s["reason"] for s in result["samples"]] == ["key", "mus", "mus"]
    assert result["samples"][1]["other_wp_codes"] == ["K1"] and result["samples"][0]["side"] == "debit"
    assert result["samples"][0]["amount"] == "10"
    assert bp.preview_ref_of(result)["line_reasons"] == ["key", "mus", "mus"]


@pytest.mark.asyncio
async def test_planned_extract_post_pass_merges_and_snapshots_once():
    """K1 有期后区：本期与期后各一次 run_plan，合并去重，表内只建一次自动快照。"""
    engine, factory = await plan_t._session_factory()
    try:
        lines = [plan_t._line(f"C{i}", 20 + i) for i in range(15)] + \
            [plan_t._line(f"P{i}", 30 + i, vdate=date(2026, 1, 15)) for i in range(15)]
        async with factory() as db:
            db.add(LedgerDataset(id=plan_t._DS, project_id=plan_t._PID, year=2025, status=DatasetStatus.active,
                                 source_type="import", activated_at=datetime(2026, 1, 1)))
            db.add_all(lines)
            await db.flush()
            with ExitStack() as stack:
                snap = plan_t._patches(stack)
                ex = await bp.planned_extract(
                    db=db, project_id=plan_t._PID, year=2025, target=target_by_item("K1-12-voucher-check"),
                    plan=SamplingPlan(method="random", sample_size=3, key_cap=0), account_codes=["1122"],
                    period_end=END, final_mode=None, seed=3, anchors=None,
                    extract=plan_t.make_extract(plan_t._PID, db, plan_t._User(), wp_id=plan_t._WP, year=2025),
                    wp_id=plan_t._WP)
        dates = sorted(it["voucher_date"] for it in ex.items)
        assert len(ex.items) == 6 and dates[0] < "2026" and dates[-1] > "2026"
        assert ex.population == 30 and ex.plan_resolved["post_pass"]["population_count"] == 15
        assert snap.await_count == 1 and ex.seed == 3
    finally:
        await engine.dispose()


def test_preview_ref_skipped_when_fingerprints_incomplete():
    assert bp.preview_ref_of({"line_fps": None, "sample_count": 2}) is None
    assert bp.preview_ref_of({"line_fps": ["a"], "sample_count": 2}) is None
    ref = bp.preview_ref_of({"line_fps": ["a"], "sample_count": 1, "seed": 4, "dataset_id": "d"})
    assert ref["line_fps"] == ["a"] and ref["seed"] == 4 and ref["dataset_id"] == "d"
