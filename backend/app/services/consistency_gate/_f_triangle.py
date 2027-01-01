"""F 循环三角勾稽（VR-F5-01/F5-02/F2-01/F2-02，4 条规则）

spec consistency-gate-generation-migration: A-gen triangle companion.
branch_id literals live here (AST bijection guard scans this file).
"""
from __future__ import annotations

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.consistency_gate._models import (
    CheckItem, _ok, _fail, _not_executed,
)
from app.services.consistency_gate._helpers import get_wp_parsed_data, extract_decimal

logger = logging.getLogger(__name__)


async def build_f_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """4 条 F 采购存货循环三角勾稽规则 (VR-F5-01~02 + VR-F2-01~02)

    VR-F5-01: 营业成本 = 期初存货 + 本期采购 - 期末存货 (blocking, tolerance=1.0)
    VR-F5-02: 毛利率波动 < 5% (warning, tolerance=0.05, 与 VR-D4-03 交叉验证)
    VR-F2-01: 存货跌价准备计提率 vs 上年变动 < 3% (warning, tolerance=0.03)
    VR-F2-02: 存货周转天数 vs 行业均值差异 < 30 天 (warning, tolerance=30)
    """
    checks: list[CheckItem] = []

    f2_data = await get_wp_parsed_data(db, project_id, "F2")
    f5_data = await get_wp_parsed_data(db, project_id, "F5")

    # VR-F5-01: 营业成本 = 期初存货 + 本期采购 - 期末存货 (blocking)
    try:
        cost = extract_decimal(f5_data, "cost_of_sales")
        opening = extract_decimal(f2_data, "inventory_opening")
        purchases = extract_decimal(f2_data, "purchases")
        closing = extract_decimal(f2_data, "inventory_closing")

        if (
            cost is None
            or opening is None
            or purchases is None
            or closing is None
        ):
            checks.append(_not_executed('F5勾稽:营业成本=期初+采购-期末', branch_id='f5_f2_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = opening + purchases - closing
            diff = abs(cost - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('F5勾稽:营业成本=期初+采购-期末', details=f"营业成本={cost:,.2f}, "
                    f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                    f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('F5勾稽:营业成本=期初+采购-期末', reason=f"营业成本={cost:,.2f}, "
                    f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                    f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"营业成本={cost:,.2f}, "
                    f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                    f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-F5-01 check failed: %s", e)
        checks.append(_not_executed('F5勾稽:营业成本=期初+采购-期末', branch_id='f5_f2_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-F5-02: 毛利率波动 < 5% (warning, 与 VR-D4-03 交叉验证)
    try:
        current_gm = extract_decimal(f5_data, "current_gross_margin")
        prior_gm = extract_decimal(f5_data, "prior_gross_margin")

        if current_gm is None or prior_gm is None:
            checks.append(_not_executed('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', branch_id='f5_f2_triangle_reconciliation.3.missing', reason='毛利率数据不完整，跳过检查', severity='warning'))
        else:
            diff = abs(current_gm - prior_gm)
            passed = diff < Decimal("0.05")
            if passed:
                checks.append(_ok('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', details=f"本期毛利率={current_gm:.4f}, "
                    f"上期毛利率={prior_gm:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
            else:
                checks.append(_fail('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', reason=f"本期毛利率={current_gm:.4f}, "
                    f"上期毛利率={prior_gm:.4f}, "
                    f"波动={diff:.4f}", details=f"本期毛利率={current_gm:.4f}, "
                    f"上期毛利率={prior_gm:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-F5-02 check failed: %s", e)
        checks.append(_not_executed('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', branch_id='f5_f2_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

    # VR-F2-01: 存货跌价准备计提率 vs 上年变动 < 3% (warning)
    try:
        current_ratio = extract_decimal(f2_data, "current_impairment_ratio")
        prior_ratio = extract_decimal(f2_data, "prior_impairment_ratio")

        if current_ratio is None or prior_ratio is None:
            checks.append(_not_executed('F2勾稽:跌价准备计提率波动<3%', branch_id='f5_f2_triangle_reconciliation.5.missing', reason='跌价准备计提率数据不完整，跳过检查', severity='warning'))
        else:
            diff = abs(current_ratio - prior_ratio)
            passed = diff < Decimal("0.03")
            if passed:
                checks.append(_ok('F2勾稽:跌价准备计提率波动<3%', details=f"本期计提率={current_ratio:.4f}, "
                    f"上年计提率={prior_ratio:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
            else:
                checks.append(_fail('F2勾稽:跌价准备计提率波动<3%', reason=f"本期计提率={current_ratio:.4f}, "
                    f"上年计提率={prior_ratio:.4f}, "
                    f"波动={diff:.4f}", details=f"本期计提率={current_ratio:.4f}, "
                    f"上年计提率={prior_ratio:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-F2-01 check failed: %s", e)
        checks.append(_not_executed('F2勾稽:跌价准备计提率波动<3%', branch_id='f5_f2_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

    # VR-F2-02: 存货周转天数 vs 行业均值差异 < 30 天 (warning)
    try:
        turnover_days = extract_decimal(f2_data, "turnover_days")
        industry_avg = extract_decimal(f2_data, "industry_avg_days")

        if turnover_days is None or industry_avg is None:
            checks.append(_not_executed('F2勾稽:存货周转天数vs行业均值', branch_id='f5_f2_triangle_reconciliation.7.missing', reason='存货周转天数数据不完整，跳过检查', severity='warning'))
        else:
            diff = abs(turnover_days - industry_avg)
            passed = diff < Decimal("30")
            if passed:
                checks.append(_ok('F2勾稽:存货周转天数vs行业均值', details=f"本期周转天数={turnover_days:.2f}, "
                    f"行业均值={industry_avg:.2f}, "
                    f"差异={diff:.2f}", severity="warning"))
            else:
                checks.append(_fail('F2勾稽:存货周转天数vs行业均值', reason=f"本期周转天数={turnover_days:.2f}, "
                    f"行业均值={industry_avg:.2f}, "
                    f"差异={diff:.2f}", details=f"本期周转天数={turnover_days:.2f}, "
                    f"行业均值={industry_avg:.2f}, "
                    f"差异={diff:.2f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-F2-02 check failed: %s", e)
        checks.append(_not_executed('F2勾稽:存货周转天数vs行业均值', branch_id='f5_f2_triangle_reconciliation.8.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
