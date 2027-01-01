"""M 循环三角勾稽（VR-M1-01/M3-01，2 条规则）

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


async def build_m_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """2 条 M 权益循环三角勾稽规则 (VR-M6-01 + VR-M2-01)

    VR-M6-01: M6 期末 = 期初 + 净利润 − 盈余公积 − 股利
              (blocking, tolerance=1.0; 汇总类规则时机铁律：
              M6 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)
    VR-M2-01: M2 期末 = 期初 + 增资 − 减资
              (warning, tolerance=1.0; M2-1 未保存 → skip)

    Requirements: M-F3
    """
    checks: list[CheckItem] = []

    m6_data = await get_wp_parsed_data(db, project_id, "M6")
    m2_data = await get_wp_parsed_data(db, project_id, "M2")
    pl_data = await get_wp_parsed_data(db, project_id, "PL")
    m5_data = await get_wp_parsed_data(db, project_id, "M5")
    m1_data = await get_wp_parsed_data(db, project_id, "M1")

    # VR-M6-01: M6 期末 = 期初 + 净利润 − 盈余公积 − 股利 (blocking)
    # 汇总类规则时机铁律：M6 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip
    try:
        m6_closing = extract_decimal(m6_data, "m6_closing")
        m6_opening = extract_decimal(m6_data, "m6_opening")
        net_profit = extract_decimal(pl_data, "net_profit")
        surplus_reserve = extract_decimal(m5_data, "surplus_reserve")
        dividends = extract_decimal(m1_data, "dividends")

        # M6 未保存 → skip
        m6_saved = m6_closing is not None and m6_opening is not None
        # 来源底稿全部未保存 → skip（汇总类时机铁律）
        source_values = [net_profit, surplus_reserve, dividends]
        any_source_saved = any(v is not None for v in source_values)

        if not m6_saved or not any_source_saved:
            checks.append(_not_executed('M6勾稽:期末=期初+净利润−盈余公积−股利', branch_id='m_cycle_triangle_reconciliation.1.missing', reason='净利润来源底稿（PL/M5/M1）均未保存或M6未保存，跳过', severity='blocking'))
        else:
            np_val = net_profit or Decimal("0")
            sr_val = surplus_reserve or Decimal("0")
            div_val = dividends or Decimal("0")
            expected = m6_opening + np_val - sr_val - div_val
            diff = abs(m6_closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('M6勾稽:期末=期初+净利润−盈余公积−股利', details=f"M6 期末={m6_closing:,.2f}, "
                    f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                    f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('M6勾稽:期末=期初+净利润−盈余公积−股利', reason=f"M6 期末={m6_closing:,.2f}, "
                    f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                    f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"M6 期末={m6_closing:,.2f}, "
                    f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                    f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                    f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-M6-01 check failed: %s", e)
        checks.append(_not_executed('M6勾稽:期末=期初+净利润−盈余公积−股利', branch_id='m_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-M2-01: M2 期末 = 期初 + 增资 − 减资 (warning)
    # 触发条件：M2-1 saved（期初/期末/增减字段存在）；缺失 → skip
    try:
        m2_closing = extract_decimal(m2_data, "m2_closing")
        m2_opening = extract_decimal(m2_data, "m2_opening")
        m2_increase = extract_decimal(m2_data, "m2_capital_increase")
        m2_decrease = extract_decimal(m2_data, "m2_capital_decrease")

        # M2-1 未保存（期末缺失）→ skip
        m2_has_required = m2_closing is not None and m2_opening is not None

        if not m2_has_required:
            checks.append(_not_executed('M2勾稽:期末=期初+增资−减资', branch_id='m_cycle_triangle_reconciliation.3.missing', reason='M2-1 审定表未保存或数据不完整，跳过', severity='warning'))
        else:
            inc_val = m2_increase or Decimal("0")
            dec_val = m2_decrease or Decimal("0")
            expected = m2_opening + inc_val - dec_val
            diff = abs(m2_closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('M2勾稽:期末=期初+增资−减资', details=f"M2 期末={m2_closing:,.2f}, "
                    f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                    f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
            else:
                checks.append(_fail('M2勾稽:期末=期初+增资−减资', reason=f"M2 期末={m2_closing:,.2f}, "
                    f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                    f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"M2 期末={m2_closing:,.2f}, "
                    f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                    f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-M2-01 check failed: %s", e)
        checks.append(_not_executed('M2勾稽:期末=期初+增资−减资', branch_id='m_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
