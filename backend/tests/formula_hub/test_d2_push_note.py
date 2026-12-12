"""D2 应收账款：附注主表推送读审定表模型 / 不完整时取试算表，来源可追到 D2-1、D2-3（spec formula-hub-data-chain-closure §8.8）。

SQLite 真 ORM：国企项目 + D2 底稿 + mock 试算表（1122 / 1231-02），跑生产推送 ``run_and_commit``。
"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_push.bindings.k1 import K1Binding
from app.services.formula_push.bindings.note_direct import NoteDirectBinding, NoteDirectSources
from app.services.formula_push.bindings.tier_a import TierAAnchorBinding, TierASources
from app.services.formula_push.sources import FormulaSources, TbAuditedSnapshot
from tests._formula_push_env import make_env

SECTION, TABLE = "八、5", "（1）按账龄披露应收账款"
COLS = [{"key": "label", "label": "账 龄", "is_label": True},
        {"key": "end_amount", "label": "期末数", "format": "amount"},
        {"key": "prior_amount", "label": "期初数", "format": "amount"}]
TB = TbAuditedSnapshot(tb_data={
    "1122": {"期末余额": Decimal("1000"), "年初余额": Decimal("800"), "本期发生额": Decimal("200")},
    "1231-02": {"期末余额": Decimal("60"), "年初余额": Decimal("40"), "本期发生额": Decimal("20")},
}, available=True, company_codes=("001",))


def _note() -> dict:
    rows = [{"label": "1年以内（含1年）"}, {"label": "小 计", "is_total": True, "row_type": "subtotal"},
            {"label": "减：坏账准备"}, {"label": "合 计", "is_total": True, "row_type": "total"}]
    return {"_source": "workpaper", "_sub_table_columns": {TABLE: COLS}, "sub_table_data": {TABLE: rows}}


@pytest_asyncio.fixture
async def env(monkeypatch):
    async with make_env(monkeypatch) as e:
        idx, wp = uuid.uuid4(), uuid.uuid4()
        async with e.factory() as db:
            await db.execute(sa.text("UPDATE projects SET template_type = 'soe' WHERE id = :p"), {"p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D2')"),
                             {"i": str(idx), "p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(wp), "p": str(e.pid), "i": str(idx)})
            await db.commit()
        e.d2_wp_id = wp

        async def tier_a_load(self, db, project_id, year, wp_id):
            self._last_tb_data = TB.tb_data if self.wp_code == "D2" else None
            return TierASources(formula=FormulaSources(tb=TB if self.wp_code == "D2" else None), template_type="soe")

        async def note_direct_load(self, db, project_id, year, wp_id):
            return NoteDirectSources(formula=FormulaSources(), template_type="soe")

        async def k1_load(self, db, project_id, year, wp_id):
            from app.services.formula_push.bindings.k1 import K1Sources

            self._last_tb_data = None
            return K1Sources(formula=FormulaSources(), template_type="soe")

        monkeypatch.setattr(TierAAnchorBinding, "load_sources", tier_a_load)
        monkeypatch.setattr(NoteDirectBinding, "load_sources", note_direct_load)
        monkeypatch.setattr(K1Binding, "load_sources", k1_load)
        await e.add_note(SECTION, _note(), title="应收账款")
        yield e


async def _seed_d2(env, items: dict[str, object]) -> None:
    async with env.factory() as db:
        for item, value in items.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.d2_wp_id), "i": item,
                "r": json.dumps(value, ensure_ascii=False), "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


def _detail(cls_b: str = "账龄组合"):
    return [
        {"rowId": "a", "customerName": "甲", "creditRiskClassification": "单项计提", "currentUnadjusted": 300,
         "currentAje": 10, "priorAudited": 250, "currentAudited": 310},
        {"rowId": "b", "customerName": "乙", "creditRiskClassification": cls_b, "currentUnadjusted": 700,
         "priorAudited": 550, "currentAudited": 700},
    ]


BD = {"D2-bd-individual-rows": [{"rowId": "fixed-individual", "isFixed": True, "priorAudited": 15, "currentAudited": 25}],
      "D2-bd-aging-rows": [{"rowId": "fixed-aging", "isFixed": True, "priorAudited": 25, "currentAudited": 36}]}


def _cells(note) -> dict[str, tuple]:
    return {r["label"]: (r.get("end_amount"), r.get("prior_amount")) for r in note.table_data["sub_table_data"][TABLE]}


def _input_refs(state) -> set[str]:
    attempt = (state.provenance or {}).get("applied_attempt") or {}
    return {str(a.get("source_ref") or a.get("kind")) for a in attempt.get("inputs") or []}


@pytest.mark.asyncio
def _reconciled():
    """与试算表对得上的一套：原值 310（含 AJE 10）+ 690 = 1000、期初 800；坏账 25 + 35 = 60、期初 40。"""
    detail = _detail()
    detail[1].update(currentUnadjusted=690, currentAudited=690)
    bd = {**BD, "D2-bd-aging-rows": [{**BD["D2-bd-aging-rows"][0], "currentAudited": 35}]}
    return {"D2-detail-rows": detail, **bd}


async def test_complete_adjudication_feeds_note_and_traces_to_d2_1(env) -> None:
    """明细都分了类、D2-3 有小计行、与试算表对得上 ⇒ 小计 ← D2-1 原值审定（含 D2-2 审计调整 10）、坏账 ← D2-3、合计 = 净值。"""
    await _seed_d2(env, _reconciled())
    await env.push(codes=["D2"])
    cells = _cells(await env.note(SECTION))
    assert cells["小 计"] == (1000.0, 800.0)
    assert cells["减：坏账准备"] == (60.0, 40.0)
    assert cells["合 计"] == (940.0, 760.0), "合计 = 小计 − 坏账准备"
    states = await env.states()
    wp = env.d2_wp_id
    subtotal = _input_refs(states[f"note://{SECTION}/{TABLE}/小 计.end"])
    assert f"wp:{wp}:D2-adj:aging:current-aud" in subtotal and not any("D2-bd" in r for r in subtotal), "小计只追到 D2-1"
    contra = _input_refs(states[f"note://{SECTION}/{TABLE}/减：坏账准备.end"])
    assert f"wp:{wp}:D2-bd:aging:current-aud" in contra and not any("D2-adj" in r for r in contra)
    total = _input_refs(states[f"note://{SECTION}/{TABLE}/合 计.end"])
    assert {f"wp:{wp}:D2-adj:individual:current-aud", f"wp:{wp}:D2-bd:individual:current-aud"} <= total


@pytest.mark.asyncio
async def test_adjudication_not_matching_trial_balance_falls_back_with_the_difference(env) -> None:
    """审定表完整但与试算表审定数差 10（D2-2 录了没进试算表的调整 / 已审批调整没分到客户行）⇒ 附注跟试算表（= 报表），写明差额。"""
    await _seed_d2(env, {"D2-detail-rows": _detail(), **BD})
    result = await env.push(codes=["D2"])
    cells = _cells(await env.note(SECTION))
    assert cells["小 计"] == (1000.0, 800.0) and cells["减：坏账准备"] == (60.0, 40.0)
    subtotal = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/小 计.end"])
    assert "trial_balance:1122" in subtotal and not any("D2-adj" in r for r in subtotal)
    assert any("差 10.00" in w and "试算表" in w for w in result.warnings), result.warnings


@pytest.mark.asyncio
async def test_unclassified_detail_falls_back_to_trial_balance_with_reason(env) -> None:
    """有明细行没填信用风险组合方式 ⇒ 审定表不完整，附注取试算表（与报表同数），来源写明原因。"""
    await _seed_d2(env, {"D2-detail-rows": _detail(cls_b=""), **BD})
    result = await env.push(codes=["D2"])
    cells = _cells(await env.note(SECTION))
    assert cells["小 计"] == (1000.0, 800.0) and cells["减：坏账准备"] == (60.0, 40.0) and cells["合 计"] == (940.0, 760.0)
    states = await env.states()
    subtotal = _input_refs(states[f"note://{SECTION}/{TABLE}/小 计.end"])
    assert "trial_balance:1122" in subtotal and "HINT" in subtotal
    assert any("1 行未填" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_note_cell_traces_through_d2_1_to_detail_and_trial_balance(env, monkeypatch) -> None:
    """关联记来源后：附注小计 → D2-1 账龄组合期末审定 → 期末未审 → D2-2 账龄组合汇总（列出明细行）；明细合计 → 试算表 1122。"""
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.formula_hub import linkage_d2
    from app.services.formula_hub.source_service import get_value_source
    from app.services.formula_hub.table_linkage import link_workpaper

    await _seed_d2(env, _reconciled())
    await env.push(codes=["D2"])
    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__]))
        await db.commit()

    async def tb_1122(*_a):
        return {"unadjusted": 990.0, "opening": 800.0}

    monkeypatch.setattr(linkage_d2, "_tb_1122", tb_1122)
    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
        assert result["status"] == "unchanged" and result["sources"] > 0 and result["written"] == []
        note = await get_value_source(db, project_id=env.pid, year=2025, domain="push",
                                      key=f"note://{SECTION}/{TABLE}/小 计.end")
        aud_key = next(n["key"] for n in note["upstream"] if n["drillable"] and n["key"].endswith("aging:current-aud"))
        aud = await get_value_source(db, project_id=env.pid, year=2025, domain="wp", key=aud_key)
        assert "账龄组合" in aud["label"] and float(aud["value"]) == 690
        unadj = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                       key=next(n["key"] for n in aud["upstream"] if n["key"].endswith("current-unadj")))
        agg = await get_value_source(db, project_id=env.pid, year=2025, domain="wp", key=unadj["upstream"][0]["key"])
        assert agg["key"].endswith("D2-detail-rows:class-aging:currentUnadjusted")
        assert [n["label"] for n in agg["upstream"] if n["kind"] == "WP_ROW"] == ["D2-2 · 乙"]
        total = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                       key=f"wp:{env.d2_wp_id}:D2-detail-rows:total:currentUnadjusted")
        assert any(n["kind"] == "TB" for n in total["upstream"]) and float(total["value"]) == 990


@pytest.mark.asyncio
async def test_linkage_without_detail_is_skipped(env) -> None:
    from app.services.formula_hub.table_linkage import link_workpaper

    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D2")
    assert result["status"] == "skipped"


def test_aging_records_sum_segments_and_name_the_gap() -> None:
    """D2-2 按账龄段汇总（附注账龄段同口径）；各段之和与合计不一致时另记一条差额说明。"""
    from app.services.formula_hub.d2_value_sources import aging_records

    rows = [{"rowId": "a", "customerName": "甲", "currentAudited": 100, "priorAudited": 50,
             "agingAudited": {"within1": 70, "y1to2": 30}, "agingPrior": {"within1": 50}},
            {"rowId": "b", "customerName": "乙", "currentAudited": 20, "priorAudited": 0,
             "agingAudited": {"within1": 5}, "agingPrior": {}}]
    segs = [("within1", "1年以内"), ("y1to2", "1-2年")]
    recs = {r[0].split(":", 2)[2]: r for r in aging_records("W", json.dumps(rows), segs)}
    assert recs["D2-detail-rows:aging-within1:agingAudited"][1] == 75
    assert [a["key"] for a in recs["D2-detail-rows:aging-within1:agingAudited"][2]] == ["D2-2 · 甲", "D2-2 · 乙"]
    assert recs["D2-detail-rows:aging-y1to2:agingAudited"][1] == 30
    gap = recs["D2-detail-rows:aging-gap:agingAudited"]
    assert gap[1] == 15 and "差 15.00" in gap[2][0]["key"]
    assert "D2-detail-rows:aging-gap:agingPrior" not in recs, "期初各段之和 = 合计，不记差额"
