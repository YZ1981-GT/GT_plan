"""合并附注种子：同名报表行组里的版式别名行不算「公式不一致」（PHASE3A 报告 C2 (b)，``consol_note_seed_alias_filter``）。

① 现行国企 / 上市合并报表配置（2026-12-22 共享库只读导出，``fixtures/consol_report_config_20261222.json``）× 真模板：
   新规划 ⊇ 旧规划（删除 0、改动 0），新增的格逐个钉死；旧规划 = 把过滤换回恒等函数，即改动前的行为。
② 不误删：别名目标不在本组、目标行没有公式（BS-059 / BS-117 真实形态）、带系数或常数、互为别名 ⇒ 照旧参与判定。
模板文件（``backend/data/consol_note_sections_*.json`` / ``note_template_*.json``）改动后新增格清单可能要随之更新。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.services import consol_note_formula_service as svc
from app.services.consol_note_seed_alias_filter import alias_target, drop_layout_aliases
from app.services.consol_report_values import ReportRow

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "consol_report_config_20261222.json"

#: 改动前后规划之差（与 tmp_consol_realrun/phase4/code1_plan_seed_diff.txt 第 2 步只读对比一致）
ADDED = {
    "soe": {
        ("五-10-1", 11, 3): "REPORT('BS-010')", ("五-33-1", 4, 1): "REPORT('BS-041')",
        ("五-34-1", 4, 1): "REPORT('BS-042')", ("五-41-1", 10, 1): "REPORT('BS-049')",
        ("五-42-1", 3, 1): "REPORT('BS-050')", ("五-53-1", 2, 1): "REPORT('BS-064')",
        ("五-55-1", 8, 1): "REPORT('BS-065')", ("五-56-1", 3, 4): "REPORT('BS-066')",
        ("五-57-1", 3, 1): "REPORT('BS-068')", ("五-60-1", 2, 4): "REPORT('BS-083')",
        ("五-62-1", 6, 4): "REPORT('BS-087')", ("五-76-1", 7, 1): "REPORT('IS-020')",
        ("五-77-1", 8, 1): "REPORT('IS-021')", ("五-78-1", 3, 1): "REPORT('IS-023')",
    },
    "listed": {("五-52-1", 3, 1): "REPORT('BS-068')", ("五-55-1", 2, 4): "REPORT('BS-083')"},
}
TOTALS = {"soe": (41, 55), "listed": (54, 56)}
AMBIGUOUS_BEFORE = {"soe": 35, "listed": 13}
#: 「去掉全部 layout_alias 行」会丢、收窄规则必须保留的格（别名目标没有公式 / 不在本组）
MUST_KEEP = {
    "soe": {("五-35-1", 3, 1): "REPORT('BS-059')", ("五-61-1", 3, 4): "REPORT('BS-117')"},
    "listed": {("五-12-1", 5, 1): "REPORT('BS-016')", ("五-13-1", 13, 1): "REPORT('BS-017')",
               ("五-43-1", 6, 1): "REPORT('BS-057')", ("五-44-1", 5, 1): "REPORT('BS-058')"},
}


def _fixture_rows(tt: str) -> list[ReportRow]:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))[f"{tt}_consolidated"]
    return [ReportRow(t, code, name, n, f, indent, total) for t, code, n, f, name, indent, total in rows]


def _plan(tt: str, rows: list[ReportRow]) -> dict[tuple[str, int, int], str]:
    plan = svc.plan_seed(tt, svc.consol_note_tables(tt), svc.single_note_sections(tt), rows)
    return {(c.section_id, c.row_index, c.col_index): c.formula for c in plan.cells}


@pytest.mark.parametrize("tt", ["soe", "listed"])
def test_current_report_rows_plan_only_adds_cells(tt, monkeypatch):
    """①：现行报表配置下，过滤后的规划 = 改动前规划 + 钉死的新增格，删除 0、改动 0。"""
    rows = _fixture_rows(tt)
    new = _plan(tt, rows)
    _unique, ambiguous_after = svc.report_rows_by_name(rows)
    monkeypatch.setattr(svc, "drop_layout_aliases", lambda members: list(members))   # 改动前的行为
    old = _plan(tt, rows)
    _unique, ambiguous_before = svc.report_rows_by_name(rows)

    assert (len(old), len(new)) == TOTALS[tt]
    assert {k: v for k, v in old.items() if new.get(k) != v} == {}, "收窄过滤不能删、也不能改原有种子格"
    assert {k: v for k, v in new.items() if k not in old} == ADDED[tt]
    assert MUST_KEEP[tt].items() <= new.items(), "别名目标没有公式 / 不在本组的章节必须照旧种"
    assert len(ambiguous_before) == AMBIGUOUS_BEFORE[tt] and ambiguous_after == {}


def _row(code: str, name: str, formula: str | None, n: int = 0) -> ReportRow:
    return ReportRow("balance_sheet", code, name, n, formula)


def _report_total(rows: list[ReportRow], chapter: str) -> list[str]:
    table = {"section_id": "五-9-1", "parent_section": chapter, "title": chapter,
             "headers": ["项  目", "期末余额", "期初余额"], "rows": [["甲", "", ""], ["合  计", "", ""]]}
    plan = svc.plan_seed("soe", [table], [], rows)
    return [c.formula for c in plan.cells] or [s["reason"] for s in plan.skipped]


def test_alias_whose_target_has_no_formula_is_kept():
    """②（BS-059 / BS-117 真实形态）：目标行同名但没有公式、不进分组 ⇒ 组里只有别名行自己，照旧种。"""
    rows = [_row("BS-043", "衍生金融负债", None, 1), _row("BS-059", "衍生金融负债", "ROW('BS-043')", 2)]
    assert _report_total(rows, "衍生金融负债") == ["REPORT('BS-059')"]


def test_alias_whose_target_is_outside_the_group_is_kept():
    """②：别名目标是别的名字的行 ⇒ 不是「同组另一行」，不去掉；同组公式仍不一致 ⇒ 照旧不种并说明。"""
    rows = [_row("BS-050", "其他应付款", "TB('2241','期末余额')", 1), _row("BS-075", "其他应付款", "ROW('BS-099')", 2),
            _row("BS-099", "负债和所有者权益总计", "TB('2241','期末余额')", 3)]
    assert drop_layout_aliases(rows[:2]) == rows[:2]
    reasons = _report_total(rows, "其他应付款")
    assert len(reasons) == 1 and "同名报表行公式不一致" in reasons[0] and "BS-075" in reasons[0]


def test_alias_of_a_member_resolves_the_group():
    """同组主行 + 别名行（版式归一后的真实形态）⇒ 取主行；ROW 与 REPORT 两种写法都算别名。"""
    for alias in ("ROW('BS-041')", "REPORT('BS-041')"):
        rows = [_row("BS-041", "短期借款", "TB('2001','期末余额')", 1), _row("BS-055", "短期借款", alias, 2)]
        assert drop_layout_aliases(rows) == rows[:1]
        assert _report_total(rows, "短期借款") == ["REPORT('BS-041')"]


@pytest.mark.parametrize("formula", ["ROW('BS-041') * 2", "ROW('BS-041') + 1", "-ROW('BS-041')",
                                     "ROW('BS-041') + ROW('BS-055')", "ROW('BS-055')"])
def test_scaled_shifted_combined_or_self_reference_is_not_an_alias(formula):
    """系数不是 1、带常数、多于一项、引用自己 ⇒ 不是版式别名，照旧参与判定。"""
    rows = [_row("BS-041", "短期借款", "TB('2001','期末余额')", 1), _row("BS-055", "短期借款", formula, 2)]
    assert alias_target(formula) != "BS-041"
    assert drop_layout_aliases(rows) == rows
    assert "同名报表行公式不一致" in _report_total(rows, "短期借款")[0]


def test_mutual_aliases_and_two_real_formulas_stay_ambiguous():
    """全是互相引用的别名 ⇒ 原样返回；去掉别名后仍有两种公式 ⇒ 仍不确定，原因只列真正冲突的行。"""
    mutual = [_row("BS-001", "甲", "ROW('BS-002')", 1), _row("BS-002", "甲", "ROW('BS-001')", 2)]
    assert drop_layout_aliases(mutual) == mutual
    rows = [_row("BS-010", "存货", "TB('1401','期末余额')", 1), _row("BS-011", "存货", "TB('1405','期末余额')", 2),
            _row("BS-018", "存货", "ROW('BS-010')", 3)]
    _unique, ambiguous = svc.report_rows_by_name(rows)
    (reason,) = ambiguous.values()
    assert "BS-010" in reason and "BS-011" in reason and "BS-018" not in reason


@st.composite
def _groups(draw):
    size = draw(st.integers(1, 5))
    codes = [f"BS-{i:03d}" for i in range(1, size + 1)]
    rows = []
    for i, code in enumerate(codes):
        other = draw(st.sampled_from([c for c in codes if c != code] or [code]))
        formula = draw(st.sampled_from([
            f"TB('{1001 + i}','期末余额')", f"ROW('{other}')", f"REPORT('{other}')", f"ROW('{code}')",
            "ROW('IS-999')", f"ROW('{other}') * 2",
        ]))
        rows.append(_row(code, "同名项目", formula, i))
    return rows


@settings(max_examples=5, deadline=None)
@given(_groups())
def test_only_rows_aliasing_another_member_are_ever_dropped(rows):
    """②（性质）：结果非空、保持原次序；被去掉的行公式恰为同组另一行；别名行留下只可能是全组都是别名。"""
    kept = drop_layout_aliases(rows)
    codes = {r.row_code for r in rows}

    def is_alias(r: ReportRow) -> bool:
        return alias_target(r.formula) in codes - {r.row_code}

    assert kept and [r for r in rows if r in kept] == kept
    assert all(is_alias(r) for r in rows if r not in kept)
    if any(is_alias(r) for r in kept):
        assert kept == rows and all(is_alias(r) for r in rows)
