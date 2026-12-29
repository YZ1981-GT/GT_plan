"""资产负债表合计行识别与配平判定（缺陷 6.2，2026-12-22）。

合并配平原先按 ``"BS-0" in row_code`` 子串认行：国企模板 BS-001~BS-099 都命中，资产总计被取成 BS-099、负债合计被取成
备忘行 BS-155 的 0、权益恒 0；重庆医药集团真实预览会报差 7,806,438,506.10（真实差 560,726,267.25），槽位全 0 时还报「平」。
行次与行名按 report_config 现查（四套模板资产总计 BS-039、负债合计 BS-070、负债和所有者权益总计 BS-099；所有者权益合计
合并 BS-091、单体 BS-089；9xx 别名行同名但不是合计行）。全部 SQLite / 纯函数，不连共享库。
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services import bs_total_rows as btr

TOL = Decimal("1")
WITHIN = lambda diff: abs(diff) < TOL  # noqa: E731 —— 与合并配平同一容差（±1 元）
D = Decimal

#: 重庆医药集团合并根节点读时预览（2026-12-21）：资产总计 ≠ 负债和所有者权益总计，差 560,726,267.25
ASSETS, LIAB, EQUITY, LIAB_EQ = D("8367164773.35"), D("6280511751.69"), D("1525926754.41"), D("7806438506.10")


def _rows(template: str, assets, liab, equity, total, *, minority=D("0")):
    """按 report_config 现查的行次 / 行名 / 合计标记造资产负债表行（含会被子串误认的干扰行与 9xx 别名行）。"""
    soe = template.startswith("soe")
    consolidated = template.endswith("consolidated")
    eq_name = "所有者权益合计" if soe else "股东（或所有者）权益合计"
    total_name = "负债和所有者权益总计" if soe else "负债和股东（或所有者）权益总计"
    eq_code = "BS-091" if consolidated else "BS-089"
    rows = [
        ("BS-002", "货币资金", False, D("100")),
        ("BS-015", "流动资产合计", True, D("123")),
        ("BS-038", "非流动资产合计", True, D("456")),
        ("BS-039", "资产总计", True, assets),
        ("BS-070", "负债合计", True, liab),
        ("BS-090", "*少数股东权益" if soe else "少数股东权益", False, minority),
        (eq_code, eq_name, True, equity),
        ("BS-099", total_name, True, total),
        # 9xx 别名行：行名与正表行相同、不是合计行（公式 ROW('BS-xxx') 指回正表行），不能参与认行
        ("BS-100", "负债合计", False, D("0")),
        ("BS-129", total_name, False, D("0")),
        # 国企 BS-1xx 备忘行：原逻辑的「负债合计」最后落在这里（BS-155 = 0）
        ("BS-155", "△分出再保险合同负债", False, D("0")),
    ]
    if consolidated:
        rows.append(("BS-089", "归属于母公司所有者权益合计" if soe else "归属于母公司股东权益合计", True, equity - minority))
    return [{"row_code": c, "row_name": n, "is_total_row": t, "current_period_amount": a} for c, n, t, a in rows]


TEMPLATES = ["soe_consolidated", "listed_consolidated", "soe_standalone", "listed_standalone"]


@pytest.mark.parametrize("template", TEMPLATES)
def test_unbalanced_report_reports_true_difference(template):
    judged = btr.judge_bs_balance(_rows(template, ASSETS, LIAB, EQUITY, LIAB_EQ), WITHIN)
    assert judged.status == btr.UNBALANCED and not judged.is_balanced
    assert (judged.assets, judged.liabilities, judged.equity) == (ASSETS, LIAB, EQUITY)
    assert judged.difference == D("560726267.25")  # 原子串认行报 7,806,438,506.10


@pytest.mark.parametrize("template", TEMPLATES)
def test_balanced_report_is_balanced(template):
    equity = ASSETS - LIAB
    judged = btr.judge_bs_balance(_rows(template, ASSETS, LIAB, equity, ASSETS, minority=D("12345.67")), WITHIN)
    assert judged.status == btr.BALANCED and judged.is_balanced and judged.difference == 0


@pytest.mark.parametrize("template", ["soe_consolidated", "listed_consolidated"])
def test_all_zero_slot_is_never_balanced(template):
    judged = btr.judge_bs_balance(_rows(template, D("0"), D("0"), D("0"), D("0")), WITHIN)
    assert judged.status == btr.UNKNOWN and not judged.is_balanced
    assert any("均" in i or "也约为 0" in i for i in judged.issues)


def test_zero_assets_with_tiny_right_side_is_not_balanced():
    judged = btr.judge_bs_balance(_rows("soe_consolidated", D("0"), D("0.3"), D("0.2"), D("0.5")), WITHIN)
    assert not judged.is_balanced and judged.status == btr.UNKNOWN


@pytest.mark.parametrize(("drop", "expect_issue"), [
    ("资产总计", "缺少「资产总计」合计行"),
    ("负债和所有者权益总计", "无法判断"),
])
def test_missing_required_total_row_is_unknown(drop, expect_issue):
    rows = [r for r in _rows("soe_consolidated", ASSETS, LIAB, EQUITY, LIAB_EQ)
            if not (r["is_total_row"] and r["row_name"] == drop)]
    if drop == "负债和所有者权益总计":  # 总计行没有、也没有负债合计可代替
        rows = [r for r in rows if not (r["is_total_row"] and r["row_name"] == "负债合计")]
    judged = btr.judge_bs_balance(rows, WITHIN)
    assert judged.status == btr.UNKNOWN and not judged.is_balanced
    assert any(expect_issue in i for i in judged.issues)


def test_total_row_missing_falls_back_to_liabilities_plus_equity():
    rows = [r for r in _rows("listed_consolidated", ASSETS, LIAB, ASSETS - LIAB, ASSETS)
            if not (r["is_total_row"] and r["row_code"] == "BS-099")]
    judged = btr.judge_bs_balance(rows, WITHIN)
    assert judged.status == btr.BALANCED and judged.liabilities_and_equity == ASSETS


def test_assets_label_only_matches_grand_total():
    assert btr.is_assets_total_label("资产总计") and btr.is_assets_total_label("资产合计")
    assert not btr.is_assets_total_label("流动资产合计") and not btr.is_assets_total_label("非流动资产合计")


@settings(max_examples=5, deadline=None)
@given(
    template=st.sampled_from(TEMPLATES),
    assets=st.decimals(min_value=0, max_value=10**10, places=2, allow_nan=False, allow_infinity=False),
    liab=st.decimals(min_value=0, max_value=10**10, places=2, allow_nan=False, allow_infinity=False),
    gap=st.sampled_from([D("0"), D("0.5"), D("1"), D("560726267.25")]),
)
def test_property_balanced_iff_assets_nonzero_and_within_tolerance(template, assets, liab, gap):
    """性质：判平 ⇔ 资产总计不为 0 且 |资产总计 − 负债和所有者权益总计| < 1；资产为 0 一律不判平。

    **Validates: 缺陷 6.2（资产总计为 0 或合计行缺失不得判平；按准确合计行取数）**"""
    total = assets - gap
    judged = btr.judge_bs_balance(_rows(template, assets, liab, total - liab, total), WITHIN)
    assert judged.is_balanced == (assets != 0 and abs(gap) < TOL)
    if assets == 0:
        assert judged.status != btr.BALANCED


# ── 合并配平端点的服务层（ConsolReportService.verify_balance，SQLite 真 ORM） ──────────────────────


async def _seed(factory, rows) -> uuid.UUID:
    from app.models.report_models import FinancialReport
    from tests.formula_settings._env import BS, add_project

    async with factory() as db:
        pid = await add_project(db, "合并配平", report_scope="consolidated")
        for r in rows:
            db.add(FinancialReport(project_id=pid, year=2025, report_type=BS, row_code=r["row_code"],
                                   row_name=r["row_name"], is_total_row=r["is_total_row"],
                                   current_period_amount=r["current_period_amount"]))
        await db.commit()
    return pid


@pytest.mark.asyncio
@pytest.mark.parametrize("template", ["soe_consolidated", "listed_consolidated"])
async def test_verify_balance_uses_exact_total_rows(template):
    from app.services.consol_report_service import ConsolReportService
    from tests.formula_settings._env import make_db

    async with make_db() as factory:
        pid = await _seed(factory, _rows(template, ASSETS, LIAB, EQUITY, LIAB_EQ, minority=D("2000")))
        async with factory() as db:
            result = await ConsolReportService(db).verify_balance(pid, 2025)
    assert (result.status, result.is_balanced) == ("unbalanced", False)
    assert (result.total_assets, result.total_liabilities, result.total_equity) == (ASSETS, LIAB, EQUITY)
    assert result.difference == D("560726267.25") and result.minority_interest == D("2000")


@pytest.mark.asyncio
async def test_fallback_from_consol_trial_does_not_add_minority_and_goodwill_twice():
    """报表未生成时按合并试算配平：少数股东权益 / 商誉只展示、不再额外加进权益 / 资产（与正式路径同口径）。

    合并试算的权益已含抵销分录生成的少数股东权益科目；原先再加一遍计算表 ⇒ 平的数据被判不平。
    """
    from app.models.consolidation_models import AccountCategory, ConsolTrial, GoodwillCalc, MinorityInterest
    from app.services.consol_report_service import ConsolReportService
    from tests.formula_settings._env import add_project, make_db

    async with make_db(extra_models=(ConsolTrial, MinorityInterest, GoodwillCalc)) as factory:
        async with factory() as db:
            pid = await add_project(db, "合并配平回退", report_scope="consolidated")
            for code, cat, amount in (("1001", AccountCategory.asset, "1000"), ("2202", AccountCategory.liability, "600"),
                                      ("4001", AccountCategory.equity, "400")):
                db.add(ConsolTrial(project_id=pid, year=2025, standard_account_code=code, account_name=code,
                                   account_category=cat, consol_amount=D(amount)))
            db.add(MinorityInterest(project_id=pid, year=2025, subsidiary_company_code="S", minority_equity=D("80")))
            db.add(GoodwillCalc(project_id=pid, year=2025, subsidiary_company_code="S", carrying_amount=D("30")))
            await db.commit()
        async with factory() as db:
            result = await ConsolReportService(db).verify_balance(pid, 2025)
    assert (result.status, result.is_balanced) == ("balanced", True)
    assert (result.total_assets, result.total_equity, result.difference) == (D("1000"), D("400"), D("0"))
    assert (result.minority_interest, result.goodwill) == (D("80"), D("30")), "两项照常展示"


@pytest.mark.asyncio
async def test_verify_balance_zero_slot_is_unknown_not_balanced():
    from app.services.consol_report_service import ConsolReportService
    from tests.formula_settings._env import make_db

    async with make_db() as factory:
        pid = await _seed(factory, _rows("soe_consolidated", D("0"), D("0"), D("0"), D("0")))
        async with factory() as db:
            result = await ConsolReportService(db).verify_balance(pid, 2025)
    assert (result.status, result.is_balanced) == ("unknown", False)


@pytest.mark.asyncio
async def test_health_monitor_bs_balance_zero_slot_warns_and_real_totals_pass():
    from app.services.data_health_monitor import DataHealthMonitor
    from tests.formula_settings._env import make_db

    async with make_db() as factory:
        zero_pid = await _seed(factory, _rows("soe_consolidated", D("0"), D("0"), D("0"), D("0")))
        ok_pid = await _seed(factory, _rows("soe_standalone", ASSETS, LIAB, ASSETS - LIAB, ASSETS))
        async with factory() as db:
            zero = await DataHealthMonitor(db)._check_bs_balance(zero_pid, 2025)
            ok = await DataHealthMonitor(db)._check_bs_balance(ok_pid, 2025)
    assert (zero.passed, zero.status) == (False, "warning")
    assert (ok.passed, ok.status) == (True, "pass") and "8,367,164,773.35" in ok.details
