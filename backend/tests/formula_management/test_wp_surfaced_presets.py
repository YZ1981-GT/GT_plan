"""底稿公式管理 surfaced 条目：ACNR sheet 归属 + I1～I6 当前页预设投影（任务 12 / 13）。

公式管理左树的页节点取 ACNR ``sheet_code``，前端按 ``sheet_codes`` 逐项精确比对。
I1 审定表在 ACNR 的编码是 ``I1``（``I1-1`` 只是别名），只发 ``I1-1`` 的条目选中该页时永远不显示。

spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/
"""
from __future__ import annotations

import types

import pytest

import app.routers.wp_formula as wp_formula_router
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
from app.services.acnr.catalog import CatalogIndex, get_catalog
from app.services.formula_management import preset_library
from app.services.formula_management import wp_surfaced_presets as sp
from app.services.formula_management.preset_library import PresetEntry


def _sheet(code: str, name: str, parent: str, aliases=()) -> dict:
    return {"addr_id": f"{parent}/{code}", "parent_wp_code": parent, "sheet_code": code,
            "sheet_name": name, "sheet_name_aliases": list(aliases)}


#: 与真实目录同形：I1 审定表编码 I1、别名 I1-1；I2 有两条同名「审定表I2-1」（编码 I2 / I2-1）。
_INDEX = CatalogIndex({"version": "1", "registry_version": "20260101000000", "cells": [], "sheets": [
    _sheet("I1", "审定表I1", "I1", ("无形资产", "I1-1", "审定表I1-1")),
    _sheet("I1-2", "明细表I1-2", "I1"),
    _sheet("I2", "审定表I2-1", "I2", ("开发支出",)),
    _sheet("I2-1", "审定表I2-1", "I2", ("开发支出审定表",)),
]})


@pytest.mark.parametrize(("base", "text", "expected"), [
    ("I1", "审定表I1", "I1"),          # sheet 名
    ("I1", "I1-1", "I1"),              # 别名 → ACNR 编码
    ("I1", "明细表I1-2", "I1-2"),
    ("I2", "审定表I2-1", "I2-1"),      # 同名两条，按编码词元裁决
    ("I1", "摊销测算表（不含减值）I1-10（剩余年限法）", None),  # 目录无此页：判不出，不按名称猜
    ("I1", "", None),
    ("I1", None, None),
    ("I9", "审定表I9", None),          # 底稿不在目录
])
def test_resolve_acnr_sheet_code_uses_exact_identity_only(base, text, expected):
    assert sp.resolve_acnr_sheet_code(base, text, index=_INDEX) == expected


def test_resolve_acnr_sheet_code_fails_open_when_catalog_unavailable(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("catalog 加载失败")

    monkeypatch.setattr(sp.exact_identity, "sheet_of", broken)
    assert sp.resolve_acnr_sheet_code("I1", "审定表I1") is None
    assert sp.with_acnr_sheet_code("I1", "I1-1") == ["I1-1"]


@pytest.mark.parametrize(("code", "expected"), [
    ("I1-1", ["I1-1", "I1"]),   # 别名：追加 ACNR 编码，原编码保留
    ("I1-2", ["I1-2"]),         # 本身就是 ACNR 编码：不变
    ("I1-10", ["I1-10"]),       # 目录无此页：不变
])
def test_with_acnr_sheet_code_only_appends(code, expected):
    assert sp.with_acnr_sheet_code("I1", code, index=_INDEX) == expected


def _preset(sheet: str | None, cell: str, expression: str = "TB('1701','期末余额')") -> PresetEntry:
    return PresetEntry(page_key="workpaper:I1", target_cell=cell, expression=expression,
                       formula_type="auto_calc", source="prefill", description=f"{cell}说明", sheet_name=sheet)


def test_i_cycle_preset_rows_projection(monkeypatch):
    presets = [
        _preset("审定表I1", "期初余额"),
        _preset("明细表I1-2", "累计摊销_期末", "LEDGER('1702','贷','全年')"),
        _preset("摊销测算表（不含减值）I1-10（剩余年限法）", "1月摊销"),   # 目录无此页 → 跳过
        _preset(None, "无页"),                                              # 无 sheet → 跳过
        _preset("I1-1", "期初余额"),                                         # 别名指回同一格 → 去重跳过
    ]
    seen_pages: list[str] = []

    def fake_find(page_key, **_kw):
        seen_pages.append(page_key)
        return list(presets)

    monkeypatch.setattr(preset_library, "find_presets_for_page", fake_find)

    def gate(expression):
        return (["LEDGER"], [{"function": "LEDGER", "reason": "序时账取数由底稿预填充承担"}]) \
            if "LEDGER(" in (expression or "") else ([], [])

    rows = sp.i_cycle_preset_rows("I1", gate, index=_INDEX)
    assert seen_pages == ["workpaper:I1"]
    assert [(r["id"], r["sheet_codes"]) for r in rows] == [
        ("I1-preset-I1-期初余额", ["I1"]),
        ("I1-preset-I1-2-累计摊销_期末", ["I1-2"]),
    ]
    first, second = rows
    assert first["readonly"] is True and first["kind"] == "surfaced"
    assert first["formula_source"] == sp.PRESET_SOURCE and first["formula_source"].startswith("公式预设(")
    assert first["sheet_name"] == "审定表I1" and first["target_cell"] == "期初余额"
    assert first["execution_state"] == "supported" and first["unsupported_functions"] == []
    assert second["execution_state"] == "unsupported"
    assert second["unsupported_functions"] == ["LEDGER"] and "序时账" in second["execution_issues"][0]["reason"]


#: 真实目录缺的两张 I 类页（prefill_formula_mapping 有预设，ACNR 没有该 sheet）—— 只许变短。
_KNOWN_ACNR_GAPS = {
    ("I1", "摊销测算表（不含减值）I1-10（剩余年限法）"),
    ("I4", "摊销测算表I4-7（工作量法）"),
}


def test_real_presets_land_on_real_acnr_nodes():
    """真实预设 × 真实 ACNR 目录：每行都落在本底稿真实存在的页节点上，跳过的只有登记的目录缺页。"""
    catalog = get_catalog()
    skipped: set[tuple[str, str]] = set()
    for base in sorted(sp.I_CYCLE_BASES):
        codes = {s.get("sheet_code") for s in catalog.sheets_by_parent.get(base, [])}
        rows = sp.i_cycle_preset_rows(base, lambda _e: ([], []))
        assert rows, f"{base} 当前页预设一条都没投影出来"
        assert len({r["id"] for r in rows}) == len(rows)
        for row in rows:
            assert row["sheet_codes"][0] in codes, row
        projected = {(row["sheet_name"], row["target_cell"]) for row in rows}
        for preset in preset_library.find_presets_for_page(f"workpaper:{base}"):
            if (preset.sheet_name, preset.target_cell) not in projected:
                skipped.add((base, preset.sheet_name or ""))
    assert skipped == _KNOWN_ACNR_GAPS, "ACNR 补了页就把它移出登记；新增缺页须先查目录"
    audit_rows = [r for r in sp.i_cycle_preset_rows("I1", lambda _e: ([], [])) if r["sheet_name"] == "审定表I1"]
    assert audit_rows and all(r["sheet_codes"] == ["I1"] for r in audit_rows), "I1 审定表在 ACNR 的编码是 I1"


@pytest.mark.parametrize(("wp_code", "expected"), [
    ("I1", True), ("I1-2", True), ("I6-3", True), ("I1-10", True),
    ("I1A", False), ("I10", False), ("I7", False), ("IA", False), ("D1-1", False), ("", False), (None, False),
])
def test_is_i_cycle_wp_and_save_receipt(wp_code, expected):
    assert sp.is_i_cycle_wp(wp_code) is expected
    receipt = sp.i_cycle_save_receipt(wp_code)
    if expected:
        assert receipt == {"writeback_state": "definition_only", "writeback_message": sp.DEFINITION_ONLY_MESSAGE}
        assert "未直接写入当前页" in receipt["writeback_message"]
    else:
        assert receipt == {}


async def _surfaced(monkeypatch, wp_code: str) -> list[dict]:
    async def fake_code(_db, _wp):
        return wp_code

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    return await wp_formula_router._build_surfaced_formulas(None, types.SimpleNamespace(id=None, project_id=None))


async def test_i1_surfaced_meta_instance_and_presets(monkeypatch):
    """I1 已元数据化（spec formula-center-subject-rollout 批 3~5 / a8bb971f5）：
    实例分支给出 59 条元数据条目（id 前缀 ``I1:``，静态目录 ``I1-surfaced-`` 已随
    META_SUBJECTS 接管退役），I 类当前页预设仍照常追加（不得被实例分支短路）。"""
    rows = await _surfaced(monkeypatch, "I1")
    presets = [r for r in rows if r.get("formula_source") == sp.PRESET_SOURCE]
    catalog = [r for r in rows if r["id"].startswith("I1:")]
    expected_catalog = sum(len(entries) for entries in CYCLE_SHEET_FORMULAS["I1"].values())
    assert presets and len(catalog) == expected_catalog
    assert {r["sheet_codes"][0] for r in presets if r["sheet_name"] == "审定表I1"} == {"I1"}
    i11 = [r for r in catalog if r["row_code"] == "I1-1"]
    assert i11 and all(r["sheet_codes"] == ["I1-1", "I1"] for r in i11), "目录别名 I1-1 须补 ACNR 编码 I1"
    i12 = [r for r in catalog if r["row_code"] == "I1-2"]
    assert i12 and all(r["sheet_codes"] == ["I1-2"] for r in i12)


async def test_alias_fix_applies_to_other_cycles_too(monkeypatch):
    """同型：D5 审定表在 ACNR 的编码是 D5，元数据写 D5-1 / 附注页（归到 D5-1）。

    D5 起改读元数据（spec formula-center-subject-rollout 批 1）：实例服务组条目时经同一个
    ``with_acnr_sheet_code`` 补 ACNR 编码（这里没有库，实例读不到 ⇒ 元数据原样带 degraded，sheet_codes 同样补齐）。"""
    rows = await _surfaced(monkeypatch, "D5")
    aliased = [r for r in rows if r["row_code"] == "D5-1"]
    assert aliased and all(r["id"].startswith("D5:") for r in aliased)
    assert all(r["sheet_codes"] == ["D5-1", "D5"] for r in aliased)
    assert not [r for r in rows if r.get("formula_source") == sp.PRESET_SOURCE], "预设投影只给 I 类"
