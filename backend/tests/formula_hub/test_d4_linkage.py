"""D4 营业收入接入公式管理（spec d3-d4-formula-hub-linkage §4）：D4-2 跟随序时账、已审批调整带入 D4-2 / D4-3、附注主表
「营业收入、营业成本」四列（收入取 D4-1 / 试算表、成本取试算表）、来源可追。纯函数 + SQLite 真 ORM。"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_hub import d4_adjustment_bringin as b
from app.services.formula_hub import d4_detail_seed as s
from app.services.formula_hub import detail_seed
from app.services.formula_push import note_writer
from app.services.formula_push.bindings.k1 import K1Binding
from app.services.formula_push.bindings.note_direct import NoteDirectBinding, NoteDirectSources
from app.services.formula_push.bindings.tier_a import TierAAnchorBinding, TierASources
from app.services.formula_push.sources import FormulaSources, PriorPlSnapshot, TbAuditedSnapshot
from tests._formula_push_env import make_env

SECTION, TABLE = "八、64", "营业收入、营业成本"
COLUMNS = [{"key": "label", "label": "项目"}, {"key": "end_revenue", "label": "收入", "group": "本期发生额"},
           {"key": "end_cost", "label": "成本", "group": "本期发生额"},
           {"key": "prior_revenue", "label": "收入", "group": "上期发生额"},
           {"key": "prior_cost", "label": "成本", "group": "上期发生额"}]
TB = TbAuditedSnapshot(tb_data={
    "6001": {"本期发生额": Decimal("1200"), "期末余额": Decimal("0"), "年初余额": Decimal("0")},
    "6051": {"本期发生额": Decimal("50"), "期末余额": Decimal("0"), "年初余额": Decimal("0")},
    "6401": {"本期发生额": Decimal("900"), "期末余额": Decimal("0"), "年初余额": Decimal("0")},
    "6402": {"本期发生额": Decimal("30"), "期末余额": Decimal("0"), "年初余额": Decimal("0")},
}, available=True, company_codes=("001",))
PRIOR = PriorPlSnapshot(tb_data={"6001": {"本期发生额": Decimal("1000")}, "6051": {"本期发生额": Decimal("40")},
                                 "6401": {"本期发生额": Decimal("800")}, "6402": {"本期发生额": Decimal("20")}},
                        reason=None)


def _prod(name, months, **extra):
    return {"rowId": f"r-{name}", "product": name, "months": months, "auditAdjustment": 0, "priorUnadjusted": 0,
            "priorAdjustment": 0, "remark": "", **extra}


# ── 纯函数 ────────────────────────────────────────────────────────────────────


def test_seed_follows_ledger_by_product_and_keeps_manual_columns() -> None:
    rows = [_prod("甲", [10] * 12, auditAdjustment=5, remark="人工"), _prod("乙", [1] * 12)]
    meta = json.dumps({"甲": [10] * 12})
    entries = [{"product": "甲", "months": [20] * 12, "annual": 240}, {"product": "乙", "months": [2] * 12, "annual": 24},
               {"product": "丙", "months": [3] * 12, "annual": 36}]
    new, new_meta, report = detail_seed.plan(s.SPEC, json.dumps(rows), entries, meta, 12)
    by = {r["product"]: r for r in new}
    assert report["updated"] == ["甲"] and report["manual"] == ["乙"] and report["added"] == ["丙"]
    assert by["甲"]["months"] == [20] * 12 and by["甲"]["auditAdjustment"] == 5 and by["甲"]["remark"] == "人工"
    assert by["乙"]["months"] == [1] * 12, "首次与序时账不一致、无种子记录 ⇒ 按手工"
    again, _m, rep2 = detail_seed.plan(s.SPEC, json.dumps(new), entries, json.dumps(new_meta), 12)
    assert again is None and not rep2["added"], "按产品合并、不重复追加"


def test_bringin_revenue_is_credit_and_rje_is_not_brought_in() -> None:
    remarks = {"D4-2-rows": json.dumps([_prod("营业收入_批发_纯销", [10] * 12)], ensure_ascii=False)}
    aje = {"group_id": "g1", "type": "aje", "net": -30.0, "names": ["营业收入_批发_纯销"], "descriptions": [], "no": "1",
           "parts": [{"net": -30.0, "dims": {}, "names": ["营业收入_批发_纯销"]}]}
    rje = {"group_id": "g2", "type": "rje", "net": 5.0, "names": ["营业收入_批发_纯销"], "descriptions": [], "no": "2",
           "parts": [{"net": 5.0, "dims": {}, "names": ["营业收入_批发_纯销"]}]}
    detail, ledger, results = b.plan(b.MAIN, remarks, [aje, rje])
    row = json.loads(detail)[0]
    assert row["auditAdjustment"] == 30, "贷 30 ⇒ 调增收入 30（按科目名唯一命中产品）"
    by = {r["group_id"]: r for r in results}
    assert by["g1"]["status"] == "applied" and by["g2"]["status"] == "skipped" and "重分类" in by["g2"]["reason"]
    reverted, _l, _r = b.plan(b.MAIN, {"D4-2-rows": detail, b.MAIN.ledger_item: ledger}, [])
    assert json.loads(reverted)[0]["auditAdjustment"] == 0


def test_bringin_inserts_other_revenue_item_by_category_dim() -> None:
    group = {"group_id": "g1", "type": "aje", "net": -8.0, "names": ["其他业务收入"], "descriptions": [], "no": "1",
             "parts": [{"net": -8.0, "dims": {"category": "出租固定资产"}, "names": ["其他业务收入"]}]}
    detail, _l, results = b.plan(b.OTHER, {}, [group])
    rows = json.loads(detail)
    assert rows[0]["item"] == "出租固定资产" and rows[0]["currentAdjustment"] == 8
    assert results[0]["inserted"] == ["出租固定资产"]


def test_template_column_keys_map_revenue_and_cost_columns() -> None:
    table = {"name": TABLE, "headers": ["项目", "收入", "成本", "收入", "成本"], "columns": COLUMNS,
             "_column_groups": [{"group": "本期发生额", "start": 1, "span": 2}, {"group": "上期发生额", "start": 3, "span": 2}]}
    keys, _note = note_writer.legacy_value_keys(table)
    assert keys == ["end_revenue", "end_cost", "prior_revenue", "prior_cost"]
    no_cols = {k: v for k, v in table.items() if k != "columns"}
    assert all(k.startswith("_col") for k in note_writer.legacy_value_keys(no_cols)[0]), "没有模板列定义 ⇒ 不猜"


def test_sub_table_written_by_disclosure_sync_maps_fields_by_template_columns() -> None:
    """底稿披露表同步过的章节（子表 F2，行键 ``endRevenue`` / ``endCost``…）：规则字段按模板同名表的「分组 + 列名」认到
    子表键，写进编辑器显示的那一列（2026-12-10 真库：安徽 八、64 原来写成残留键 ``end_revenue``、附注仍空）。"""
    sub_cols = [{"key": "label", "label": "项目", "is_label": True}] + [
        {"key": k, "group": g, "label": lab} for k, g, lab in (
            ("endRevenue", "本期发生额", "收入"), ("endCost", "本期发生额", "成本"),
            ("priorRevenue", "上期发生额", "收入"), ("priorCost", "上期发生额", "成本"))]
    td = _note() | {"sub_table_data": {TABLE: [{"label": "主营业务", "endRevenue": None, "endCost": None}]},
                    "_sub_table_columns": {TABLE: sub_cols}}
    table, reason = note_writer.locate_table(td, TABLE)
    assert reason is None
    row = table.rows[0]
    note_writer.write_table_cell(table, row, "end_revenue", 1200.0)
    note_writer.write_table_cell(table, row, "prior_cost", 800.0)
    assert row == {"label": "主营业务", "endRevenue": 1200, "endCost": None, "priorCost": 800}
    swapped = json.loads(json.dumps(td))
    swapped["_sub_table_columns"][TABLE][1]["label"] = "成本"  # 两列都叫「本期发生额 / 成本」⇒ 不唯一、不认
    table2, _ = note_writer.locate_table(swapped, TABLE)
    assert note_writer.cell_key(table2, "end_cost") is None and note_writer.cell_key(table2, "end_revenue") is None


# ── SQLite 真 ORM ─────────────────────────────────────────────────────────────


def _note() -> dict:
    rows = [{"label": "主营业务", "values": [None] * 4}, {"label": "其他业务", "values": [None] * 4},
            {"label": "合计", "values": [None] * 4, "is_total": True, "row_type": "total"}]
    table = {"name": TABLE, "headers": ["项目", "收入", "成本", "收入", "成本"], "columns": COLUMNS, "rows": rows,
             "_column_groups": [{"group": "本期发生额", "start": 1, "span": 2}, {"group": "上期发生额", "start": 3, "span": 2}]}
    return {"_source": "workpaper", "_tables": [table], "rows": json.loads(json.dumps(rows)), "name": TABLE}


@pytest_asyncio.fixture
async def env(monkeypatch):
    async with make_env(monkeypatch) as e:
        idx, wp = uuid.uuid4(), uuid.uuid4()
        async with e.factory() as db:
            await db.execute(sa.text("UPDATE projects SET template_type = 'soe' WHERE id = :p"), {"p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D4')"),
                             {"i": str(idx), "p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(wp), "p": str(e.pid), "i": str(idx)})
            await db.commit()
        e.d4_wp_id = wp

        async def tier_a_load(self, db, project_id, year, wp_id):
            self._last_tb_data = TB.tb_data if self.wp_code == "D4" else None
            self._last_prior_pl = PRIOR if self.wp_code == "D4" else None
            return TierASources(formula=FormulaSources(tb=TB if self.wp_code == "D4" else None), template_type="soe")

        async def note_direct_load(self, db, project_id, year, wp_id):
            return NoteDirectSources(formula=FormulaSources(), template_type="soe")

        async def k1_load(self, db, project_id, year, wp_id):
            from app.services.formula_push.bindings.k1 import K1Sources

            self._last_tb_data = None
            return K1Sources(formula=FormulaSources(), template_type="soe")

        monkeypatch.setattr(TierAAnchorBinding, "load_sources", tier_a_load)
        monkeypatch.setattr(NoteDirectBinding, "load_sources", note_direct_load)
        monkeypatch.setattr(K1Binding, "load_sources", k1_load)
        await e.add_note(SECTION, _note(), title="营业收入、营业成本")
        yield e


async def _seed(env, items: dict[str, object]) -> None:
    async with env.factory() as db:
        for item, value in items.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.d4_wp_id), "i": item,
                "r": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
                "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


def _cells(note) -> dict[str, list]:
    return {r["label"]: r["values"] for r in note.table_data["_tables"][0]["rows"]}


def _input_refs(state) -> set[str]:
    attempt = (state.provenance or {}).get("applied_attempt") or {}
    return {str(a.get("source_ref") or a.get("kind")) for a in attempt.get("inputs") or []}


@pytest.mark.asyncio
async def test_note_writes_revenue_and_cost_columns(env) -> None:
    """D4-2 合计 = 试算表 6001 ⇒ 主营收入来源指 D4-1；其他业务明细没有行 ⇒ 取试算表；成本恒取试算表。"""
    await _seed(env, {"D4-2-rows": [_prod("甲", [100] * 12)]})
    await env.push(codes=["D4"])
    cells = _cells(await env.note(SECTION))
    assert cells["主营业务"] == [1200, 900, 1000, 800]
    assert cells["其他业务"] == [50, 30, 40, 20]
    assert cells["合计"] == [1250, 930, 1040, 820]
    refs = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/主营业务.end#end_revenue"])
    assert f"wp:{env.d4_wp_id}:D4-adj:main-total:current-aud" in refs and "trial_balance:6401" in refs
    other = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/其他业务.end#end_revenue"])
    assert "trial_balance:6051" in other and not any("D4-adj" in r for r in other)


@pytest.mark.asyncio
async def test_detail_not_matching_trial_balance_falls_back_with_warning(env) -> None:
    await _seed(env, {"D4-2-rows": [_prod("甲", [90] * 12)]})
    result = await env.push(codes=["D4"])
    assert _cells(await env.note(SECTION))["主营业务"][0] == 1200, "附注收入跟试算表（= 报表）"
    refs = _input_refs((await env.states())[f"note://{SECTION}/{TABLE}/主营业务.end#end_revenue"])
    assert "trial_balance:6001" in refs and not any("D4-adj" in r for r in refs)
    assert any("差 -120.00" in w for w in result.warnings), result.warnings


@pytest.mark.asyncio
async def test_linkage_seeds_from_ledger_and_brings_in_adjustment(env, monkeypatch) -> None:
    from app.core.config import settings
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.auto_data_resolvers import _d4_revenue
    from app.services.formula_hub import d1_adjustment_bringin, linkage_d4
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

    async def fake_ledger(_db, _pid, _year, **_kw):
        return {"rows": [{"product": "营业收入_批发", "months": [100] * 12, "annual": 1200}]}

    groups = {"6001": [], "6051": []}

    async def fake_groups(_db, _pid, _year, prefix):
        return groups[prefix]

    async def tb(*_a):
        return {"6001": 1230.0, "6051": None}

    monkeypatch.setattr(_d4_revenue, "_resolve_d4_ledger_monthly_by_product", fake_ledger)
    monkeypatch.setattr(d1_adjustment_bringin, "load_approved_groups", fake_groups)
    monkeypatch.setattr(linkage_d4, "_tb", tb)

    async with env.factory() as db:
        first = await link_workpaper(db, env.pid, 2025, "D4")
        await db.commit()
    assert first["status"] == "linked" and set(first["written"]) == {"D4-2-rows", "D4-2-seed-meta", "D4-7-monthly",
                                                                     "D4-7-seed-meta"}
    groups["6001"].append({"group_id": "g1", "type": "aje", "net": -30.0, "names": ["营业收入_批发"], "descriptions": [],
                           "no": "1", "parts": [{"net": -30.0, "dims": {}, "names": ["营业收入_批发"]}]})
    async with env.factory() as db:
        second = await link_workpaper(db, env.pid, 2025, "D4")
        await db.commit()
        entries = await _read_entries(db, env.d4_wp_id, "D4")
    assert second["status"] == "linked"
    row = json.loads(entries["D4-2-rows"][0])[0]
    assert row["auditAdjustment"] == 30 and row["months"] == [100] * 12
    async with env.factory() as db:
        again = await link_workpaper(db, env.pid, 2025, "D4")
        await db.commit()
        assert again["status"] == "unchanged" and again["written"] == []
        aud = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                     key=f"wp:{env.d4_wp_id}:D4-adj:main-total:current-aud")
        assert float(aud["value"]) == 1230
        total = await get_value_source(db, project_id=env.pid, year=2025, domain="wp",
                                       key=f"wp:{env.d4_wp_id}:D4-2-rows:total:currentUnadjusted")
        assert float(total["value"]) == 1200 and any(n["kind"] == "FOUR_TABLE" for n in total["upstream"])


@pytest.mark.asyncio
async def test_load_sources_also_reads_cost_accounts(monkeypatch) -> None:
    """附注成本列取 6401 / 6402：锚点公式只引用 6001 / 6051，取试算表时必须一并取成本科目（_NOTE_EXTRA_CODES）。"""
    from app.services.formula_push.bindings import tier_a

    asked: list[tuple[str, ...]] = []

    async def fake_tb(_db, _pid, _year, codes):
        asked.append(tuple(codes))
        return TB

    async def fake_prior(_db, _pid, _year, codes):
        asked.append(tuple(codes))
        return PRIOR

    async def fake_type(_db, _pid):
        return "soe"

    monkeypatch.setattr(tier_a, "load_tb_audited", fake_tb)
    monkeypatch.setattr(tier_a, "load_prior_pl", fake_prior)
    monkeypatch.setattr(tier_a, "_load_template_type", fake_type)
    binding = TierAAnchorBinding("D4", ("6001", "6051"))
    await binding.load_sources(None, uuid.uuid4(), 2025, None)
    assert asked == [("6001", "6051", "6401", "6402")] * 2
    other = TierAAnchorBinding("D3", ("2203",))
    asked.clear()
    await other.load_sources(None, uuid.uuid4(), 2025, None)
    assert asked == [("2203",)] * 2, "其他科目不多取"


@pytest.mark.asyncio
async def test_adjustment_approval_relinks_d3_d4_by_touched_accounts(monkeypatch) -> None:
    """调整分录审批 / 撤回事件：动到 2203 重关联 D3、动到 6001 / 6051 重关联 D4（不动的底稿不碰）。"""
    from types import SimpleNamespace

    from app.services.formula_hub import table_linkage as tl

    picked: list[list[str]] = []

    async def fake_run(_db, _pid, _year, *, codes, triggered_by=None):
        picked.append(sorted(codes))
        return {"results": []}

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def commit(self):
            return None

    monkeypatch.setattr(tl, "run_linkage", fake_run)
    monkeypatch.setattr("app.core.database.async_session", lambda: _Session())
    for touched in (["2203-01"], ["6051"], ["6001", "2203"], ["1601"]):
        await tl.on_adjustment_changed(SimpleNamespace(project_id=uuid.uuid4(), year=2025, account_codes=touched,
                                                       extra={}, actor_id=None))
    assert picked[:3] == [["D3"], ["D4"], ["D3", "D4"]]
    assert all(code not in ("D3", "D4") for code in (picked[3] if len(picked) > 3 else [])), "动 1601 不碰 D3 / D4"
