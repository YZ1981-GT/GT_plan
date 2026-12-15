"""D1 值来源链（spec formula-hub-data-chain-closure §8.6）：四表 → D1-2 / D1-4 → D1-1 审定表 ← 已审批调整 → 附注。

- 纯函数：明细行来源（四表叶子 / 手工）、审定表各格来源（跟随明细 / 人工 / 调整分录组）、审定 = 三分量；
- 推送：附注每格的输入只给本格（按票据种类 + 期间），本底稿条目引用换成可追溯的值键，键与本模块记录同一拼法；
  期末公式的来源只列它引用的列；
- 查询：底稿来源清单、从附注格一路追到明细行。
"""
from __future__ import annotations

import json
import uuid

import pytest

from app.services.formula_hub import d1_value_sources as vs
from app.services.formula_hub.source_service import upstream_nodes
from app.services.formula_inputs import collect, emit
from app.services.formula_push.persistence import rule_inputs
from app.services.formula_push.sources import _referenced, tb_references

WP = uuid.UUID("00000000-0000-0000-0000-0000000000d1")


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


_BANK_ROW = {"rowId": "fixed-bank", "category": "银行承兑汇票", "isFixed": True, "priorUnadjusted": 100,
             "priorAje": 0, "priorRje": 0, "currentIncrease": 80, "currentDecrease": 30, "currentAje": 0, "currentRje": 0}
_LEAF = {"code": "1121.01", "name": "应收票据_银行承兑汇票", "opening": 100, "debit": 80, "credit": 30, "closing": 150}


def _by_key(records):
    return {r[0]: r for r in records}


# ── 明细行 ←四表叶子 / 手工 ────────────────────────────────────────────────


def test_detail_row_equal_to_seed_points_to_four_table_leaf():
    responses = _resp(**{"D1-cat-rows": [_BANK_ROW]})
    recs = vs.detail_records(WP, responses, {"D1-cat-rows": {"fixed-bank": {"row": dict(_BANK_ROW), "leaves": [_LEAF]}}})
    key, value, inputs, label, rule = recs[0]
    assert key == f"wp:{WP}:D1-cat-rows:fixed-bank:row" and value == 150
    assert [(a["kind"], a["source_ref"]) for a in inputs] == [("TB_BALANCE", "tb_balance:1121.01")]
    assert "银行承兑汇票" in label and "四表" in rule
    # 审计员改过（与本次种子不同）⇒ 手工录入，不再冒充四表
    edited = _resp(**{"D1-cat-rows": [{**_BANK_ROW, "currentIncrease": 90}]})
    recs = vs.detail_records(WP, edited, {"D1-cat-rows": {"fixed-bank": {"row": dict(_BANK_ROW), "leaves": [_LEAF]}}})
    assert [a["kind"] for a in recs[0][2]] == ["MANUAL"] and recs[0][1] == 160


def test_seed_origin_maps_each_row_to_its_leaf():
    from app.services.d_cycle_extraction.d1_detail_seed import build_d1_category_rows_from_tb

    credit = {"code": "1121.03", "name": "应收票据_信用证", "opening": 5, "debit": 0, "credit": 0, "closing": 5}
    origin: dict = {}
    rows = build_d1_category_rows_from_tb([credit, _LEAF], origin)
    assert [r["rowId"] for r in rows] == ["fixed-bank", "dynamic-tb-1"]
    assert origin == {"fixed-bank": _LEAF, "dynamic-tb-1": credit}
    assert build_d1_category_rows_from_tb([credit, _LEAF]) == rows  # 不传 origin 时行内容不变


# ── 审定表各格 ───────────────────────────────────────────────────────────


def _adj_row(**over):
    row = {"rowId": "gross-bank", "label": "银行承兑汇票", "source": "tb",
           "prior-unadj": 100, "prior-aje": 0, "prior-rje": 0, "current-unadj": 150, "current-aje": 0, "current-rje": 0,
           "derivedSnapshot": {"prior-unadj": 100, "prior-aje": 0, "prior-rje": 0,
                               "current-unadj": 150, "current-aje": 0, "current-rje": 0}}
    row.update(over)
    return row


def test_unadjusted_follows_detail_and_audited_sums_parts():
    responses = _resp(**{"D1-cat-rows": [_BANK_ROW], "D1-adj-rows": [_adj_row()]})
    recs = _by_key(vs.adjudication_records(WP, responses, []))
    unadj = recs[vs.adj_value_key(WP, "gross", "bank", "current", "unadj")]
    assert unadj[1] == 150
    assert [(a["kind"], a["source_ref"], a["value"]) for a in unadj[2]] == [
        ("WP_ROW", f"wp:{WP}:D1-cat-rows:fixed-bank:row", 150)]
    aud = recs[vs.adj_value_key(WP, "gross", "bank", "current", "aud")]
    assert aud[1] == 150 and [a["source_ref"] for a in aud[2]] == [vs.adj_value_key(WP, "gross", "bank", "current", "unadj")]
    prior = recs[vs.adj_value_key(WP, "gross", "bank", "prior", "unadj")]
    assert prior[1] == 100 and prior[2][0]["value"] == 100  # 期初取明细行的期初未审


def test_overridden_unadjusted_follows_detail_and_no_detail_kind_stays_manual():
    """D-3：有明细的种类，存储的人工未审数 999 不再生效（取明细 150、来源指明细行）；没有明细的种类（坏账银承，
    D1-4 没有行）人工未审数照用、来源记人工录入。"""
    bd = {"rowId": "bd-bank", "label": "银行承兑汇票", "source": "manual", "current-unadj": 7}
    responses = _resp(**{"D1-cat-rows": [_BANK_ROW], "D1-adj-rows": [_adj_row(**{"current-unadj": 999}), bd]})
    recs = _by_key(vs.adjudication_records(WP, responses, []))
    unadj = recs[vs.adj_value_key(WP, "gross", "bank", "current", "unadj")]
    assert unadj[1] == 150 and [a["kind"] for a in unadj[2]] == ["WP_ROW"]
    manual = recs[vs.adj_value_key(WP, "bd", "bank", "current", "unadj")]
    assert manual[1] == 7 and [a["kind"] for a in manual[2]] == ["MANUAL"]


def test_adjustment_cell_points_to_approved_group_and_manual_rest():
    ledger = {"g-1": {"by": "backend", "rowKey": "gross-bank", "field": "current-aje", "type": "aje", "amount": 20}}
    responses = _resp(**{"D1-cat-rows": [_BANK_ROW], "D1-adj-rows": [_adj_row(**{"current-aje": 25})],
                         "D1-adj-central-applied": ledger})
    recs = _by_key(vs.adjudication_records(WP, responses, [{"group_id": "g-1", "no": "AJE-7"}]))
    aje = recs[vs.adj_value_key(WP, "gross", "bank", "current", "aje")]
    assert aje[1] == 25
    assert [(a["kind"], a["value"]) for a in aje[2]] == [("ADJUSTMENT", 20), ("MANUAL", 5)]
    assert aje[2][0]["source_ref"] == "adjustment_group:g-1" and "AJE-7" in aje[2][0]["key"]
    aud = recs[vs.adj_value_key(WP, "gross", "bank", "current", "aud")]
    assert aud[1] == 175 and {a["key"] for a in aud[2]} == {"期末未审", "期末审计调整"}


def test_zero_bad_debt_row_is_recorded_with_reason():
    """坏账判不出票据种类时审定表坏账行全是 0：仍记来源并写明原因（附注 / 合计引用它，点开不能是 404）。"""
    from app.services.formula_hub import linkage_d1 as m

    commercial = {**_BANK_ROW, "rowId": "fixed-commercial", "category": "商业承兑汇票"}
    base = _resp(**{"D1-cat-rows": [_BANK_ROW, commercial],
                    "D1-bd-portfolio-rows": [{"rowId": "fixed-portfolio", "label": "按组合计提", "priorUnadjusted": 9}]})
    responses = {**base, "D1-adj-rows": {"remark": m.sync_derived_into_rows(base), "conclusion": None}}
    recs = _by_key(vs.adjudication_records(WP, responses, []))
    aud = recs[vs.adj_value_key(WP, "bd", "bank", "current", "aud")]
    assert aud[1] == 0
    unadj = recs[vs.adj_value_key(WP, "bd", "bank", "current", "unadj")]
    assert [a["kind"] for a in unadj[2]] == ["HINT"] and "未计入按票据种类小计" in unadj[2][0]["key"]


# ── 推送：附注格输入按格分配 / 本底稿引用可追溯 / 公式只记引用列 ─────────────────


class _Rule:
    rule_id = "D1.note.main"

    class source:
        kind, name, slots, expression = "derivation", "d1_note_main", (), None


def test_note_inputs_are_scoped_to_their_cell_and_bound_to_paper():
    with collect() as bucket:
        emit("WP_ROW", "银行 · 余额", 150, "wp-item:D1-adj-rows:gross-bank:current-aud#note:银行承兑汇票.end")
        emit("WP_ROW", "商业 · 余额", 40, "wp-item:D1-adj-rows:gross-commercial:current-aud#note:商业承兑汇票.end")
        emit("WP_ROW", "银行 · 期初", 100, "wp-item:D1-adj-rows:gross-bank:prior-aud#note:银行承兑汇票.prior")
    bank = rule_inputs(_Rule, bucket, 150, addr_id="note://八、4/应收票据分类/银行承兑汇票.end", wp_id=WP)
    assert [a.source_ref for a in bank] == [vs.adj_value_key(WP, "gross", "bank", "current", "aud")]
    total = rule_inputs(_Rule, bucket, 190, addr_id="note://八、4/应收票据分类/合计.end", wp_id=WP)
    assert {a.value for a in total} == {"150", "40"}  # 合计取同一期间全部标记输入
    # 没有标记的规则不受影响
    with collect() as plain:
        emit("TB", "1121|期末余额", 1, "trial_balance:1121")
    assert [a.source_ref for a in rule_inputs(_Rule, plain, 1, addr_id="x", wp_id=WP)] == ["trial_balance:1121"]


def test_tb_references_only_referenced_columns():
    refs = tb_references("TB('1121','期末余额') - TB('1231-01','审定数') + PREV(TB('1121','期末余额'))")
    assert refs == [(False, "1121", "期末余额"), (False, "1231-01", "期末余额")]
    assert _referenced(refs, "1121", "期末余额") and not _referenced(refs, "1121", "年初余额")
    assert _referenced(tb_references("SUM_TB('1001~1012','期末余额')"), "1002", "期末余额")
    assert tb_references(None) is None and tb_references("TB(x, y)") is None


def test_upstream_marks_opening_and_workpaper_tables_not_drillable():
    nodes = upstream_nodes({"applied_attempt": {"inputs": [
        {"kind": "TB", "key": "1121|年初余额", "value": "1", "source_ref": "trial_balance:1121"},
        {"kind": "TB", "key": "1121|本期发生额", "value": "1", "source_ref": "trial_balance:1121"},
        {"kind": "WP_TABLE", "key": "D1-pledge-rows · 质押", "value": 2, "source_ref": "wp_table:D1-pledge-rows"},
        {"kind": "MANUAL", "key": "手工", "value": "3", "source_ref": None},
        {"kind": "TB", "key": "1121|审定数", "value": "4", "source_ref": "trial_balance:1121"},
    ]}}, company_of={})
    assert [(n["domain"], n["drillable"]) for n in nodes] == [
        (None, False), (None, False), ("wp_table", False), (None, False), ("tb", True)]


def test_push_target_labels_are_short_names():
    from app.services.formula_hub.source_service import _push_label

    desc = {"D1.adj_tb_amount": "应收票据审定表锚点「D1-adj-tb-amount」= TB('1121','期末余额')；Tier A 单公式推送",
            "D1.x": "期末试算表核对数 = TB('1','期末余额')"}
    assert _push_label("D1/D1-1/D1-adj-tb-amount", "D1.adj_tb_amount", desc) == \
        "应收票据审定表锚点「D1-adj-tb-amount」（推送规则 D1.adj_tb_amount）"
    assert _push_label("D1/D1-1/x", "D1.x", desc) == "期末试算表核对数（推送规则 D1.x）"
    assert _push_label("note://八、4/应收票据分类/合计.prior", "D1.note.main", desc) == "附注 八、4 应收票据分类 · 合计（期初）"


# ── 端到端：推送记录 → 来源清单 → 从附注格追到明细行（SQLite 真 ORM） ─────────────────

from tests.test_formula_push_batch_e_note import (  # noqa: E402,F401  夹具按名注入
    NOTE_COLS_SOE,
    _make_cat_row,
    _seed_d1_entries,
    env_soe,
)
from tests._formula_push_env import base_entries  # noqa: E402


@pytest.mark.asyncio
async def test_note_cell_traces_back_to_detail_row(env_soe, monkeypatch):  # noqa: F811
    from app.core.config import settings
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from app.services.formula_hub import linkage_d1 as m
    from app.services.formula_hub.source_service import get_value_source, list_workpaper_sources

    await env_soe.seed_entries(base_entries())
    await _seed_d1_entries(env_soe, cat_rows=[_make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=100, cur_increase=50)],
                           bd_rows=[])
    blank = {"label": "银行承兑汇票", **{f: 0 for f in ("end_balance", "end_provision", "end_book_value",
                                                        "prior_balance", "prior_provision", "prior_book_value")}}
    await env_soe.add_note("八、4", {"_source": "workpaper", "_sub_table_columns": {"应收票据分类": NOTE_COLS_SOE},
                                     "sub_table_data": {"应收票据分类": [blank]}}, title="应收票据")
    await env_soe.push(codes=["D1"])
    states = await env_soe.states()
    note_state = states["note://八、4/应收票据分类/银行承兑汇票.end#end_balance"]
    refs = sorted(i["source_ref"] for i in note_state.provenance["applied_attempt"]["inputs"])
    # 只有本格（银行承兑 · 期末）的两项：原值期末审定 + 坏账期末审定（不混入期初、不混入别的种类）
    assert refs == sorted(vs.adj_value_key(env_soe.d1_wp_id, s, "bank", "current", "aud") for s in ("gross", "bd"))
    tb_keys = {i["key"] for i in states["D1/D1-1/D1-adj-tb-amount"].provenance["applied_attempt"]["inputs"]}
    assert tb_keys and all(k.endswith("|期末余额") for k in tb_keys), tb_keys  # 期末公式不再列年初 / 本期发生额

    async with env_soe.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__]))
        await db.commit()
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False)

    async def no_groups(*_a, **_k):
        return []

    monkeypatch.setattr(bringin, "load_approved_groups", no_groups)
    async with env_soe.factory() as db:
        responses = await m._read_responses(db, env_soe.d1_wp_id)
        responses = {**responses, m.ADJ_ROWS_KEY: {"remark": m.sync_derived_into_rows(responses), "conclusion": None}}
        assert await vs.save(db, env_soe.pid, 2025, env_soe.d1_wp_id, responses, None) > 0
        await db.commit()
        listing = await list_workpaper_sources(db, project_id=env_soe.pid, year=2025, wp_id=env_soe.d1_wp_id)
        groups = {i["group"] for i in listing["items"]}
        assert listing["wp_code"] == "D1" and {"底稿表间关联", "推送到附注", "推送到底稿"} <= groups
        assert any("附注 八、4" in i["label"] for i in listing["items"])
        # 附注格 → 审定表期末审定 → 期末未审 → D1-2 明细行（种子关闭时如实记手工录入）
        note = await get_value_source(db, project_id=env_soe.pid, year=2025, domain="push",
                                      key="note://八、4/应收票据分类/银行承兑汇票.end#end_balance")
        assert note["label"] == "附注 八、4 应收票据分类 · 银行承兑汇票（期末） · 期末账面余额"
        aud_node = next(n for n in note["upstream"] if n["drillable"] and n["key"].endswith("gross-bank:current-aud"))
        aud = await get_value_source(db, project_id=env_soe.pid, year=2025, domain="wp", key=aud_node["key"])
        assert "期末审定" in aud["label"] and float(aud["value"]) == 150 and aud["unit"] is None
        unadj = await get_value_source(db, project_id=env_soe.pid, year=2025, domain="wp",
                                       key=next(n["key"] for n in aud["upstream"] if n["drillable"]))
        detail = await get_value_source(db, project_id=env_soe.pid, year=2025, domain="wp",
                                        key=unadj["upstream"][0]["key"])
        assert detail["key"].endswith("D1-cat-rows:fixed-bank:row") and detail["upstream"][0]["kind"] == "MANUAL"

        # 调整撤回后不再产生的「期末重分类调整」旧记录：下次记来源时删掉（重药安徽测试撤回后来源清单仍列 10,000）
        import sqlalchemy as sa

        from app.services.formula_hub.value_provenance import upsert_values

        wp = env_soe.d1_wp_id
        stale = vs.adj_value_key(wp, "gross", "bank", "current", "rje")
        foreign = f"wp:{wp}:D1-pledge-rows:x:amount"  # 不归本记录器
        await upsert_values(db, env_soe.pid, 2025, None, [(stale, 10000, {}), (foreign, 1, {})])
        await db.commit()
        assert await vs.save(db, env_soe.pid, 2025, wp, responses, None) > 0
        await db.commit()
        keys = set((await db.execute(sa.select(FormulaValueProvenance.value_key))).scalars().all())
        assert stale not in keys and foreign in keys
        assert vs.adj_value_key(wp, "gross", "bank", "current", "aud") in keys


@pytest.mark.asyncio
@pytest.mark.parametrize(("who", "status"), [("non_member", 403), ("readonly", 404)])
async def test_sources_endpoint_requires_membership(monkeypatch, who, status):
    """非成员 403；只读成员通过鉴权、底稿不存在 404（服务真的跑了）。"""
    import app.routers.formula_hub as hub_router
    from app.models.core import UserRole
    from app.models.formula_push_models import FormulaPushState
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.models.workpaper_models import WorkingPaper, WpIndex
    from tests.authz_world import TARGET_PROJECT_ID, sqlite_world

    extra = (WpIndex.__table__, WorkingPaper.__table__, FormulaValueRun.__table__, FormulaValueProvenance.__table__,
             FormulaPushState.__table__)
    async with sqlite_world(monkeypatch, extra_tables=extra) as world:
        user = (await world.user(UserRole.auditor) if who == "non_member"
                else (await world.member("readonly", "auditor")).user)
        async with world.client(hub_router.router, user=user) as client:
            resp = await client.get(f"/api/projects/{TARGET_PROJECT_ID}/formula-hub/sources",
                                    params={"wp_id": str(uuid.uuid4()), "year": 2025})
    assert resp.status_code == status, resp.text
    if status == 404:
        assert "底稿不存在" in resp.text
