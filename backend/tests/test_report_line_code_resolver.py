"""报表行映射编码按项目有效配置解析（D5~D7 实测 2026-12-11）。

seed 的行编码按 report_config_seed.json 版式生成，运行时 report_config 是另一套版式；
映射以行名为准，编码按项目有效配置现解析（report_line_code_resolver）。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.services.report_line_code_resolver import build_line_index

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON


def _r(n, code, name, *, total=False, formula=None):
    return SimpleNamespace(row_number=n, row_code=code, row_name=name,
                           is_total_row=total, formula=formula)


def test_duplicate_name_prefers_row_referenced_by_total():
    """国企资产负债表两套版式混排：「短期借款」BS-041（进流动负债合计）与 BS-055 同名。"""
    idx = build_line_index([
        _r(30, "BS-030", "短期借款"),  # 行号更小但不进任何合计：不能因为行号小就选它
        _r(41, "BS-041", "短期借款"),
        _r(54, "BS-054", "流动负债合计", total=True, formula="ROW('BS-041') + ROW('BS-042')"),
        _r(55, "BS-055", "短期借款"),
    ])
    assert idx.resolve("短期借款") == ("BS-041", "短期借款")


def test_sum_row_range_counts_as_referenced():
    idx = build_line_index([
        _r(5, "BS-005", "存货"),
        _r(8, "BS-008", "预付款项"),
        _r(10, "BS-010", "存货"),
        _r(11, "BS-011", "合计", total=True, formula="SUM_ROW('BS-008','BS-010')"),
    ])
    assert idx.resolve("存货")[0] == "BS-010"


def test_normalized_name_reaches_main_layout_row():
    """seed 写「实收资本」，主表行写「实收资本（或股本）」（进合计），另一版式行写「实收资本」。"""
    idx = build_line_index([
        _r(81, "BS-081", "实收资本（或股本）"),
        _r(89, "BS-089", "所有者权益合计", total=True, formula="ROW('BS-081')"),
        _r(102, "BS-102", "实收资本"),
    ])
    assert idx.resolve("实收资本") == ("BS-081", "实收资本（或股本）")


def test_unreferenced_duplicates_take_exact_then_lowest_row():
    idx = build_line_index([_r(30, "IS-030", "其中：利息费用"), _r(8, "IS-008", "利息费用"),
                            _r(40, "IS-040", "利息费用")])
    assert idx.resolve("利息费用")[0] == "IS-008"


def test_missing_name_and_total_rows_are_not_targets():
    idx = build_line_index([_r(15, "BS-015", "流动资产合计", total=True, formula="ROW('BS-002')"),
                            _r(2, "BS-002", "货币资金")])
    assert idx.resolve("应收利息") is None
    assert idx.resolve("流动资产合计") is None


# ---------------------------------------------------------------------------
# ai_suggest_mappings 接线：编码跟项目有效配置走，不跟 seed 编码走
# ---------------------------------------------------------------------------

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    from app.models.base import Base

    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)() as s:
        yield s


async def _seed_live_layout(db: AsyncSession, standard: str) -> None:
    """运行时版式：BS-006 应收账款 / BS-008 预付款项（seed 给 1122 的是 BS-008）。"""
    from app.models.report_models import FinancialReportType, ReportConfig

    bs = FinancialReportType.balance_sheet
    for n, code, name, total, f in [
        (2, "BS-002", "货币资金", False, None),
        (6, "BS-006", "应收账款", False, None),
        (8, "BS-008", "预付款项", False, None),
        (15, "BS-015", "流动资产合计", True, "ROW('BS-002') + ROW('BS-006') + ROW('BS-008')"),
        (41, "BS-041", "短期借款", False, None),
        (54, "BS-054", "流动负债合计", True, "ROW('BS-041')"),
        (55, "BS-055", "短期借款", False, None),
    ]:
        db.add(ReportConfig(report_type=bs, row_number=n, row_code=code, row_name=name,
                            indent_level=1, is_total_row=total, formula=f,
                            applicable_standard=standard))
    await db.flush()


@pytest.mark.asyncio
async def test_ai_suggest_uses_live_codes_and_skips_missing_rows(db: AsyncSession):
    from tests.test_report_line_mapping import _create_test_project, _setup_standard_and_mappings

    from app.models.audit_platform_models import ReportType
    from app.services import report_line_mapping_service as svc

    project = await _create_test_project(db)
    await _setup_standard_and_mappings(db, project.id)
    std = await svc._get_project_applicable_standard(project.id, db)
    assert svc._lookup_report_line_from_seed("1122", std)[0] == "BS-008", "前提：seed 编码是另一版式"
    await _seed_live_layout(db, std)

    await svc.ai_suggest_mappings(project.id, db)
    got = {m.standard_account_code: m.report_line_code
           for m in await svc.get_mappings(project.id, db, ReportType.balance_sheet.value)}
    assert got["1122"] == "BS-006"
    assert got["1001"] == "BS-002"
    assert got["2001"] == "BS-041", "同名两行取进合计的那一行"
    # 运行时只配了资产负债表 ⇒ 利润表没有索引，保留 seed 编码（不是凭空作废）
    is_rows = await svc.get_mappings(project.id, db, ReportType.income_statement.value)
    assert is_rows, "利润表未配置时沿用 seed，不因资产负债表配置而丢掉"


#: (seed 行名, 版式行名) 同一行的不同写法：上市版资产负债表写「股本」，运行时写「实收资本（或股本）」
_SAME_LINE = {("实收资本", "股本")}


def test_seed_names_match_seed_layout_rows():
    """seed 行名与它所依据的 report_config_seed.json 同编码行一致（行名才是映射依据）。"""
    import json
    from pathlib import Path

    from app.services.four_table.report_config_account_names import normalize_name

    data = Path(__file__).resolve().parents[1] / "data"
    layout = {}
    for blk in json.loads((data / "report_config_seed.json").read_text(encoding="utf-8-sig")):
        for r in blk["rows"]:
            layout[(blk["applicable_standard"], blk["report_type"], r["row_code"])] = r["row_name"]
    seed = json.loads((data / "account_to_report_line_seed.json").read_text(encoding="utf-8-sig"))
    bad = [
        (std, e["standard_account_code"], e["report_line_code"], e["report_line_name"],
         layout.get((std, e["report_type"], e["report_line_code"])))
        for std, items in seed["mappings"].items() for e in items
        if (normalize_name(e["report_line_name"]),
            normalize_name(layout.get((std, e["report_type"], e["report_line_code"])))) not in _SAME_LINE
        and normalize_name(layout.get((std, e["report_type"], e["report_line_code"])))
        != normalize_name(e["report_line_name"])
    ]
    assert bad == []


def test_long_term_receivable_accounts_map_to_long_term_receivable():
    """1531 长期应收款 / 1532 未实现融资收益 原误指「其他非流动金融资产」。"""
    from app.services import report_line_mapping_service as svc

    for dim in ("soe_standalone", "soe_consolidated", "listed_standalone", "listed_consolidated"):
        for code in ("1531", "1532"):
            assert svc._lookup_report_line_from_seed(code, dim)[1] == "长期应收款", (dim, code)


def test_rows_for_account_prefix_range_and_main_layout():
    idx = build_line_index([
        _r(6, "BS-006", "应收账款", formula="TB('1122','期末余额') - TB('1231-02','期末余额')"),
        _r(9, "BS-009", "其他应收款", formula="TB('1221','期末余额')"),
        _r(10, "BS-010", "存货", formula="SUM_TB('1401~1415','期末余额') - TB('1416','期末余额')"),
        _r(15, "BS-015", "流动资产合计", total=True, formula="ROW('BS-006') + ROW('BS-009') + ROW('BS-010')"),
        _r(18, "BS-018", "存货", formula="SUM_TB('1401~1415','期末余额') - TB('1416','期末余额')"),
    ])
    assert idx.rows_for_account("1231-02") == [("BS-006", "应收账款", -1)]
    assert idx.rows_for_account("122101") == [("BS-009", "其他应收款", 1)]
    assert idx.rows_for_account("1405") == [("BS-010", "存货", 1)], "区间命中且只留进合计的那行"
    assert idx.rows_for_account("1416") == [("BS-010", "存货", -1)]
    assert idx.rows_for_account("9999") == []


@pytest.mark.asyncio
async def test_preview_impact_falls_back_to_report_formula(db: AsyncSession):
    """科目没有已确认映射（建议生成后才进试算表的 2205）⇒ 按报表公式给受影响行，不报未映射。"""
    from tests.test_report_line_mapping import _create_test_project

    from app.models.report_models import FinancialReportType, ReportConfig
    from app.services import account_chart_service as chart_svc
    from app.services import report_line_mapping_service as svc
    from app.services.adjustment_impact_service import preview_impact

    project = await _create_test_project(db)
    await chart_svc.load_standard_template(project.id, "enterprise", db)
    std = await svc._get_project_applicable_standard(project.id, db)
    for n, code, name, total, f in [
        (47, "BS-047", "合同负债", False, "TB('2205','期末余额')"),
        (54, "BS-054", "流动负债合计", True, "ROW('BS-047')"),
    ]:
        db.add(ReportConfig(report_type=FinancialReportType.balance_sheet, row_number=n, row_code=code,
                            row_name=name, indent_level=1, is_total_row=total, formula=f,
                            applicable_standard=std))
    await db.flush()

    result = await preview_impact(db, project.id, [{"account_code": "2205", "credit": "100"}], year=2024)
    rows = [r for r in result["affected_report_rows"] if r["row_code"] == "BS-047"]
    assert rows and rows[0]["delta"] == 100
    assert "2205" not in result["unmapped_accounts"]
