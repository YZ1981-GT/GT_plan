"""J 循环三角勾稽（VR-J1-01/J1-02/J1-03，3 条规则）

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


async def build_j_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """3 条 J 职工薪酬循环三角勾稽规则 (VR-J1-01 + VR-J1-02 + VR-J1-03)

    VR-J1-01: 应付职工薪酬期末 = 期初 + 本期计提(J1-6) − 本期实发(J1-7)
              (blocking, tolerance=1.0)
    VR-J1-02: 薪酬费用率年度波动 < 5%
              (warning, tolerance=0.05)
    VR-J1-03: 薪酬分配合计 = D5薪酬 + K8薪酬 + K9薪酬 + F2薪酬
              (blocking, tolerance=1.0; skip_if_all_targets_missing=true)

    Requirements: J-F3
    """
    checks: list[CheckItem] = []

    j1_data = await get_wp_parsed_data(db, project_id, "J1")
    d5_data = await get_wp_parsed_data(db, project_id, "D5")
    k8_data = await get_wp_parsed_data(db, project_id, "K8")
    k9_data = await get_wp_parsed_data(db, project_id, "K9")
    f2_data = await get_wp_parsed_data(db, project_id, "F2")

    # VR-J1-01: 应付职工薪酬期末 = 期初 + 计提 − 实发 (blocking)
    try:
        closing = extract_decimal(j1_data, "payroll_closing")
        opening = extract_decimal(j1_data, "payroll_opening")
        accrued = extract_decimal(j1_data, "payroll_accrued")
        paid = extract_decimal(j1_data, "payroll_paid")

        if closing is None or opening is None or (accrued is None and paid is None):
            checks.append(_not_executed('J1勾稽:应付职工薪酬期末=期初+计提-实发', branch_id='j_cycle_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            accrued_val = accrued or Decimal("0")
            paid_val = paid or Decimal("0")
            expected = opening + accrued_val - paid_val
            diff = abs(closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('J1勾稽:应付职工薪酬期末=期初+计提-实发', details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('J1勾稽:应付职工薪酬期末=期初+计提-实发', reason=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-J1-01 check failed: %s", e)
        checks.append(_not_executed('J1勾稽:应付职工薪酬期末=期初+计提-实发', branch_id='j_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-J1-02: 薪酬费用率年度波动 < 5% (warning)
    try:
        current_rate = extract_decimal(j1_data, "payroll_expense_rate_current")
        prev_rate = extract_decimal(j1_data, "payroll_expense_rate_prev")

        if current_rate is None or prev_rate is None:
            checks.append(_not_executed('J1勾稽:薪酬费用率年度波动<5%', branch_id='j_cycle_triangle_reconciliation.3.missing', reason='无上年数据或本年数据，跳过检查', severity='warning'))
        else:
            # 避免除零
            denominator = max(abs(prev_rate), Decimal("0.001"))
            fluctuation = abs(current_rate - prev_rate) / denominator
            passed = fluctuation < Decimal("0.05")
            if passed:
                checks.append(_ok('J1勾稽:薪酬费用率年度波动<5%', details=f"本年费用率={current_rate:.4f}, "
                    f"上年费用率={prev_rate:.4f}, "
                    f"波动={fluctuation:.4f}", severity="warning"))
            else:
                checks.append(_fail('J1勾稽:薪酬费用率年度波动<5%', reason=f"本年费用率={current_rate:.4f}, "
                    f"上年费用率={prev_rate:.4f}, "
                    f"波动={fluctuation:.4f}", details=f"本年费用率={current_rate:.4f}, "
                    f"上年费用率={prev_rate:.4f}, "
                    f"波动={fluctuation:.4f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-J1-02 check failed: %s", e)
        checks.append(_not_executed('J1勾稽:薪酬费用率年度波动<5%', branch_id='j_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

    # VR-J1-03: 薪酬分配合计 = D5 + K8 + K9 + F2 (blocking)
    # skip_if_all_targets_missing=true: D5/K8/K9/F2 全部未保存 → skip
    # 只要有 1 个目标已保存 → 触发 blocking 校验
    try:
        total_allocation = extract_decimal(j1_data, "payroll_allocation_total")
        d5_payroll = extract_decimal(d5_data, "d5_payroll")
        k8_payroll = extract_decimal(k8_data, "k8_payroll")
        k9_payroll = extract_decimal(k9_data, "k9_payroll")
        f2_payroll = extract_decimal(f2_data, "f2_payroll")

        # J1-7 未保存 → skip
        j1_7_saved = j1_data is not None and total_allocation is not None

        # 目标底稿保存状态
        target_values = [d5_payroll, k8_payroll, k9_payroll, f2_payroll]
        any_target_saved = any(v is not None for v in target_values)

        if not j1_7_saved or not any_target_saved:
            checks.append(_not_executed('J1勾稽:薪酬分配合计=D5+K8+K9+F2', branch_id='j_cycle_triangle_reconciliation.5.missing', reason='目标底稿全部未保存或J1-7未保存，跳过', severity='blocking'))
        else:
            # 已保存的目标取值，未保存的视为 0
            d5 = d5_payroll or Decimal("0")
            k8 = k8_payroll or Decimal("0")
            k9 = k9_payroll or Decimal("0")
            f2 = f2_payroll or Decimal("0")
            expected = d5 + k8 + k9 + f2
            diff = abs(total_allocation - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('J1勾稽:薪酬分配合计=D5+K8+K9+F2', details=f"分配合计={total_allocation:,.2f}, "
                    f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                    f"+ F2={f2:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('J1勾稽:薪酬分配合计=D5+K8+K9+F2', reason=f"分配合计={total_allocation:,.2f}, "
                    f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                    f"+ F2={f2:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"分配合计={total_allocation:,.2f}, "
                    f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                    f"+ F2={f2:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-J1-03 check failed: %s", e)
        checks.append(_not_executed('J1勾稽:薪酬分配合计=D5+K8+K9+F2', branch_id='j_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='blocking'))

    return checks
