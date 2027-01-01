"""N 循环三角勾稽（VR-N1-01/N2-01，2 条规则）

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


async def build_n_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """2 条 N 税金循环三角勾稽规则 (VR-N2-01 + VR-N5-01)

    VR-N2-01: N2 应交税费期末 = 期初 + 计提 − 缴纳
              (blocking, tolerance=1.0; N2-1 未保存 → skip)
    VR-N5-01: N5 所得税费用 ≈ 利润总额 × 税率 + 递延调整
              (warning, tolerance=1.0; 汇总类规则时机铁律：
              利润总额未保存时 skip)

    Requirements: N-F3
    """
    checks: list[CheckItem] = []

    n2_data = await get_wp_parsed_data(db, project_id, "N2")
    n5_data = await get_wp_parsed_data(db, project_id, "N5")
    pl_data = await get_wp_parsed_data(db, project_id, "PL")

    # VR-N2-01: N2 应交税费期末 = 期初 + 计提 − 缴纳 (blocking)
    # 触发条件：N2-1 saved（期初/期末字段存在）；缺失 → skip
    try:
        n2_closing = extract_decimal(n2_data, "n2_closing")
        n2_opening = extract_decimal(n2_data, "n2_opening")
        n2_accrued = extract_decimal(n2_data, "n2_accrued")
        n2_paid = extract_decimal(n2_data, "n2_paid")

        # N2-1 未保存（期末/期初缺失）→ skip
        n2_has_required = n2_closing is not None and n2_opening is not None

        if not n2_has_required:
            checks.append(_not_executed('N2勾稽:期末=期初+计提−缴纳', branch_id='n_cycle_triangle_reconciliation.1.missing', reason='N2-1 审定表未保存或数据不完整，跳过', severity='blocking'))
        else:
            accrued_val = n2_accrued or Decimal("0")
            paid_val = n2_paid or Decimal("0")
            expected = n2_opening + accrued_val - paid_val
            diff = abs(n2_closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('N2勾稽:期末=期初+计提−缴纳', details=f"N2 期末={n2_closing:,.2f}, "
                    f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('N2勾稽:期末=期初+计提−缴纳', reason=f"N2 期末={n2_closing:,.2f}, "
                    f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"N2 期末={n2_closing:,.2f}, "
                    f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                    f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-N2-01 check failed: %s", e)
        checks.append(_not_executed('N2勾稽:期末=期初+计提−缴纳', branch_id='n_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-N5-01: N5 所得税费用 ≈ 利润总额 × 税率 + 递延调整 (warning)
    # 汇总类规则时机铁律：利润总额未保存时 skip
    try:
        n5_total = extract_decimal(n5_data, "n5_total")
        profit_before_tax = extract_decimal(pl_data, "profit_before_tax")
        statutory_rate = extract_decimal(n5_data, "statutory_rate")
        deferred_adjustment = extract_decimal(n5_data, "deferred_adjustment")

        # N5 未保存 → skip
        n5_saved = n5_total is not None
        # 利润总额未保存 → skip（汇总类规则时机铁律）
        pl_saved = profit_before_tax is not None

        if not n5_saved or not pl_saved:
            checks.append(_not_executed('N5勾稽:所得税≈利润总额×税率+递延调整', branch_id='n_cycle_triangle_reconciliation.3.missing', reason='N5 审定表或利润总额（PL）未保存，跳过', severity='warning'))
        else:
            rate_val = statutory_rate if statutory_rate is not None else Decimal("0.25")
            deferred_val = deferred_adjustment or Decimal("0")
            expected = profit_before_tax * rate_val + deferred_val
            diff = abs(n5_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('N5勾稽:所得税≈利润总额×税率+递延调整', details=f"N5 所得税={n5_total:,.2f}, "
                    f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                    f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
            else:
                checks.append(_fail('N5勾稽:所得税≈利润总额×税率+递延调整', reason=f"N5 所得税={n5_total:,.2f}, "
                    f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                    f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"N5 所得税={n5_total:,.2f}, "
                    f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                    f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="warning"))
    except Exception as e:
        logger.warning("VR-N5-01 check failed: %s", e)
        checks.append(_not_executed('N5勾稽:所得税≈利润总额×税率+递延调整', branch_id='n_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
