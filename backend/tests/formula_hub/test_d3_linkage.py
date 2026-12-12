"""D3 预收账款接入公式管理（spec d3-d4-formula-hub-linkage §3）：D3-2 跟随四表、已审批调整带入、附注主表读审定表 /
不完整取试算表、来源可追。纯函数 + SQLite 真 ORM（与 D2 同一测试环境）。"""
from __future__ import annotations

import json
import uuid
from collections import namedtuple
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_hub import d3_adjustment_bringin as b
from app.services.formula_hub import d3_detail_seed as s
from app.services.formula_push.bindings.k1 import K1Binding
from app.services.formula_push.bindings.note_direct import NoteDirectBinding, NoteDirectSources
from app.services.formula_push.bindings.tier_a import TierAAnchorBinding, TierASources
from app.services.formula_push.sources import FormulaSources, TbAuditedSnapshot
from tests._formula_push_env import make_env

Aux = namedtuple("Aux", "aux_name opening debit credit closing")
SEGS = [("within1", "1年以内（含1年）", 0), ("y1to2", "1至2年", 366)]
SECTION, TABLE = "八、38", "预收款项"
COLS = [{"key": "label", "label": "账  龄", "is_label": True},
        {"key": "end_amount", "label": "期末余额", "format": "amount"},
        {"key": "prior_amount", "label": "期初余额", "format": "amount"}]
TB = TbAuditedSnapshot(tb_data={
    "2203": {"期末余额": Decimal("1000"), "年初余额": Decimal("800"), "本期发生额": Decimal("200")},
}, available=True, company_codes=("001",))


def _row(name, e, debit, credit, nature="其他", **extra):
    return s.recalc_row({"rowId": f"r-{name}", "customerName": name, "nature": nature, "priorUnadjusted": e,
                         "debit": debit, "credit": credit, "endAje": 0, "endRje": 0, **extra})


def _by_name(raw):
    rows = json.loads(raw) if isinstance(raw, str) else raw
    return {r["customerName"]: r for r in rows}


# ── 纯函数 ────────────────────────────────────────────────────────────────────


def test_recalc_row_follows_template_credit_account_chain() -> None:
    row = s.recalc_row({"priorUnadjusted": 100, "priorAdjustment": 5, "priorReclass": -1, "debit": 30, "credit": 50,
                        "entityReclass": 2, "endAje": 7, "endRje": -3})
    assert (row["priorAudited"], row["endBalance"], row["endUnadjusted"], row["endAudited"]) == (104, 120, 122, 126)


def test_seed_adds_follows_and_keeps_manual_rows() -> None:
    spec = s.spec_for(SEGS)
    rows = [_row("甲", 100, 30, 50), _row("乙", 10, 0, 0)]
    meta = json.dumps({"甲": [100, 30, 50]})
    entries = [Aux("甲", 200, 40, 60, 220), Aux("乙", 11, 0, 0, 11), Aux("丙", 0, 1, 9, 8)]
    from app.services.formula_hub import detail_seed

    new, new_meta, report = detail_seed.plan(spec, json.dumps(rows), entries, meta, 3)
    by = _by_name(new)
    assert report["updated"] == ["甲"] and report["manual"] == ["乙"] and report["added"] == ["丙"]
    assert by["甲"]["endUnadjusted"] == 220 and by["甲"]["nature"] == "其他", "四表列跟随、人工列（款项性质）保留"
    assert by["乙"]["priorUnadjusted"] == 10, "首次就与四表不一致、没有种子记录 ⇒ 按手工、不覆盖"
    assert by["丙"]["endAudited"] == 8 and by["丙"]["nature"] == "" and by["丙"]["agingAudited"] == {"within1": 0, "y1to2": 0}
    assert new_meta["丙"] == [0, 1, 9] and "乙" not in new_meta


def test_bringin_credit_account_sign_nature_and_aging() -> None:
    """2203 是贷方科目：贷 50 借 0 ⇒ 审定余额 +50；往来单位不在明细 ⇒ 插行、款项性质取「款项性质」维度。"""
    remarks = {"D3-det-rows": json.dumps([_row("甲", 100, 0, 0)], ensure_ascii=False)}
    group = {"group_id": "g1", "type": "aje", "net": -50.0, "names": ["预收账款"], "descriptions": [], "no": "AJE-1",
             "parts": [{"net": -50.0, "dims": {"counterparty": "乙", "category": "预收销售固定资产款", "aging": "1至2年"},
                        "names": ["预收账款"]}]}
    detail, ledger, results = b.plan(remarks, [group], SEGS)
    row = _by_name(detail)["乙"]
    assert row["endAje"] == 50 and row["endAudited"] == 50 and row["nature"] == "预收销售固定资产款"
    assert row["agingAudited"]["y1to2"] == 50
    assert results[0]["status"] == "applied" and results[0]["amount"] == 50 and results[0]["inserted"] == ["乙"]
    reverted, _l, _r = b.plan({"D3-det-rows": detail, b.LEDGER_ITEM: ledger}, [], SEGS)
    assert "乙" not in _by_name(reverted), "撤回后插的行全为 0 ⇒ 删掉"


def test_bringin_inserted_row_with_unknown_nature_is_hinted() -> None:
    remarks = {"D3-det-rows": json.dumps([_row("甲", 100, 0, 0)], ensure_ascii=False)}
    group = {"group_id": "g1", "type": "rje", "net": 20.0, "names": [], "descriptions": [], "no": "RJE-1",
             "parts": [{"net": 20.0, "dims": {"counterparty": "丁", "category": "货款"}, "names": []}]}
    detail, _ledger, results = b.plan(remarks, [group], SEGS)
    assert _by_name(detail)["丁"]["endRje"] == -20 and _by_name(detail)["丁"]["nature"] == ""
    assert "没有款项性质" in results[0]["hint"] and "没带账龄段" in results[0]["hint"]


# ── SQLite 真 ORM ─────────────────────────────────────────────────────────────


def _note() -> dict:
    rows = [{"label": "1年以内（含1年）"}, {"label": "1年以上"}, {"label": "合  计", "is_total": True, "row_type": "total"}]
    return {"_source": "workpaper", "_sub_table_columns": {TABLE: COLS}, "sub_table_data": {TABLE: rows}}


@pytest_asyncio.fixture
async def env(monkeypatch):
    async with make_env(monkeypatch) as e:
        idx, wp = uuid.uuid4(), uuid.uuid4()
        async with e.factory() as db:
            await db.execute(sa.text("UPDATE projects SET template_type = 'soe' WHERE id = :p"), {"p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D3')"),
                             {"i": str(idx), "p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(wp), "p": str(e.pid), "i": str(idx)})
            await db.commit()
        e.d3_wp_id = wp

        async def tier_a_load(self, db, project_id, year, wp_id):
            self._last_tb_data = TB.tb_data if self.wp_code == "D3" else None
            return TierASources(formula=FormulaSources(tb=TB if self.wp_code == "D3" else None), template_type="soe")

        async def note_direct_load(self, db, project_id, year, wp_id):
            return NoteDirectSources(formula=FormulaSources(), template_type="soe")

        async def k1_load(self, db, project_id, year, wp_id):
            from app.services.formula_push.bindings.k1 import K1Sources

            self._last_tb_data = None
            return K1Sources(formula=FormulaSources(), template_type="soe")

        monkeypatch.setattr(TierAAnchorBinding, "load_sources", tier_a_load)
        monkeypatch.setattr(NoteDirectBinding, "load_sources", note_direct_load)
        monkeypatch.setattr(K1Binding, "load_sources", k1_load)
        await e.add_note(SECTION, _note(), title="预收款项")
        yield e


async def _seed(env, items: dict[str, object]) -> None:
    async with env.factory() as db:
        for item, value in items.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.d3_wp_id), "i": item,
                "r": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
                "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


def _reconciled():
    """与试算表对得上：期末审定 600 + 400 = 1000，期初 500 + 300 = 800。"""
    return [_row("甲", 500, 100, 190, endAje=10, priorAudited=500), _row("乙", 300, 0, 100, nature="预收销售固定资产款")]


def _cells(note) -> dict[str, tuple]:
    return {r["label"]: (r.get("end_amount"), r.get("prior_amount")) for r in note.table_data["sub_table_data"][TABLE]}


def _input_refs(state) -> set[str]:
    attempt = (state.provenance or {}).get("applied_attempt") or {}
    return {str(a.get("source_ref") or a.get("kind")) for a in attempt.get("inputs") or []}


@pytest.mark.asyncio
async def test_complete_adjudication_feeds_note_total_and_traces_to_d3_1(env) -> None:
    await _seed(env, {"D3-det-rows": _reconciled()})
    await env.push(codes=["D3"])
    assert _cells(await env.note(SECTION))["合  计"] == (1000.0, 800.0)
    refs = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/合  计.end"])
    assert f"wp:{env.d3_wp_id}:D3-adj:nature-total:current-aud" in refs and "trial_balance:2203" not in refs


@pytest.mark.asyncio
async def test_unclassified_or_mismatch_falls_back_to_trial_balance(env) -> None:
    rows = _reconciled()
    rows[1]["nature"] = ""
    await _seed(env, {"D3-det-rows": rows})
    result = await env.push(codes=["D3"])
    assert _cells(await env.note(SECTION))["合  计"] == (1000.0, 800.0), "附注跟试算表（与报表同数）"
    refs = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/合  计.end"])
    assert "trial_balance:2203" in refs and not any("D3-adj" in r for r in refs)
    assert any("款项性质不在四类" in w for w in result.warnings), result.warnings


@pytest.mark.asyncio
async def test_linkage_seeds_from_aux_brings_in_adjustment_and_records_sources(env, monkeypatch) -> None:
    from app.core.config import settings
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.d_cycle_extraction import d_aux_import
    from app.services.formula_hub import d1_adjustment_bringin, linkage_d3
    from app.services.formula_hub.source_service import get_value_source
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.formula_push.engine import _read_entries

    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__]))
        await db.commit()
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", True, raising=False)
    aux = {"entries": [Aux("甲", 500, 100, 190, 590), Aux("乙", 300, 0, 100, 400)]}

    async def fake_aggregate(_db, _pid, _year, code):
        assert code == "D3"
        return d_aux_import.DAuxImportResult(aux["entries"], "客户", "ok", ["2203"], "BS-046", "test")

    groups: list[dict] = []

    async def fake_groups(_db, _pid, _year, prefix):
        assert prefix == "2203"
        return groups

    async def tb_2203(*_a):
        return {"unadjusted": 990.0, "opening": 800.0}

    async def segments(*_a):
        return SEGS

    monkeypatch.setattr(d_aux_import, "aggregate_d_cycle_aux", fake_aggregate)
    monkeypatch.setattr(d1_adjustment_bringin, "load_approved_groups", fake_groups)
    monkeypatch.setattr(linkage_d3, "_tb_2203", tb_2203)
    monkeypatch.setattr(linkage_d3, "_segments", segments)
    await _seed(env, {"D3-adj-trial-balance-amount": "1000", "D3-det-rows": [_row("甲", 500, 100, 190)]})

    async with env.factory() as db:
        first = await link_workpaper(db, env.pid, 2025, "D3")
        await db.commit()
    assert first["status"] == "linked" and set(first["written"]) == {"D3-det-rows", "D3-seed-meta"}
    assert first["detail_seed"]["added"] == ["乙"], "甲与四表一致 ⇒ 不动、记种子；乙新增"

    groups.append({"group_id": "g1", "type": "aje", "net": -10.0, "names": ["预收账款"], "descriptions": [], "no": "1",
                   "parts": [{"net": -10.0, "dims": {"counterparty": "甲"}, "names": ["预收账款"]}]})
    async with env.factory() as db:
        second = await link_workpaper(db, env.pid, 2025, "D3")
        await db.commit()
        entries = await _read_entries(db, env.d3_wp_id, "D3")
    assert second["status"] == "linked" and second["adjustments"][0]["status"] == "applied"
    rows = _by_name(entries["D3-det-rows"][0])
    assert rows["甲"]["endAje"] == 10 and rows["甲"]["endAudited"] == 600

    async with env.factory() as db:
        again = await link_workpaper(db, env.pid, 2025, "D3")
        await db.commit()
        assert again["status"] == "unchanged" and again["written"] == []
        total = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                       key=f"wp:{env.d3_wp_id}:D3-det-rows:total:Q")
        assert float(total["value"]) == 990 and any(n["kind"] == "TB" for n in total["upstream"])
        aje = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                     key=f"wp:{env.d3_wp_id}:D3-adj:nature-other:current-aje")
        assert float(aje["value"]) == 10


@pytest.mark.asyncio
async def test_linkage_without_detail_is_skipped(env) -> None:
    from app.services.formula_hub.table_linkage import link_workpaper

    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D3")
    assert result["status"] == "skipped"


def test_analysis_totals_from_balance_leaves(monkeypatch) -> None:
    """D3-4 试算表借 / 贷方发生额 = 余额表预收科目叶子之和（父行不重复计）；没有该科目 ⇒ None、不写。"""
    import asyncio

    from app.services.d_cycle_extraction import d_aux_import
    from app.services.formula_hub import d3_analysis_totals as t
    from app.services.four_table import tb_fetch
    from app.services.four_table.leaf_aggregation import LeafRow

    rows = [LeafRow("2203", "预收账款", 0, 80, 120, 200, "credit"), LeafRow("2203.01", "甲", 0, 50, 100, 150, "credit"),
            LeafRow("2203.02", "乙", 0, 30, 20, 50, "credit"), LeafRow("1122", "应收账款", 0, 9, 9, 0, "debit")]
    state = {"rows": rows}

    async def prefixes(_db, _pid, _code):
        return ["2203"], "BS-046", "test"

    async def fetch(_ctx, *, label=""):
        return state["rows"]

    monkeypatch.setattr(d_aux_import, "resolve_d_cycle_gross_prefixes", prefixes)
    monkeypatch.setattr(tb_fetch, "fetch_tb_balance_all", fetch)
    occ = asyncio.run(t.occurrence(None, uuid.uuid4(), 2025))
    assert (occ["debit"], occ["credit"]) == (120.0, 200.0) and occ["leaf_codes"] == ["2203.01", "2203.02"]
    assert t.writes({t.DEBIT_ITEM: "120"}, occ) == {t.CREDIT_ITEM: "200"}, "与当前值相同的格不写"
    assert {r[0].split(":")[2] for r in t.records("w", occ)} == {t.DEBIT_ITEM, t.CREDIT_ITEM}
    state["rows"] = [rows[-1]]
    assert asyncio.run(t.occurrence(None, uuid.uuid4(), 2025)) is None and t.writes({}, None) == {}


@pytest.mark.asyncio
async def test_linkage_writes_analysis_totals_even_without_detail(env, monkeypatch) -> None:
    from app.services.formula_hub import d3_analysis_totals as t
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.formula_push.engine import _read_entries

    async def occ(*_a):
        return {"debit": 120.0, "credit": 200.0, "prefixes": ["2203"], "leaf_codes": ["2203.01"]}

    monkeypatch.setattr(t, "occurrence", occ)
    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D3")
        await db.commit()
        entries = await _read_entries(db, env.d3_wp_id, "D3")
    assert result["status"] == "skipped" and set(result["written"]) == {t.DEBIT_ITEM, t.CREDIT_ITEM}
    assert (entries[t.DEBIT_ITEM][0], entries[t.CREDIT_ITEM][0]) == ("120", "200")
