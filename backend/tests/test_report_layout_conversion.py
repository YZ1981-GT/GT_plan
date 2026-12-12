"""报表版式转换规则（data/report_layout_conversion.json + services/report_layout_conversion.py）守卫。

spec formula-hub-data-chain-closure §12：库内报表按致同国企 / 上市两版各一套；库内编码保留，同名重复行改为别名行
（ROW(留下的行)，不展示），合计按规则重建；展示按行次排、去别名行；种子加载不再往已有表里补行。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import report_layout_conversion as L
from app.services.report_layout_order import LayoutInfo, order_rows

BACKEND = Path(__file__).resolve().parents[1]


def _row(code, name, number, formula=None, source=None):
    return SimpleNamespace(row_code=code, row_name=name, row_number=number, formula=formula, formula_source=source)


# ---------------------------------------------------------------- 规则在致同版上可解析


@pytest.mark.parametrize("key", sorted(L.load_seed_layouts()), ids=lambda k: f"{k[0]}-{k[1]}")
def test_every_seed_table_resolves_total_rules(key):
    std, rt = key
    seed = L.load_seed_layouts()[key]
    fam = L.family_of(std)
    layout = [(r["row_code"], r["row_name"]) for r in seed]
    totals = L.build_total_formulas(fam, rt, layout)
    names = {c: L.raw_name(n) for c, n in layout}
    for code, formula in totals.items():
        refs = L._ROW_REF.findall(formula)
        assert refs, f"{std} {rt} {names[code]} 规则没有生成 ROW 公式"
        assert code not in refs
        assert all(r in names for r in refs), f"{std} {rt} {names[code]} 引用了版式外的编码"
    rules = (L.load_conversion()["totals"].get(fam) or {}).get(rt) or []
    assert len(totals) == len(rules)


def test_range_rules_skip_detail_rows_and_explicit_excludes():
    """区间合计不含「其中」明细、「#」行、显式排除行（国企流动资产合计不含库存商品（产成品）、其中：应收股利）。"""
    seed = L.load_seed_layouts()[("soe_standalone", "balance_sheet")]
    layout = [(r["row_code"], r["row_name"]) for r in seed]
    by_name = {L.raw_name(n): c for c, n in layout}
    totals = L.build_total_formulas("soe", "balance_sheet", layout)
    current = totals[by_name["流动资产合计"]]
    for detail in ("其中:应收股利", "其中:原材料", "库存商品(产成品)"):
        assert f"ROW('{by_name[detail]}')" not in current, detail
    for item in ("货币资金", "△结算备付金", "其他应收款", "存货", "其他流动资产"):
        assert f"ROW('{by_name[item]}')" in current, item
    non_current = totals[by_name["非流动资产合计"]]
    for detail in ("累计折旧", "固定资产减值准备", "其中:固定资产原价", "其中:特准储备物资"):
        assert f"ROW('{by_name[detail]}')" not in non_current, detail
    equity = totals[by_name["归属于母公司所有者权益合计"]]
    assert f"- ROW('{by_name['减:库存股']}')" in equity
    assert f"ROW('{by_name['实收资本']}')" not in equity  # 用实收资本净额


def test_listed_dividend_rows_stay_out_of_totals_and_inside_other_payables():
    """上市版「应收股利」「应付股利」是其他应收（付）款的其中项：不进合计，由其他应收（付）款公式包含。"""
    seed = L.load_seed_layouts()[("listed_standalone", "balance_sheet")]
    layout = [(r["row_code"], r["row_name"]) for r in seed]
    by_name = {L.raw_name(n): c for c, n in layout}
    totals = L.build_total_formulas("listed", "balance_sheet", layout)
    assert f"ROW('{by_name['应收股利']}')" not in totals[by_name["流动资产合计"]]
    assert f"ROW('{by_name['应付股利']}')" not in totals[by_name["流动负债合计"]]
    leaf = L.leaf_formulas("listed", "balance_sheet")
    assert "TB('1131'" in leaf["其他应收款"] and "TB('2232'" in leaf["其他应付款"]


def test_leaf_formula_names_exist_in_seed_layout():
    conv = L.load_conversion()
    for fam, tables in conv["leaf_formulas"].items():
        if fam.startswith("_"):
            continue
        for rt, rows in tables.items():
            for std in (f"{fam}_standalone", f"{fam}_consolidated"):
                names = {L.raw_name(r["row_name"]) for r in L.load_seed_layouts()[(std, rt)]}
                assert {L.raw_name(k) for k in rows} <= names, (std, rt)


def test_income_statement_formulas_come_from_seed():
    assert L.formula_from_seed("income_statement")
    assert not L.formula_from_seed("balance_sheet")
    assert "income_statement" not in L.load_conversion()["totals"]["soe"]


# ---------------------------------------------------------------- 对行


def test_plan_merges_duplicate_names_into_alias_and_marks_missing_rows_new():
    seed = [{"row_code": "BS-001", "row_number": 1, "row_name": "货币资金"},
            {"row_code": "BS-002", "row_number": 2, "row_name": "△结算备付金"},
            {"row_code": "BS-003", "row_number": 3, "row_name": "存货"},
            {"row_code": "BS-004", "row_number": 4, "row_name": "股东（或所有者）权益合计"}]
    live = [_row("BS-002", "货币资金", 2, "TB('1001','期末余额')"),
            _row("BS-010", "存货", 10, "TB('1405','期末余额')"),
            _row("BS-018", "存货", 18, "TB('1405','期末余额')"),
            _row("BS-091", "所有者权益合计", 91, "ROW('BS-010')"),
            _row("BS-099", "合计", 99, "ROW('BS-010')")]
    plan = L.plan_table(seed, live[:4], family="listed", report_type="balance_sheet")
    assert plan.ok
    assert [h.row_code if h else None for h in plan.assign] == ["BS-002", None, "BS-010", "BS-091"]
    assert plan.aliases == {"BS-018": "BS-010"}  # 被 ROW 引用的那行留下
    orphan = L.plan_table(seed, live, family="listed", report_type="balance_sheet")
    assert [o.row_code for o in orphan.orphans] == ["BS-099"] and not orphan.ok


def test_generic_other_rows_pair_by_section_not_by_order():
    """权益变动表三处「其他」按所在段落对行：库内行次混排时也不会把（六）其他配到「加：其他」。"""
    seed = [{"row_code": "EQ-001", "row_number": 1, "row_name": "一、上年年末余额"},
            {"row_code": "EQ-002", "row_number": 2, "row_name": "其他"},
            {"row_code": "EQ-003", "row_number": 3, "row_name": "三、本年增减变动金额"},
            {"row_code": "EQ-004", "row_number": 4, "row_name": "（二）利润分配"},
            {"row_code": "EQ-005", "row_number": 5, "row_name": "4．其他"},
            {"row_code": "EQ-006", "row_number": 6, "row_name": "（六）其他"}]
    live = [_row("EQ-001", "一、上期期末余额", 1), _row("EQ-005", "三、本期增减变动金额：", 5),
            _row("EQ-011", "（二）利润分配", 11), _row("EQ-016", "（六）其他", 16), _row("EQ-018", "4．其他", 18)]
    plan = L.plan_table(seed, live, family="listed", report_type="equity_statement")
    assert plan.ok
    assert [h.row_code if h else None for h in plan.assign] == ["EQ-001", None, "EQ-005", "EQ-011", "EQ-018", "EQ-016"]


def test_cross_version_rows_pair_soe_and_listed_equity_totals():
    rows = L.cross_version_rows("standalone")["balance_sheet"]
    pairs = {(r["soe"], r["listed"]) for r in rows}
    assert ("所有者权益合计", "股东（或所有者）权益合计") in pairs
    assert ("实收资本", "股本") in pairs
    assert any(r["soe"] == "△结算备付金" and r["listed"] is None for r in rows)


def test_translate_seed_formula_expands_sum_row_by_layout_position():
    seed = [{"row_code": f"IS-00{i}"} for i in range(1, 5)]
    layout = ["IS-010", "IS-030", "IS-020", "IS-099"]
    assert L.translate_seed_formula("SUM_ROW('IS-001','IS-003') - ROW('IS-004')", seed, layout) == \
        "(ROW('IS-010') + ROW('IS-030') + ROW('IS-020')) - ROW('IS-099')"
    assert L.translate_seed_formula("-TB('6702','本期发生额')", seed, layout) == "-TB('6702','本期发生额')"
    assert L.translate_seed_formula("ROW('BS-001')", seed, layout) == "ROW('BS-001')"


def test_remap_refs_points_alias_references_to_survivor_across_reports():
    sys.path.insert(0, str(BACKEND / "scripts" / "fix"))
    from unify_report_layout import remap_refs
    aliases = {"balance_sheet": {"BS-091": "BS-089"}, "income_statement": {"IS-073": "IS-031"}}
    assert remap_refs("ROW('BS-070') + ROW('BS-091')", aliases) == "ROW('BS-070') + ROW('BS-089')"
    assert remap_refs("ROW('IS-073')", aliases) == "ROW('IS-031')"
    assert remap_refs(None, aliases) is None


# ---------------------------------------------------------------- 展示顺序


def test_order_rows_sorts_by_row_number_and_drops_aliases():
    infos = {"balance_sheet": LayoutInfo(positions={"BS-002": 2, "BS-130": 3, "BS-015": 27}, aliases={"BS-018"})}
    rows = [{"report_type": "balance_sheet", "row_code": c} for c in ("BS-015", "BS-018", "BS-130", "BS-002")]
    assert [r["row_code"] for r in order_rows(rows, infos)] == ["BS-002", "BS-130", "BS-015"]
    kept = order_rows(rows, infos, drop_aliases=False)
    assert [r["row_code"] for r in kept] == ["BS-002", "BS-130", "BS-015", "BS-018"]


# ---------------------------------------------------------------- 种子加载不再补行


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def scalar_one_or_none(self):
        return None


class _FakeDb:
    def __init__(self, populated):
        self.populated = populated
        self.added = []

    async def execute(self, _q):
        if self.populated is not None:
            rows, self.populated = self.populated, None
            return _Result(rows)
        return _Result([])

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        return None


def test_load_seed_data_skips_tables_that_already_have_rows():
    from app.models.report_models import FinancialReportType
    from app.services.report_config_service import ReportConfigService

    blocks = L.load_seed_layouts()
    populated = [(FinancialReportType(rt), std) for std, rt in blocks]
    db = _FakeDb(populated)
    assert asyncio.run(ReportConfigService(db).load_seed_data()) == 0
    assert db.added == []
    empty = _FakeDb([])
    n = asyncio.run(ReportConfigService(empty).load_seed_data())
    assert n == len(empty.added) > 0


def test_equity_columns_take_equity_section_rows_by_position_not_code_number():
    """权益变动表推导的权益列只取资产负债表权益段的行：段起点按行的先后（行已按版式行次排），不按编码数字比。
    国企版负债段的「永续债」新编码 BS-153 大于权益段起点 BS-080，按编码比会把负债的永续债当成权益工具。"""
    from app.services.report_engine import _build_eq_col_values_from_bs_rows

    rows = [{"row_code": "BS-062", "row_name": "应付债券", "prior_period_amount": 300},
            {"row_code": "BS-153", "row_name": "永续债", "prior_period_amount": 100},
            {"row_code": "BS-080", "row_name": "所有者权益：", "prior_period_amount": 0},
            {"row_code": "BS-082", "row_name": "其他权益工具", "prior_period_amount": 5},
            {"row_code": "BS-112", "row_name": "永续债", "prior_period_amount": 5}]
    assert _build_eq_col_values_from_bs_rows(rows)["perpetual_bond"] == 5.0
