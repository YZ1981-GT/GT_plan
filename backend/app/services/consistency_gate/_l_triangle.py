"""L 循环三角勾稽（VR-L1-01/L2-01/L8-01，3 条规则）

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


async def build_l_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """3 条 L 筹资循环三角勾稽规则 (VR-L8-01 + VR-L1-01 + VR-L3-01)

    VR-L8-01: L8 利息支出 = L1利息 + L3利息 + H9租赁利息 + L5债券利息
              (blocking, tolerance=1.0; 汇总类规则时机铁律：
              L8 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)
    VR-L1-01: L1 期末 = 期初 + 新增借款 − 偿还
              (blocking, tolerance=1.0; L1-1 未保存 → skip)
    VR-L3-01: L3 期末 + 重分类 = 期初 + 新增 − 偿还
              (warning, tolerance=1.0; L3-1 未保存 → skip)

    Requirements: L-F3
    """
    checks: list[CheckItem] = []

    l8_data = await get_wp_parsed_data(db, project_id, "L8")
    l1_data = await get_wp_parsed_data(db, project_id, "L1")
    l3_data = await get_wp_parsed_data(db, project_id, "L3")
    h9_data = await get_wp_parsed_data(db, project_id, "H9")
    l5_data = await get_wp_parsed_data(db, project_id, "L5")

    # VR-L8-01: L8 利息支出 = L1利息 + L3利息 + H9租赁利息 + L5债券利息 (blocking)
    # 汇总类规则时机铁律：L8 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip
    try:
        l8_interest = extract_decimal(l8_data, "l8_interest")
        l1_interest = extract_decimal(l1_data, "l1_interest")
        l3_interest = extract_decimal(l3_data, "l3_interest")
        h9_lease_interest = extract_decimal(h9_data, "h9_lease_interest")
        l5_bond_interest = extract_decimal(l5_data, "l5_bond_interest")

        # L8 未保存 → skip
        l8_saved = l8_interest is not None
        # 来源底稿全部未保存 → skip（汇总类时机铁律）
        source_values = [l1_interest, l3_interest, h9_lease_interest, l5_bond_interest]
        any_source_saved = any(v is not None for v in source_values)

        if not l8_saved or not any_source_saved:
            checks.append(_not_executed('L8勾稽:利息支出=L1+L3+H9+L5利息', branch_id='l_cycle_triangle_reconciliation.1.missing', reason='利息来源底稿（L1-5/L3-5/H9/L5）均未保存或L8未保存，跳过', severity='blocking'))
        else:
            l1_val = l1_interest or Decimal("0")
            l3_val = l3_interest or Decimal("0")
            h9_val = h9_lease_interest or Decimal("0")
            l5_val = l5_bond_interest or Decimal("0")
            expected = l1_val + l3_val + h9_val + l5_val
            diff = abs(l8_interest - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('L8勾稽:利息支出=L1+L3+H9+L5利息', details=f"L8 利息支出审定数={l8_interest:,.2f}, "
                    f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                    f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('L8勾稽:利息支出=L1+L3+H9+L5利息', reason=f"L8 利息支出审定数={l8_interest:,.2f}, "
                    f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                    f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"L8 利息支出审定数={l8_interest:,.2f}, "
                    f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                    f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-L8-01 check failed: %s", e)
        checks.append(_not_executed('L8勾稽:利息支出=L1+L3+H9+L5利息', branch_id='l_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-L1-01: L1 期末 = 期初 + 新增借款 − 偿还 (blocking)
    # 触发条件：L1-1 saved（期初/期末/增减字段存在）；缺失 → skip
    try:
        l1_closing = extract_decimal(l1_data, "l1_closing")
        l1_opening = extract_decimal(l1_data, "l1_opening")
        l1_new = extract_decimal(l1_data, "l1_new_borrowings")
        l1_repay = extract_decimal(l1_data, "l1_repayments")

        # L1-1 未保存（期末缺失）→ skip
        l1_has_required = l1_closing is not None and l1_opening is not None

        if not l1_has_required:
            checks.append(_not_executed('L1勾稽:期末=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.3.missing', reason='L1-1 审定表未保存或数据不完整，跳过', severity='blocking'))
        else:
            new_val = l1_new or Decimal("0")
            repay_val = l1_repay or Decimal("0")
            expected = l1_opening + new_val - repay_val
            diff = abs(l1_closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('L1勾稽:期末=期初+新增−偿还', details=f"L1 期末余额={l1_closing:,.2f}, "
                    f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('L1勾稽:期末=期初+新增−偿还', reason=f"L1 期末余额={l1_closing:,.2f}, "
                    f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"L1 期末余额={l1_closing:,.2f}, "
                    f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-L1-01 check failed: %s", e)
        checks.append(_not_executed('L1勾稽:期末=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-L3-01: L3 期末 + 重分类 = 期初 + 新增 − 偿还 (warning)
    # 触发条件：L3-1 saved（期初/期末/重分类字段存在）；缺失 → skip
    try:
        l3_closing = extract_decimal(l3_data, "l3_closing")
        l3_opening = extract_decimal(l3_data, "l3_opening")
        l3_new = extract_decimal(l3_data, "l3_new_borrowings")
        l3_repay = extract_decimal(l3_data, "l3_repayments")
        l3_reclass = extract_decimal(l3_data, "l3_reclassified_current")

        # L3-1 未保存（期末缺失）→ skip
        l3_has_required = l3_closing is not None and l3_opening is not None

        if not l3_has_required:
            checks.append(_not_executed('L3勾稽:期末+重分类=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.5.missing', reason='L3-1 审定表未保存或数据不完整，跳过', severity='warning'))
        else:
            new_val = l3_new or Decimal("0")
            repay_val = l3_repay or Decimal("0")
            reclass_val = l3_reclass or Decimal("0")
            expected = l3_opening + new_val - repay_val
            actual = l3_closing + reclass_val
            diff = abs(actual - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('L3勾稽:期末+重分类=期初+新增−偿还', details=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                    f"= {actual:,.2f}, "
                    f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
            else:
                checks.append(_fail('L3勾稽:期末+重分类=期初+新增−偿还', reason=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                    f"= {actual:,.2f}, "
                    f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                    f"= {actual:,.2f}, "
                    f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                    f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-L3-01 check failed: %s", e)
        checks.append(_not_executed('L3勾稽:期末+重分类=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
