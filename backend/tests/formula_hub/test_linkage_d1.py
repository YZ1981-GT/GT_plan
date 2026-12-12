"""D1 审定表 ← 明细表关联（spec formula-hub-data-chain-closure R5，D 循环 D1）。

- 对拍：``fixtures/d1_adjudication_sync_parity.json`` 由前端 vitest 用真函数生成，本文件断言 Python 逐值相等。
- 落库：只写变化的条目；人工覆盖格不动；明细缺失时落四表种子（已有条目不动）；CAS 冲突不写。
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import linkage_d1 as d1
from app.services.formula_hub import table_linkage as tl

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d1_adjudication_sync_parity.json"
CASES = json.loads(FIXTURE.read_text("utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_parity_with_frontend(case):
    responses = case["responses"]
    expected = case["expected"]
    assert d1.read_categories(responses) == expected["categories"]
    assert d1.read_category_amounts(responses) == expected["gross"]
    assert d1.read_bad_debt_by_note_type(responses) == expected["bd"]
    # D1-4「按票据种类小计」= Σ 明细行按票据种类（与前端 deriveD1NoteTypeRows 逐值一致）
    derived = d1.derive_note_type_rows(responses)
    assert {**{k: v for k, v in derived.items() if k != "has_detail"}, "hasDetail": derived["has_detail"]} == expected["noteType"]
    out = d1.sync_derived_into_rows(responses)
    assert (None if out is None else json.loads(out)) == expected["synced"]
    # 审定表三区块（附注主表推送 / 披露表主表的取数）同步前后都与前端 readD1AdjudicationTotals 一致
    keys = ("gross", "provision", "grossTotal", "provisionTotal", "hasData")
    assert {k: dx.adjudication_totals(responses)[k] for k in keys} == expected["totals"]
    after = dict(responses) if out is None else {**responses, "D1-adj-rows": {"remark": out, "conclusion": None}}
    assert {k: dx.adjudication_totals(after)[k] for k in keys} == expected["totalsAfterSync"]


def test_fixture_covers_required_shapes():
    names = {c["name"] for c in CASES}
    assert {"fresh_creates_dynamic_rows", "idempotent_after_sync", "legacy_per_cell_values_kept",
            "four_states_and_foreign_rows", "dirty_values", "float_noise_within_tolerance",
            "manual_provision_without_upstream", "no_detail"} <= names


def test_registry_routes_d1_to_handler():
    entry = tl.load_registry()["D1"]
    assert tl._handler(entry["handler"]) is d1.link_d1
    assert tl.audited_items(entry) == ["D1-adj-rows"]


# ── 落库（假会话，换掉下一层：读取 / 种子 / CAS 写入方） ───────────────────────


class _Savepoint:
    def __init__(self, log):
        self.log = log

    async def rollback(self):
        self.log.append("rollback")

    async def commit(self):
        self.log.append("commit")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Db:
    def __init__(self):
        self.log: list[str] = []

    async def begin_nested(self):
        return _Savepoint(self.log)


def _fresh_responses():
    return {k: {**v, "version": "v1"} for k, v in CASES[0]["responses"].items()}


@pytest.fixture
def patched(monkeypatch):
    state = {"responses": _fresh_responses(), "applied": [], "seed": {}, "conflict": False}

    async def read(db, wp_id):
        return state["responses"]

    async def seed(db, pid, year, wp_id, responses):
        return dict(state["seed"]), None

    async def prov(*args, **kwargs):
        state["prov"] = args

    from app.services.formula_runtime.adapters import workpaper as wp_adapter

    class _Adapter:
        def __init__(self, db):
            pass

        async def apply_many(self, mutations):
            if state["conflict"]:
                raise wp_adapter.VersionConflict(mutations[0].target, "a", "b")
            state["applied"].extend(mutations)

    async def groups(db, pid, year):
        return list(state["groups"])

    from app.services.formula_hub import d1_adjustment_bringin as bringin

    state["groups"] = []
    monkeypatch.setattr(bringin, "load_approved_groups", groups)
    monkeypatch.setattr(d1, "_read_responses", read)
    monkeypatch.setattr(d1, "_seed_missing_details", seed)
    monkeypatch.setattr(d1, "_save_provenance", prov)
    monkeypatch.setattr(wp_adapter, "WorkpaperMutationAdapter", _Adapter)
    return state


@pytest.mark.asyncio
async def test_link_writes_adj_rows_once_then_unchanged(patched):
    pid, wp = uuid.uuid4(), uuid.uuid4()
    res = await d1.link_d1(_Db(), pid, 2025, wp)
    # D1-4 有明细金额 ⇒ 按票据种类小计（明细行求和）一并写回，与前端派生逐值一致
    assert res["status"] == "linked" and res["written"] == ["D1-bd-notetype-rows", "D1-adj-rows"]
    assert res["added_rows"] == len(CASES[0]["expected"]["synced"]) == 6
    by_item = {m.target.locator["item"]: m for m in patched["applied"]}
    notetype = by_item["D1-bd-notetype-rows"]
    assert notetype.before_value is None
    assert json.loads(notetype.after_value) == json.loads(
        d1.serialize_note_type_rows(CASES[0]["expected"]["noteType"]["rows"]))
    mutation = by_item["D1-adj-rows"]
    assert mutation.before_value is None
    assert json.loads(mutation.after_value) == CASES[0]["expected"]["synced"]

    patched["responses"]["D1-bd-notetype-rows"] = {"remark": notetype.after_value, "conclusion": None, "version": "v2"}
    patched["responses"]["D1-adj-rows"] = {"remark": mutation.after_value, "conclusion": None, "version": "v2"}
    patched["applied"].clear()
    again = await d1.link_d1(_Db(), pid, 2025, wp)
    assert again["status"] == "unchanged" and patched["applied"] == []
    # 每次关联都写值来源（formula-hub §8.6），参数是本底稿与关联后的内容
    assert patched["prov"][3] == wp and "D1-adj-rows" in patched["prov"][4]


@pytest.mark.asyncio
async def test_link_seeds_missing_details_before_sync(patched):
    patched["responses"] = {}
    patched["seed"] = {"D1-cat-rows": CASES[0]["responses"]["D1-cat-rows"]["remark"]}
    res = await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    assert res["seeded"] == ["D1-cat-rows"]
    assert [m.target.locator["item"] for m in patched["applied"]] == ["D1-cat-rows", "D1-adj-rows"]


@pytest.mark.asyncio
async def test_link_skips_without_detail_and_reports_conflict(patched):
    patched["responses"] = {}
    assert (await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4()))["status"] == "skipped"
    patched["responses"] = _fresh_responses()
    patched["conflict"] = True
    db = _Db()
    res = await d1.link_d1(db, uuid.uuid4(), 2025, uuid.uuid4())
    # 首个被写条目（按票据种类小计）版本冲突 ⇒ 整批回滚，原因点名该条目
    assert res["status"] == "conflict" and "D1-bd-notetype-rows" in res["reason"] and db.log == ["rollback"]


@pytest.mark.asyncio
async def test_link_does_not_write_notetype_without_detail_amounts(patched):
    responses = _fresh_responses()
    for key in ("D1-bd-portfolio-rows", "D1-bd-individual-rows"):
        responses.pop(key, None)
    patched["responses"] = responses
    res = await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    assert "D1-bd-notetype-rows" not in res.get("written", [])
    assert all(m.target.locator["item"] != "D1-bd-notetype-rows" for m in patched["applied"])


# ── 已审批调整 → 审定表（d1_adjustment_bringin） ─────────────────────────────

from app.services.formula_hub import d1_adjustment_bringin as bringin  # noqa: E402


def _bank_only():
    return {"D1-cat-rows": {"remark": json.dumps([{"rowId": "fixed-bank", "category": "银行承兑汇票",
                                                   "priorUnadjusted": 100, "currentIncrease": 50}]), "conclusion": None}}


def test_bringin_single_category_applies_and_ledgers():
    responses = _bank_only()
    synced = d1.sync_derived_into_rows(responses)
    responses["D1-adj-rows"] = {"remark": synced, "conclusion": None}
    deltas, ledger, results = bringin.plan(responses, [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}])
    assert deltas == {"gross-bank": {"current-aje": 30.0}}
    assert {k: ledger["g1"][k] for k in ("by", "rowKey", "field", "type", "amount")} == {
        "by": "backend", "rowKey": "gross-bank", "field": "current-aje", "type": "aje", "amount": 30.0}
    assert ledger["g1"]["parts"] == [{"rowKey": "gross-bank", "field": "current-aje", "amount": 30.0}]
    raw = bringin.apply_deltas(responses, deltas)
    row = next(r for r in json.loads(raw) if r["rowId"] == "gross-bank")
    assert row["current-aje"] == 30
    # 带入后审定表期末审定 = 150 + 30，且再跑同步不冲掉（逐格四态 = 人工覆盖）
    after = {**responses, "D1-adj-rows": {"remark": raw, "conclusion": None},
             bringin.LEDGER_KEY: {"remark": json.dumps(ledger), "conclusion": None}}
    assert dx.adjudication_totals(after)["gross"]["bank"]["currentAudited"] == 180
    resynced = d1.sync_derived_into_rows(after)
    final = {**after, "D1-adj-rows": {"remark": resynced or raw, "conclusion": None}}
    assert dx.adjudication_totals(final)["gross"]["bank"]["currentAudited"] == 180
    # 已在台账：不重复带入
    assert bringin.plan(final, [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}])[0] == {}


def test_bringin_reverts_revoked_and_respects_manual_ledger():
    responses = _bank_only()
    responses[bringin.LEDGER_KEY] = {"remark": json.dumps({
        "g1": {"by": "backend", "rowKey": "gross-bank", "field": "current-aje", "type": "aje", "amount": 30},
        "g2": {"by": "manual", "allocations": [{"rowKey": "gross-bank", "aje": 5, "rje": 0}]},
    }), "conclusion": None}
    deltas, ledger, results = bringin.plan(responses, [{"group_id": "g2", "type": "aje", "net": 5.0, "names": []}])
    assert deltas == {"gross-bank": {"current-aje": -30.0}} and set(ledger) == {"g2", bringin.CELLS_KEY}
    assert ledger[bringin.CELLS_KEY] == {"gross-bank|current-aje": [0, -30.0]}
    assert [r["status"] for r in results] == ["reverted"]


def test_bringin_skips_ambiguous_and_detail_adjusted():
    two = {"D1-cat-rows": {"remark": json.dumps([
        {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 100},
        {"rowId": "fixed-commercial", "category": "商业承兑汇票", "priorUnadjusted": 50, "currentAje": 4},
    ]), "conclusion": None}}
    _, _, results = bringin.plan(two, [{"group_id": "g1", "type": "aje", "net": 9.0, "names": ["应收票据"]}])
    assert results[0]["status"] == "skipped" and "手工分配" in results[0]["reason"]
    deltas, _, results = bringin.plan(two, [{"group_id": "g2", "type": "aje", "net": 9.0, "names": ["应收票据-银行承兑"]}])
    assert deltas == {"gross-bank": {"current-aje": 9.0}}
    _, _, results = bringin.plan(two, [{"group_id": "g3", "type": "aje", "net": 9.0, "names": ["应收票据-商业承兑"]}])
    assert results[0]["status"] == "skipped" and "D1-2" in results[0]["reason"]


@pytest.mark.asyncio
async def test_link_brings_in_approved_adjustment(patched):
    patched["responses"] = {k: {**v, "version": "v1"} for k, v in _bank_only().items()}
    patched["groups"] = [{"group_id": "g1", "type": "rje", "net": -12.0, "names": []}]
    res = await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    assert res["written"] == ["D1-adj-rows", bringin.LEDGER_KEY]
    assert res["adjustments"][0]["status"] == "applied"
    rows = json.loads(patched["applied"][0].after_value)
    assert next(r for r in rows if r["rowId"] == "gross-bank")["current-rje"] == -12


# ── 四表种子跟随（复盘二 缺陷 1：种子落库后四表重导不再跟随） ──────────────────


def _seed_rows(prior):
    return json.dumps([{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": prior,
                        "currentIncrease": 0, "currentDecrease": 0}], ensure_ascii=False)


def _resp(**items):
    return {k: {"remark": v, "conclusion": None} for k, v in items.items()}


def test_seed_writes_absent_and_blank_skeleton_and_records_meta():
    writes, meta = d1.plan_seed({}, {"D1-cat-rows": _seed_rows(100)})
    assert writes == {"D1-cat-rows": _seed_rows(100)} and meta["D1-cat-rows"] == d1.seed_canonical(_seed_rows(100))
    skeleton = json.dumps([{"rowId": "fixed-portfolio", "priorUnadjusted": 0}])
    writes, _ = d1.plan_seed(_resp(**{"D1-bd-portfolio-rows": skeleton}), {"D1-bd-portfolio-rows": _seed_rows(7)})
    assert writes == {"D1-bd-portfolio-rows": _seed_rows(7)}


def test_seed_follows_tb_until_user_edits():
    meta = json.dumps({"D1-cat-rows": d1.seed_canonical(_seed_rows(100))})
    # 现值 = 上次种子（前端重存时多了零字段、换了字段顺序也算同一份）→ 四表重导后换新种子
    resaved = json.dumps([{"currentDecrease": 0, "priorUnadjusted": 100.0, "rowId": "fixed-bank",
                           "category": "银行承兑汇票", "currentAje": 0}], ensure_ascii=False)
    responses = _resp(**{"D1-cat-rows": resaved, d1.SEED_META_KEY: meta})
    writes, new_meta = d1.plan_seed(responses, {"D1-cat-rows": _seed_rows(250)})
    assert writes == {"D1-cat-rows": _seed_rows(250)}
    assert new_meta["D1-cat-rows"] == d1.seed_canonical(_seed_rows(250))
    # 有人改过（现值 ≠ 上次种子）→ 不动
    edited = _resp(**{"D1-cat-rows": _seed_rows(120), d1.SEED_META_KEY: meta})
    assert d1.plan_seed(edited, {"D1-cat-rows": _seed_rows(250)}) == ({}, {"D1-cat-rows": d1.seed_canonical(_seed_rows(100))})
    # 没有种子记录的旧数据：与本次种子一致才记下（之后跟随），否则视为手工
    legacy = _resp(**{"D1-cat-rows": _seed_rows(250)})
    assert d1.plan_seed(legacy, {"D1-cat-rows": _seed_rows(250)}) == ({}, {"D1-cat-rows": d1.seed_canonical(_seed_rows(250))})
    assert d1.plan_seed(_resp(**{"D1-cat-rows": _seed_rows(9)}), {"D1-cat-rows": _seed_rows(250)}) == ({}, {})


@pytest.mark.asyncio
async def test_link_writes_seed_meta(patched, monkeypatch):
    patched["responses"] = {}

    async def seed(db, pid, year, wp_id, responses):
        return d1.plan_seed(responses, {"D1-cat-rows": CASES[0]["responses"]["D1-cat-rows"]["remark"]})

    monkeypatch.setattr(d1, "_seed_missing_details", seed)
    res = await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    assert res["written"][:2] == ["D1-cat-rows", d1.SEED_META_KEY]
    assert json.loads(patched["applied"][1].after_value) == {
        "D1-cat-rows": d1.seed_canonical(CASES[0]["responses"]["D1-cat-rows"]["remark"])}


# ── 旧页面整批保存冲掉后端带入的调整（复盘二 缺陷 2） ──────────────────────────


def _applied_state():
    """后端已把 g1（AJE 30）带入 gross-bank：返回 (带入后的 responses, 台账)。"""
    responses = _bank_only()
    responses["D1-adj-rows"] = {"remark": d1.sync_derived_into_rows(responses), "conclusion": None}
    deltas, ledger, _ = bringin.plan(responses, [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}])
    assert ledger[bringin.CELLS_KEY] == {"gross-bank|current-aje": [0, 30.0]}
    after = {**responses, "D1-adj-rows": {"remark": bringin.apply_deltas(responses, deltas), "conclusion": None},
             bringin.LEDGER_KEY: {"remark": json.dumps(ledger), "conclusion": None}}
    return after, responses["D1-adj-rows"]["remark"]


def _cell(responses, field="current-aje"):
    return next(r for r in d1.read_adj_rows(responses) if r["rowId"] == "gross-bank")[field]


def test_stale_page_overwrite_is_restored():
    after, stale_rows = _applied_state()
    g1 = [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}]
    assert bringin.plan(after, g1)[0] == {}  # 正常：不重复带入
    lost = {**after, "D1-adj-rows": {"remark": stale_rows, "conclusion": None}}  # 旧页面把带入前的行整批存回
    deltas, ledger, results = bringin.plan(lost, g1)
    assert deltas == {"gross-bank": {"current-aje": 30.0}}
    assert [r["status"] for r in results] == ["restored"]
    restored = {**lost, "D1-adj-rows": {"remark": bringin.apply_deltas(lost, deltas), "conclusion": None}}
    assert _cell(restored) == 30 and ledger[bringin.CELLS_KEY] == {"gross-bank|current-aje": [0, 30.0]}


def test_user_edit_after_bringin_is_accepted():
    after, _ = _applied_state()
    rows = d1.read_adj_rows(after)
    next(r for r in rows if r["rowId"] == "gross-bank")["current-aje"] = 45
    edited = {**after, "D1-adj-rows": {"remark": d1.serialize_rows(rows, after), "conclusion": None}}
    deltas, ledger, results = bringin.plan(edited, [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}])
    assert deltas == {} and results == [] and bringin.CELLS_KEY not in ledger


def test_ledger_cells_are_not_group_ids():
    after, _ = _applied_state()
    assert set(bringin.read_ledger(after)) == {"g1"}
    assert bringin.CELLS_KEY in bringin.read_ledger(after, with_cells=True)


# ── 关联写了审定表 ⇒ 排附注刷新（复盘二 缺陷 3） ───────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("status, expect", [("linked", True), ("unchanged", False), ("conflict", False)])
async def test_linkage_handlers_enqueue_note_refresh_only_when_linked(monkeypatch, status, expect):
    from types import SimpleNamespace

    import app.core.database as database
    from app.services.formula_push import triggers

    queued: list = []

    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def commit(self):
            return None

    async def fake_link(db, pid, year, code, *, wp_id=None, triggered_by=None):
        return {"wp_code": code, "status": status}

    async def fake_run(db, pid, year, *, codes=None, triggered_by=None):
        return {"results": [{"wp_code": c, "status": status} for c in codes]}

    async def fake_enqueue(pid, year, *, actor_id, source_event):
        queued.append(source_event)
        return True

    monkeypatch.setattr(database, "async_session", lambda: _Sess())
    monkeypatch.setattr(tl, "link_workpaper", fake_link)
    monkeypatch.setattr(tl, "run_linkage", fake_run)
    monkeypatch.setattr(triggers, "enqueue_note_refresh", fake_enqueue)
    pid = uuid.uuid4()
    await tl.on_workpaper_saved(SimpleNamespace(project_id=pid, year=2025, actor_id=None,
                                                extra={"wp_code": "D1-2", "wp_id": str(uuid.uuid4())}))
    await tl.on_adjustment_changed(SimpleNamespace(project_id=pid, year=2025, actor_id=None,
                                                   account_codes=["1121.01"], extra={}))
    assert queued == (["WORKPAPER_SAVED", "ADJUSTMENT_CHANGED"] if expect else [])


@pytest.mark.asyncio
async def test_linkage_handlers_notify_open_pages_after_commit(monkeypatch):
    """底稿保存 / 调整审批撤回触发的关联写了条目 ⇒ **提交之后**发 formula.pushed（开着的页面提示载入）。"""
    from types import SimpleNamespace

    import app.core.database as database
    from app.services import event_bus as eb
    from app.services.formula_push import triggers

    log: list = []

    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def commit(self):
            log.append("commit")

    wp = str(uuid.uuid4())

    async def fake_link(db, pid, year, code, *, wp_id=None, triggered_by=None):
        return {"wp_code": code, "status": "linked", "written": ["D1-adj-rows"], "wp_id": wp}

    async def fake_run(db, pid, year, *, codes=None, triggered_by=None):
        return {"results": [{"wp_code": "D2", "status": "unchanged", "written": ["D2-adj-central-applied"], "wp_id": wp}]}

    async def fake_enqueue(*_a, **_k):
        return True

    monkeypatch.setattr(database, "async_session", lambda: _Sess())
    monkeypatch.setattr(tl, "link_workpaper", fake_link)
    monkeypatch.setattr(tl, "run_linkage", fake_run)
    monkeypatch.setattr(triggers, "enqueue_note_refresh", fake_enqueue)
    monkeypatch.setattr(eb.event_bus, "broadcast_raw", lambda name, payload: log.append((name, payload["source"],
                                                                                        payload["changed_items"])))
    pid = uuid.uuid4()
    await tl.on_workpaper_saved(SimpleNamespace(project_id=pid, year=2025, actor_id=None,
                                                extra={"wp_code": "D1-2", "wp_id": wp}))
    await tl.on_adjustment_changed(SimpleNamespace(project_id=pid, year=2025, actor_id=None,
                                                   account_codes=["1122"], extra={}))
    assert log == ["commit", ("formula.pushed", "workpaper_saved", ["D1-adj-rows"]),
                   "commit", ("formula.pushed", "adjustment_changed", ["D2-adj-central-applied"])]


@pytest.mark.asyncio
async def test_link_bringin_then_rerun_is_unchanged(patched):
    """带入一次后再跑：台账（含写入检查点）不变 ⇒ 不重写任何条目。"""
    patched["responses"] = {k: {**v, "version": "v1"} for k, v in _bank_only().items()}
    patched["groups"] = [{"group_id": "g1", "type": "aje", "net": 30.0, "names": []}]
    await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    for m in patched["applied"]:
        patched["responses"][m.target.locator["item"]] = {"remark": m.after_value, "conclusion": None, "version": "v2"}
    patched["applied"].clear()
    again = await d1.link_d1(_Db(), uuid.uuid4(), 2025, uuid.uuid4())
    assert again["status"] == "unchanged" and patched["applied"] == []
