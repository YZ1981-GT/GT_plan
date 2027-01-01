"""H 循环三角勾稽（VR-H8-01/H1-03，2 条规则）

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


async def build_h_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """2 条 H 固定资产循环三角勾稽规则（VR-H1-03 + VR-H8-01）

    VR-H8-01: 使用权资产期末 = 租赁负债期末 + 初始直接费用 − 激励 (blocking, tolerance=1.0)
    VR-H1-03: 平均折旧率波动 < 5% (warning, tolerance=0.05)

    spec h-cycle-formula-second-tier-closure R3：VR-H1-01/02 检查逻辑退役，其同型口径由
    ``check_h_cycle_hub_checks`` → ``h1_extra_checks.triangle_check`` 承接（公式中心四科条目）。
    """
    checks: list[CheckItem] = []

    h1_data = await get_wp_parsed_data(db, project_id, "H1")
    h8_data = await get_wp_parsed_data(db, project_id, "H8")
    h9_data = await get_wp_parsed_data(db, project_id, "H9")
    h10_data = await get_wp_parsed_data(db, project_id, "H10")

    # VR-H8-01: 使用权资产期末 = 租赁负债期末 + 初始直接费用 − 激励 (blocking)
    try:
        h8_closing = extract_decimal(h8_data, "right_of_use_closing")
        h9_closing = extract_decimal(h9_data, "lease_liability_closing")
        initial_direct_cost = extract_decimal(h8_data, "initial_direct_cost")
        incentive = extract_decimal(h8_data, "lease_incentive")

        if (
            h8_closing is None
            or h9_closing is None
            or initial_direct_cost is None
            or incentive is None
        ):
            checks.append(_not_executed('H8勾稽:使用权资产=租赁负债+直接费用-激励', branch_id='h_cycle_triangle_reconciliation.5.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = h9_closing + initial_direct_cost - incentive
            diff = abs(h8_closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('H8勾稽:使用权资产=租赁负债+直接费用-激励', details=f"H8使用权资产期末={h8_closing:,.2f}, "
                    f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                    f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('H8勾稽:使用权资产=租赁负债+直接费用-激励', reason=f"H8使用权资产期末={h8_closing:,.2f}, "
                    f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                    f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"H8使用权资产期末={h8_closing:,.2f}, "
                    f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                    f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-H8-01 check failed: %s", e)
        checks.append(_not_executed('H8勾稽:使用权资产=租赁负债+直接费用-激励', branch_id='h_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-H1-03: 平均折旧率波动 < 5% (warning)
    try:
        current_dep_rate = extract_decimal(h1_data, "current_dep_rate")
        prior_dep_rate = extract_decimal(h1_data, "prior_dep_rate")

        if current_dep_rate is None or prior_dep_rate is None:
            checks.append(_not_executed('H1勾稽:平均折旧率波动<5%', branch_id='h_cycle_triangle_reconciliation.7.missing', reason='折旧率数据不完整，跳过检查', severity='warning'))
        else:
            diff = abs(current_dep_rate - prior_dep_rate)
            passed = diff < Decimal("0.05")
            if passed:
                checks.append(_ok('H1勾稽:平均折旧率波动<5%', details=f"本年折旧率={current_dep_rate:.4f}, "
                    f"上年折旧率={prior_dep_rate:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
            else:
                checks.append(_fail('H1勾稽:平均折旧率波动<5%', reason=f"本年折旧率={current_dep_rate:.4f}, "
                    f"上年折旧率={prior_dep_rate:.4f}, "
                    f"波动={diff:.4f}", details=f"本年折旧率={current_dep_rate:.4f}, "
                    f"上年折旧率={prior_dep_rate:.4f}, "
                    f"波动={diff:.4f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-H1-03 check failed: %s", e)
        checks.append(_not_executed('H1勾稽:平均折旧率波动<5%', branch_id='h_cycle_triangle_reconciliation.8.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
