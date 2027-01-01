"""K 循环三角勾稽（VR-K8-01/K9-01/K11-01，3 条规则）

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


async def build_k_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """3 条 K 管理循环三角勾稽规则 (VR-K8-01 + VR-K9-01 + VR-K11-01)

    VR-K8-01: K8 销售费用 = K8-2 明细合计（薪酬+折旧+其他）
              (blocking, tolerance=1.0; K8-2 未保存 → skip)
    VR-K9-01: K9 管理费用 = K9-2 明细合计（薪酬+折旧+其他）
              (blocking, tolerance=1.0; K9-2 未保存 → skip)
    VR-K11-01: K11 资产减值损失 = H1-14 + I3 + G14 + F2 减值
               (warning, tolerance=1.0; 汇总类规则时机铁律：
               K11 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)

    Requirements: K-F3
    """
    checks: list[CheckItem] = []

    k8_data = await get_wp_parsed_data(db, project_id, "K8")
    k9_data = await get_wp_parsed_data(db, project_id, "K9")
    k11_data = await get_wp_parsed_data(db, project_id, "K11")
    h1_data = await get_wp_parsed_data(db, project_id, "H1")
    i3_data = await get_wp_parsed_data(db, project_id, "I3")
    g14_data = await get_wp_parsed_data(db, project_id, "G14")
    f2_data = await get_wp_parsed_data(db, project_id, "F2")

    # VR-K8-01: K8 销售费用 = K8-2 明细合计（薪酬+折旧+其他） (blocking)
    # 触发条件：K8-1 AND K8-2 saved；K8-2 未保存 → skip
    try:
        k8_total = extract_decimal(k8_data, "k8_total")
        k8_payroll = extract_decimal(k8_data, "k8_payroll")
        k8_depreciation = extract_decimal(k8_data, "k8_depreciation")
        k8_other = extract_decimal(k8_data, "k8_other")

        # K8-2 明细未保存（薪酬/折旧/其他全部缺失）→ skip
        k8_2_saved = (
            k8_payroll is not None
            or k8_depreciation is not None
            or k8_other is not None
        )

        if k8_total is None or not k8_2_saved:
            checks.append(_not_executed('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.1.missing', reason='K8-2 销售费用明细表未保存，跳过', severity='blocking'))
        else:
            payroll_val = k8_payroll or Decimal("0")
            dep_val = k8_depreciation or Decimal("0")
            other_val = k8_other or Decimal("0")
            expected = payroll_val + dep_val + other_val
            diff = abs(k8_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', details=f"K8 销售费用审定数={k8_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', reason=f"K8 销售费用审定数={k8_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"K8 销售费用审定数={k8_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-K8-01 check failed: %s", e)
        checks.append(_not_executed('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-K9-01: K9 管理费用 = K9-2 明细合计（薪酬+折旧+其他） (blocking)
    # 触发条件：K9-1 AND K9-2 saved；K9-2 未保存 → skip
    try:
        k9_total = extract_decimal(k9_data, "k9_total")
        k9_payroll = extract_decimal(k9_data, "k9_payroll")
        k9_depreciation = extract_decimal(k9_data, "k9_depreciation")
        k9_other = extract_decimal(k9_data, "k9_other")

        k9_2_saved = (
            k9_payroll is not None
            or k9_depreciation is not None
            or k9_other is not None
        )

        if k9_total is None or not k9_2_saved:
            checks.append(_not_executed('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.3.missing', reason='K9-2 管理费用明细表未保存，跳过', severity='blocking'))
        else:
            payroll_val = k9_payroll or Decimal("0")
            dep_val = k9_depreciation or Decimal("0")
            other_val = k9_other or Decimal("0")
            expected = payroll_val + dep_val + other_val
            diff = abs(k9_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', details=f"K9 管理费用审定数={k9_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', reason=f"K9 管理费用审定数={k9_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"K9 管理费用审定数={k9_total:,.2f}, "
                    f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                    f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-K9-01 check failed: %s", e)
        checks.append(_not_executed('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-K11-01: K11 资产减值损失 = H1-14 + I3 + G14 + F2 减值
    # (warning, tolerance=1.0)
    # 汇总类规则时机铁律：K11 + 至少 1 个来源 saved → 触发；
    #                    全部来源未保存 → skip 不 warning
    try:
        k11_total = extract_decimal(k11_data, "k11_total")
        h1_impairment = extract_decimal(h1_data, "h1_impairment")
        i3_impairment = extract_decimal(i3_data, "i3_impairment")
        g_ecl = extract_decimal(g14_data, "g_ecl")
        f2_impairment = extract_decimal(f2_data, "f2_impairment")

        # K11 未保存 → skip
        k11_saved = k11_total is not None
        # 来源底稿全部未保存 → skip（汇总类时机铁律）
        source_values = [h1_impairment, i3_impairment, g_ecl, f2_impairment]
        any_source_saved = any(v is not None for v in source_values)

        if not k11_saved or not any_source_saved:
            checks.append(_not_executed('K11勾稽:资产减值汇总=H1-14+I3+G+F2', branch_id='k_cycle_triangle_reconciliation.5.missing', reason='跨循环减值来源底稿未保存或K11未保存，跳过', severity='warning'))
        else:
            h1_val = h1_impairment or Decimal("0")
            i3_val = i3_impairment or Decimal("0")
            g_val = g_ecl or Decimal("0")
            f2_val = f2_impairment or Decimal("0")
            expected = h1_val + i3_val + g_val + f2_val
            diff = abs(k11_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('K11勾稽:资产减值汇总=H1-14+I3+G+F2', details=f"K11 资产减值审定数={k11_total:,.2f}, "
                    f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                    f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="warning"))
            else:
                checks.append(_fail('K11勾稽:资产减值汇总=H1-14+I3+G+F2', reason=f"K11 资产减值审定数={k11_total:,.2f}, "
                    f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                    f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"K11 资产减值审定数={k11_total:,.2f}, "
                    f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                    f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-K11-01 check failed: %s", e)
        checks.append(_not_executed('K11勾稽:资产减值汇总=H1-14+I3+G+F2', branch_id='k_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
