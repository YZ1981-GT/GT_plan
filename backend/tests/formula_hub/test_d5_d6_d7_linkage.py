"""D5 / D6 / D7 接入公式管理（spec d5-d6-d7-formula-hub-linkage）：明细跟随四表、已审批调整带入、附注主表读审定表 /
不完整取试算表、来源可追。纯函数 + SQLite 真 ORM（与 D2 / D3 同一测试环境）。"""
from __future__ import annotations

import json
import uuid
from collections import namedtuple
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_hub import d5_linkage_parts as p5
from app.services.formula_hub import d6_linkage_parts as p6
from app.services.formula_hub import d7_adjustment_bringin as b7
from app.services.formula_hub import d7_detail_seed as s7
from app.services.formula_hub import detail_bringin, detail_seed
from app.services.formula_push.bindings.k1 import K1Binding
from app.services.formula_push.bindings.note_direct import NoteDirectBinding, NoteDirectSources
from app.services.formula_push.bindings.tier_a import TierAAnchorBinding, TierASources
from app.services.formula_push.sources import FormulaSources, TbAuditedSnapshot
from tests._formula_push_env import make_env

Aux = namedtuple("Aux", "aux_name opening debit credit closing")
SEGS = [("within1", "1年以内（含1年）", 0), ("y1to2", "1至2年", 366)]


def _by(raw, field):
    rows = json.loads(raw) if isinstance(raw, str) else raw
    return {r[field]: r for r in rows}


def _group(gid, typ, net, dims, names=("x",)):
    return {"group_id": gid, "type": typ, "net": net, "names": list(names), "descriptions": [], "no": gid,
            "parts": [{"net": net, "dims": dims, "names": list(names)}]}


# ── 纯函数：重算、跟随四表、调整带入方向 ───────────────────────────────────────


def test_recalc_rows_follow_templates() -> None:
    d7 = s7.recalc_row({"priorUnadjusted": 100, "priorAje": 5, "priorRje": -1, "debitAmount": 30, "creditAmount": 50,
                        "entityReclass": 2, "endAje": 7, "endRje": -3})
    assert (d7["priorAudited"], d7["endBalance"], d7["endUnadjusted"], d7["endAudited"]) == (104, 120, 122, 126)
    d5 = p5.recalc_row({"priorUnadjusted": 100, "periodIncrease": 50, "periodDecrease": 30, "entityReclass": 2,
                        "endAje": 7, "endRje": -3})
    assert (d5["endBalance"], d5["endUnadjusted"], d5["endAudited"]) == (120, 122, 126)
    d6 = p6.recalc_gross({"priorUnadjusted": 100, "debitAmount": 50, "creditAmount": 30, "endAje": 7})
    assert (d6["endUnadjusted"], d6["endAudited"]) == (120, 127), "合同资产是借方科目：期末 = 期初 + 借 − 贷"
    bd = p6.recalc_provision({"priorUnadjusted": 10, "provision": 5, "otherIncrease": 1, "reversal": 2, "writeOff": 1,
                              "otherDecrease": 0, "endAje": 3})
    assert (bd["endUnadjusted"], bd["endAudited"]) == (13, 16)


@pytest.mark.parametrize("spec, name_field, four", [
    (s7.spec_for(SEGS), "companyName", ("priorUnadjusted", "debitAmount", "creditAmount")),
    (p5.seed_spec(), "itemName", ("priorUnadjusted", "periodIncrease", "periodDecrease")),
    (p6.seed_spec(), "customerName", ("priorUnadjusted", "debitAmount", "creditAmount")),
])
def test_seed_adds_follows_and_keeps_manual_rows(spec, name_field, four) -> None:
    def row(name, values):
        return spec.recalc({**spec.empty_row(1, name), **dict(zip(four, values)), "rowId": f"r-{name}"})

    rows = [row("甲", (100, 30, 50)), row("乙", (10, 0, 0))]
    entries = [Aux("甲", 200, 40, 60, 0), Aux("乙", 11, 0, 0, 11), Aux("丙", 0, 1, 9, 0)]
    new, meta, report = detail_seed.plan(spec, json.dumps(rows), entries, json.dumps({"甲": [100, 30, 50]}), 3)
    by = _by(new, name_field)
    assert report["updated"] == ["甲"] and report["manual"] == ["乙"] and report["added"] == ["丙"]
    assert [by["甲"][f] for f in four] == [200, 40, 60] and by["乙"]["priorUnadjusted"] == 10
    assert meta["丙"] == [0, 1, 9] and "乙" not in meta


def test_d7_bringin_credit_sign_nature_and_aging() -> None:
    remarks = {"D7-2-rows": json.dumps([s7.recalc_row(s7.empty_row("甲", SEGS))], ensure_ascii=False)}
    group = _group("g1", "aje", -50.0, {"counterparty": "乙", "category": "预收工程款", "aging": "1至2年"})
    detail, ledger, results = b7.plan(remarks, [group], SEGS)
    row = _by(detail, "companyName")["乙"]
    assert row["endAje"] == 50 and row["endAudited"] == 50 and row["natureType"] == "预收工程款"
    assert row["agingAudited"]["y1to2"] == 50 and results[0]["status"] == "applied"
    reverted, _l, _r = b7.plan({"D7-2-rows": detail, b7.LEDGER_ITEM: ledger}, [], SEGS)
    assert "乙" not in _by(reverted, "companyName"), "撤回后插的行全为 0 ⇒ 删掉"


def test_d5_bringin_debit_sign_and_category() -> None:
    remarks = {"D5-2-rows": json.dumps([p5.empty_row("甲")], ensure_ascii=False)}
    detail, _l, results = detail_bringin.plan(p5.bringin_spec(), remarks,
                                              [_group("g1", "rje", 30.0, {"counterparty": "乙", "category": "应收票据"})])
    row = _by(detail, "itemName")["乙"]
    assert row["endRje"] == 30 and row["category"] == "应收票据" and results[0]["status"] == "applied"


def test_d6_bringin_gross_to_d6_2_and_provision_to_d6_3() -> None:
    remarks = {"D6-2-rows": json.dumps([p6.empty_gross_row(1, "甲")], ensure_ascii=False), "D6-3-rows": "[]"}
    detail, _l, _r = detail_bringin.plan(p6.gross_bringin_spec(), remarks,
                                         [_group("g1", "aje", 40.0, {"counterparty": "甲"})])
    assert _by(detail, "customerName")["甲"]["endAje"] == 40, "1141 借方科目：净额 = Σ借 − Σ贷"
    bd, _l2, results = detail_bringin.plan(p6.provision_bringin_spec(), remarks,
                                           [_group("g2", "aje", -12.0, {"counterparty": "丙", "classification": "组合计提"})])
    row = _by(bd, "itemName")["丙"]
    assert row["endAje"] == 12 and row["category"] == "group", "坏账准备贷方增加：补提 12 记正数；计提方式含「组合」"
    assert results[0]["status"] == "applied"


# ── SQLite 真 ORM：附注主表与关联 ──────────────────────────────────────────────

TB = TbAuditedSnapshot(tb_data={
    "2205": {"期末余额": Decimal("1000"), "年初余额": Decimal("800"), "本期发生额": Decimal("200")},
    "1141": {"期末余额": Decimal("600"), "年初余额": Decimal("500")},
    "1231-05": {"期末余额": Decimal("50"), "年初余额": Decimal("40")},
}, available=True, company_codes=("001",))
D7_SECTION, D7_TABLE = "八、39", "合同负债"
D6_SECTION, D6_TABLE = "八、11", "合同资产情况"
D7_COLS = [{"key": "label", "label": "项  目", "is_label": True},
           {"key": "end_amount", "label": "期末余额", "format": "amount"},
           {"key": "prior_amount", "label": "期初余额", "format": "amount"}]
D6_COLS = [{"key": "label", "label": "项  目", "is_label": True}] + [
    {"key": f"{p}_{k}", "group": g, "label": label, "format": "amount"}
    for p, g in (("end", "期末数"), ("prior", "期初数"))
    for k, label in (("book_balance", "账面余额"), ("impairment", "减值准备"), ("book_value", "账面价值"))]


def _note(table, cols, labels) -> dict:
    rows = [{"label": label} for label in labels] + [{"label": "合  计", "is_total": True, "row_type": "total"}]
    return {"_source": "workpaper", "_sub_table_columns": {table: cols}, "sub_table_data": {table: rows}}


@pytest_asyncio.fixture
async def env(monkeypatch):
    async with make_env(monkeypatch) as e:
        e.wp = {}
        async with e.factory() as db:
            await db.execute(sa.text("UPDATE projects SET template_type = 'soe' WHERE id = :p"), {"p": str(e.pid)})
            for code in ("D5", "D6", "D7"):
                idx, wp = uuid.uuid4(), uuid.uuid4()
                await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, :c)"),
                                 {"i": str(idx), "p": str(e.pid), "c": code})
                await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                                 {"w": str(wp), "p": str(e.pid), "i": str(idx)})
                e.wp[code] = wp
            await db.commit()

        async def tier_a_load(self, db, project_id, year, wp_id):
            self._last_tb_data = TB.tb_data
            return TierASources(formula=FormulaSources(tb=TB), template_type="soe")

        async def note_direct_load(self, db, project_id, year, wp_id):
            return NoteDirectSources(formula=FormulaSources(), template_type="soe")

        async def k1_load(self, db, project_id, year, wp_id):
            from app.services.formula_push.bindings.k1 import K1Sources

            self._last_tb_data = None
            return K1Sources(formula=FormulaSources(), template_type="soe")

        monkeypatch.setattr(TierAAnchorBinding, "load_sources", tier_a_load)
        monkeypatch.setattr(NoteDirectBinding, "load_sources", note_direct_load)
        monkeypatch.setattr(K1Binding, "load_sources", k1_load)
        await e.add_note(D7_SECTION, _note(D7_TABLE, D7_COLS, ["预收货款", "其他"]), title="合同负债")
        await e.add_note(D6_SECTION, _note(D6_TABLE, D6_COLS, ["单项计提坏账准备", "按组合计提坏账准备"]), title="合同资产")
        yield e


async def _seed(env, code: str, items: dict[str, object]) -> None:
    async with env.factory() as db:
        for item, value in items.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.wp[code]), "i": item,
                "r": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
                "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


def _cells(note, table, keys) -> dict[str, tuple]:
    return {r["label"]: tuple(r.get(k) for k in keys) for r in note.table_data["sub_table_data"][table]}


def _refs(state) -> set[str]:
    attempt = (state.provenance or {}).get("applied_attempt") or {}
    return {str(a.get("source_ref") or a.get("kind")) for a in attempt.get("inputs") or []}


def _d7_rows(nature="预收货款"):
    return [s7.recalc_row({**s7.empty_row("甲", SEGS), "priorUnadjusted": 800, "creditAmount": 190, "endAje": 10,
                           "natureType": nature})]


@pytest.mark.asyncio
async def test_d7_note_total_reads_adjudication_or_falls_back(env) -> None:
    await _seed(env, "D7", {"D7-2-rows": _d7_rows()})
    await env.push(codes=["D7"])
    assert _cells(await env.note(D7_SECTION), D7_TABLE, ("end_amount", "prior_amount"))["合  计"] == (1000.0, 800.0)
    refs = _refs((await env.states())[f"note://{D7_SECTION}/{D7_TABLE}/合  计.end"])
    assert f"wp:{env.wp['D7']}:D7-adj:nature-total:current-aud" in refs and "trial_balance:2205" not in refs


@pytest.mark.asyncio
async def test_d7_unclassified_falls_back_to_trial_balance(env) -> None:
    await _seed(env, "D7", {"D7-2-rows": _d7_rows(nature="")})
    result = await env.push(codes=["D7"])
    refs = _refs((await env.states())[f"note://{D7_SECTION}/{D7_TABLE}/合  计.end"])
    assert "trial_balance:2205" in refs and any("款项性质不在四类" in w for w in result.warnings), result.warnings


@pytest.mark.asyncio
async def test_d6_note_writes_six_columns_from_adjudication(env) -> None:
    gross = [p6.recalc_gross({**p6.empty_gross_row(1, "甲"), "contractType": "工程施工", "priorUnadjusted": 500,
                              "debitAmount": 100})]
    provision = [p6.recalc_provision({**p6.empty_provision_row("甲", "single"), "priorUnadjusted": 40, "provision": 10})]
    await _seed(env, "D6", {"D6-2-rows": gross, "D6-3-rows": provision})
    await env.push(codes=["D6"])
    keys = [c["key"] for c in D6_COLS[1:]]
    assert _cells(await env.note(D6_SECTION), D6_TABLE, keys)["合  计"] == (600.0, 50.0, 550.0, 500.0, 40.0, 460.0)
    refs = _refs((await env.states())[f"note://{D6_SECTION}/{D6_TABLE}/合  计.end#end_book_balance"])
    assert f"wp:{env.wp['D6']}:D6-adj:block1-total:current-aud" in refs


@pytest.mark.asyncio
async def test_d6_note_without_detail_uses_trial_balance(env) -> None:
    await env.push(codes=["D6"])
    keys = [c["key"] for c in D6_COLS[1:]]
    assert _cells(await env.note(D6_SECTION), D6_TABLE, keys)["合  计"] == (600.0, 50.0, 550.0, 500.0, 40.0, 460.0)


async def _prepare_linkage(env, monkeypatch, code, entries, prefixes_groups):
    from app.core.config import settings
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.d_cycle_extraction import d_aux_import
    from app.services.formula_hub import d1_adjustment_bringin, d3_analysis_totals

    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__]))
        await db.commit()
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", True, raising=False)

    async def fake_aggregate(_db, _pid, _year, wp_code):
        assert wp_code == code
        return d_aux_import.DAuxImportResult(entries, "客户", "ok", ["x"], "BS", "test")

    async def fake_groups(_db, _pid, _year, prefix):
        return prefixes_groups.get(prefix, [])

    async def no_occ(*_a):
        return None

    monkeypatch.setattr(d_aux_import, "aggregate_d_cycle_aux", fake_aggregate)
    monkeypatch.setattr(d1_adjustment_bringin, "load_approved_groups", fake_groups)
    monkeypatch.setattr(d3_analysis_totals, "occurrence", no_occ)


@pytest.mark.asyncio
@pytest.mark.parametrize("code, item, name_field, prefix, net, field, expect", [
    ("D7", "D7-2-rows", "companyName", "2205", -10.0, "endAje", 10),
    ("D5", "D5-2-rows", "itemName", "1124", 10.0, "endAje", 10),
    ("D6", "D6-2-rows", "customerName", "1141", 10.0, "endAje", 10),
])
async def test_linkage_seeds_brings_in_and_is_idempotent(env, monkeypatch, code, item, name_field, prefix, net, field,
                                                         expect) -> None:
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.formula_push.engine import _read_entries

    groups: dict[str, list] = {prefix: []}
    await _prepare_linkage(env, monkeypatch, code, [Aux("甲", 500, 100, 190, 0), Aux("乙", 300, 0, 100, 0)], groups)
    async with env.factory() as db:
        first = await link_workpaper(db, env.pid, 2025, code)
        await db.commit()
    assert first["status"] == "linked" and item in first["written"] and first["detail_seed"]["added"] == ["甲", "乙"]
    groups[prefix].append(_group("g1", "aje", net, {"counterparty": "甲"}))
    async with env.factory() as db:
        second = await link_workpaper(db, env.pid, 2025, code)
        await db.commit()
        entries = await _read_entries(db, env.wp[code], code)
    assert second["status"] == "linked" and second["adjustments"][0]["status"] == "applied", second
    assert _by(entries[item][0], name_field)["甲"][field] == expect
    async with env.factory() as db:
        again = await link_workpaper(db, env.pid, 2025, code)
        await db.commit()
    assert again["status"] == "unchanged" and again["written"] == [], again
    assert again["sources"] > 0, "来源记录已写"


@pytest.mark.asyncio
async def test_d7_linkage_writes_d7_4_totals(env, monkeypatch) -> None:
    from app.services.formula_hub import d3_analysis_totals as t
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.formula_push.engine import _read_entries

    await _prepare_linkage(env, monkeypatch, "D7", [], {})

    async def occ(_db, _pid, _year, spec=t.D3):
        assert spec is t.D7
        return {"debit": 120.0, "credit": 200.0, "prefixes": ["2205"], "leaf_codes": ["2205.01"]}

    monkeypatch.setattr(t, "occurrence", occ)
    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D7")
        await db.commit()
        entries = await _read_entries(db, env.wp["D7"], "D7")
    assert result["status"] == "skipped" and set(result["written"]) == {"D7-4-debit-total", "D7-4-credit-total"}
    assert (entries["D7-4-debit-total"][0], entries["D7-4-credit-total"][0]) == ("120", "200")


def test_adjustment_events_relink_d5_d6_d7_by_touched_accounts() -> None:
    from app.services.formula_hub.table_linkage import adjustment_linked

    linked = adjustment_linked()
    assert linked["D5"] == ("1124",) and linked["D7"] == ("2205",)
    assert set(linked["D6"]) == {"1141", "1142", "1231-05"}
