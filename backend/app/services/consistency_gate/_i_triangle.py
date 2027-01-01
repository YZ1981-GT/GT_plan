"""I 循环三角勾稽（VR-I1-01/I3-01，2 条规则）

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


async def build_i_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """2 条 I 无形资产循环三角勾稽规则 (VR-I1-01 + VR-I3-01)

    VR-I1-01: 无形资产期末 = 期初 + 增加(I1-5) − 减少(I1-6) − 摊销(I1-10/I1-11) (blocking, tolerance=1.0)
    VR-I3-01: 商誉期末 = 期初 − 减值损失(I3-6) (blocking, tolerance=1.0)

    spec i-cycle-formula-second-tier-closure R3：VR-I6-01 检查逻辑退役（研发费用总额=费用化+资本化
    与 ``i_extra_checks.i6_subject_checks`` 的同型条目重复），其口径由 ``check_i_cycle_hub_checks``
    → ``i_extra_checks`` 承接（公式中心五科条目）；VR-I1-01/VR-I3-01 是时点三角恒等式，与公式中心
    「审定↔TB 余额核对」不同型 ⇒ 保留注明（第二批承接）。
    """
    checks: list[CheckItem] = []

    i1_data = await get_wp_parsed_data(db, project_id, "I1")
    i3_data = await get_wp_parsed_data(db, project_id, "I3")

    # VR-I1-01: 无形资产期末 = 期初 + 增加 − 减少 − 摊销 (blocking)
    try:
        closing = extract_decimal(i1_data, "intangible_asset_closing")
        opening = extract_decimal(i1_data, "intangible_asset_opening")
        additions = extract_decimal(i1_data, "intangible_asset_additions")
        disposals = extract_decimal(i1_data, "intangible_asset_disposals")
        amortization = extract_decimal(i1_data, "current_amortization")

        if (
            closing is None
            or opening is None
            or additions is None
            or disposals is None
            or amortization is None
        ):
            checks.append(_not_executed('I1勾稽:无形资产期末=期初+增加-减少-摊销', branch_id='i_cycle_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = opening + additions - disposals - amortization
            diff = abs(closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('I1勾稽:无形资产期末=期初+增加-减少-摊销', details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 增加={additions:,.2f} "
                    f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('I1勾稽:无形资产期末=期初+增加-减少-摊销', reason=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 增加={additions:,.2f} "
                    f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} + 增加={additions:,.2f} "
                    f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-I1-01 check failed: %s", e)
        checks.append(_not_executed('I1勾稽:无形资产期末=期初+增加-减少-摊销', branch_id='i_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-I3-01: 商誉期末 = 期初 − 减值损失 (blocking, 不摊销)
    try:
        closing = extract_decimal(i3_data, "goodwill_closing")
        opening = extract_decimal(i3_data, "goodwill_opening")
        impairment_loss = extract_decimal(i3_data, "goodwill_impairment_loss")

        if closing is None or opening is None or impairment_loss is None:
            checks.append(_not_executed('I3勾稽:商誉期末=期初-减值损失', branch_id='i_cycle_triangle_reconciliation.3.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = opening - impairment_loss
            diff = abs(closing - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('I3勾稽:商誉期末=期初-减值损失', details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('I3勾稽:商誉期末=期初-减值损失', reason=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                    f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-I3-01 check failed: %s", e)
        checks.append(_not_executed('I3勾稽:商誉期末=期初-减值损失', branch_id='i_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

    return checks
