"""D2-2 明细跟随四表（spec formula-hub-data-chain-closure §8.11）：按客户名逐行合并，只动四表列，手工优先。"""
from __future__ import annotations

import json
from collections import namedtuple

import pytest

from app.services.formula_hub import d2_detail_seed as s
from tests.formula_hub.test_d2_push_note import env  # noqa: F401

Aux = namedtuple("Aux", "aux_name opening debit credit closing")
SEGS = [("within1", "1年以内", 0), ("y1to2", "1-2年", 366)]


def _row(name, prior, debit, credit, **extra):
    row = {"rowId": f"r-{name}", "customerName": name, "priorUnadjusted": prior, "priorAje": 0, "priorRje": 0,
           "debitOccurrence": debit, "creditOccurrence": credit, "reclassification": 0, "currentAje": 0, "currentRje": 0,
           "creditRiskClassification": "账龄组合", "agingAudited": {"within1": prior + debit - credit}, **extra}
    return s.recalc_row(row)


def _by_name(rows):
    return {r["customerName"]: r for r in rows}


def test_recalc_row_matches_template_chain() -> None:
    row = s.recalc_row({"priorUnadjusted": 100, "priorAje": 5, "priorRje": -1, "debitOccurrence": 50, "creditOccurrence": 30,
                        "reclassification": 2, "currentAje": 7, "currentRje": -3})
    assert (row["priorAudited"], row["endBalance"], row["currentUnadjusted"], row["currentAudited"]) == (104, 120, 122, 126)


def test_first_run_adopts_matching_rows_adds_new_customers_and_keeps_manual_ones() -> None:
    rows = [_row("甲", 100, 50, 30), _row("乙", 10, 0, 0)]
    entries = [Aux("甲", 100, 50, 30, 120), Aux("乙", 11, 0, 0, 11), Aux("丙", 0, 9, 1, 8)]
    new, meta, report = s.plan(json.dumps(rows), entries, None, SEGS)
    by = _by_name(new)
    assert report["added"] == ["丙"] and report["manual"] == ["乙"] and not report["updated"]
    assert meta == {"甲": [100, 50, 30], "丙": [0, 9, 1]}, "乙 与四表不同又没有种子记录 ⇒ 当手工，不跟随"
    assert by["丙"]["currentAudited"] == 8 and by["丙"]["creditRiskClassification"] == "" and by["丙"]["agingAudited"] == {
        "within1": 0, "y1to2": 0}
    assert by["乙"]["priorUnadjusted"] == 10


def test_follows_four_tables_only_where_nobody_edited_since_last_seed() -> None:
    rows = [_row("甲", 100, 50, 30, currentAje=5, creditRiskClassification="单项计提"), _row("乙", 99, 0, 0)]
    meta = json.dumps({"甲": [100, 50, 30], "乙": [10, 0, 0]})
    entries = [Aux("甲", 200, 60, 10, 250), Aux("乙", 12, 0, 0, 12)]
    new, new_meta, report = s.plan(json.dumps(rows), entries, meta, SEGS)
    by = _by_name(new)
    assert report["updated"] == ["甲"] and report["manual"] == ["乙"]
    assert (by["甲"]["priorUnadjusted"], by["甲"]["debitOccurrence"], by["甲"]["creditOccurrence"]) == (200, 60, 10)
    assert by["甲"]["currentAudited"] == 255 and by["甲"]["creditRiskClassification"] == "单项计提", "人工列不动"
    assert by["乙"]["priorUnadjusted"] == 99 and new_meta["乙"] == [10, 0, 0], "手工改过的行保留上次种子，不跟随"


def test_customer_gone_from_four_tables_is_zeroed_only_if_untouched() -> None:
    rows = [_row("甲", 100, 0, 0), _row("乙", 5, 0, 0), _row("丁", 7, 0, 0)]
    meta = json.dumps({"甲": [100, 0, 0], "乙": [6, 0, 0]})
    new, _meta, report = s.plan(json.dumps(rows), [], meta, SEGS)
    by = _by_name(new)
    assert report["cleared"] == ["甲"] and by["甲"]["currentAudited"] == 0
    assert by["乙"]["priorUnadjusted"] == 5 and by["丁"]["priorUnadjusted"] == 7, "改过的 / 没种子记录的不清"


def test_row_deleted_by_user_is_not_added_back() -> None:
    new, meta, report = s.plan(json.dumps([_row("甲", 1, 0, 0)]), [Aux("甲", 1, 0, 0, 1), Aux("乙", 2, 0, 0, 2)],
                               json.dumps({"甲": [1, 0, 0], "乙": [2, 0, 0]}), SEGS)
    assert new is None and report["deleted"] == ["乙"] and meta["乙"] == [2, 0, 0], "种子记录保留 ⇒ 之后也不补回"


def test_duplicate_names_are_not_followed_and_no_change_returns_none() -> None:
    rows = [_row("甲", 1, 0, 0), _row("甲", 2, 0, 0)]
    new, _meta, report = s.plan(json.dumps(rows), [Aux("甲", 5, 0, 0, 5)], None, SEGS)
    assert new is None and report["duplicates"] == ["甲"]
    same, meta, _r = s.plan(json.dumps([_row("乙", 3, 0, 0)]), [Aux("乙", 3, 0, 0, 3)], None, SEGS)
    assert same is None and meta == {"乙": [3, 0, 0]}
    assert s.plan("{bad", [], None, SEGS)[0] is None


def test_report_text_names_what_happened() -> None:
    text = s.report_text({"added": ["丙"], "manual": ["乙"], "updated": [], "cleared": [], "duplicates": []}, 3)
    assert text == ("按 1122 客户辅助余额归集 3 户；新增 1 户（丙）；手工改过未跟随 1 户（乙）；"
                    "要让这些行重新跟随四表：在 D2-2 点「从余额表导入」并选「用余额表覆盖」")
    assert "从余额表导入" not in s.report_text({"added": ["丙"]}, 1)


@pytest.mark.asyncio
async def test_seed_detail_is_gated_by_the_same_switches_as_d1(monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False, raising=False)
    assert await s.seed_detail(None, None, 2025, {}, SEGS) == ({}, None)


@pytest.mark.asyncio
async def test_linkage_seeds_empty_detail_then_follows_and_respects_manual_edit(env, monkeypatch) -> None:  # noqa: F811
    """统一刷新的关联一步：空明细按四表落库（CAS），再跑不动；四表变了跟随，手工改过的行不跟随。"""
    from types import SimpleNamespace

    from app.core.config import settings
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.d_cycle_extraction import d_aux_import
    from app.services.formula_hub import linkage_d2
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.formula_push.engine import _read_entries

    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__]))
        await db.commit()
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", True, raising=False)
    aux = {"entries": [Aux("甲", 100, 50, 30, 120), Aux("乙", 10, 0, 0, 10)]}

    async def fake_aggregate(db, project_id, year, wp_code):
        assert wp_code == "D2"
        return SimpleNamespace(entries=aux["entries"], reason="ok", aux_type="客户", prefixes=["1122"])

    async def segments(*_a):
        return SEGS

    async def no_tb(*_a):
        return None

    monkeypatch.setattr(d_aux_import, "aggregate_d_cycle_aux", fake_aggregate)
    monkeypatch.setattr(linkage_d2, "_segments", segments)
    monkeypatch.setattr(linkage_d2, "_tb_1122", no_tb)

    async def rows_now():
        async with env.factory() as db:
            snap = await _read_entries(db, env.d2_wp_id, "D2")
        return {r["customerName"]: r for r in json.loads(snap["D2-detail-rows"][0])}

    async with env.factory() as db:
        first = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    assert first["status"] == "linked" and set(first["written"]) == {"D2-detail-rows", "D2-seed-meta"}
    assert first["detail_seed"]["added"] == ["甲", "乙"]
    assert (await rows_now())["甲"]["currentAudited"] == 120

    async with env.factory() as db:
        again = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    assert again["status"] == "unchanged" and again["written"] == []

    # 乙 被人手工改成 11；四表 甲 变成 200 / 乙 变成 12
    rows = await rows_now()
    rows["乙"]["priorUnadjusted"] = 11
    s.recalc_row(rows["乙"])
    async with env.factory() as db:
        snap = await _read_entries(db, env.d2_wp_id, "D2")
        assert await linkage_d2._write(db, env.pid, 2025, env.d2_wp_id, snap,
                                       {"D2-detail-rows": json.dumps(list(rows.values()), ensure_ascii=False)}) is None
        await db.commit()
    aux["entries"] = [Aux("甲", 200, 50, 30, 220), Aux("乙", 12, 0, 0, 12)]
    async with env.factory() as db:
        third = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    after = await rows_now()
    assert third["status"] == "linked" and third["detail_seed"]["updated"] == ["甲"] and third["detail_seed"]["manual"] == ["乙"]
    assert after["甲"]["currentAudited"] == 220 and after["乙"]["priorUnadjusted"] == 11
