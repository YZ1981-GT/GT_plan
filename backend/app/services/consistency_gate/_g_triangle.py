"""G 循环三角勾稽（VR-G7-01/G11-01/G1-01/G14-01，4 条规则）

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


async def build_g_triangle_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """4 条 G 投资循环三角勾稽规则 (VR-G7-01 + VR-G11-01 + VR-G1-01 + VR-G14-01)

    VR-G7-01: G7 权益法投资收益 = 被投资方净利润 × 持股比例 − 内部交易抵消
              (blocking, tolerance=1.0; shareholding_ratio=0/missing → skip)
    VR-G11-01: G11 投资收益 = G1+G4+G6+G7+G8 各子循环汇总
               (blocking, tolerance=1.0; G11 已保存且至少 1 个子循环已保存才触发，
               全部子循环未保存 → skip 避免误阻断)
    VR-G1-01: G1 公允价值变动 = 期末公允价值 − 期初公允价值
              (blocking, tolerance=1.0; 无 skip 逻辑，G1 内部勾稽)
    VR-G14-01: G14 信用减值损失 = G4 ECL 本期变动 + G6 ECL 本期变动
               (blocking, tolerance=1.0; G14 已保存且至少 1 个子循环已保存才触发，
               全部子循环未保存 → skip)

    Requirements: G-F6.2, G-F6.3, G-F6.4

    spec g-cycle-formula-second-tier-closure R4.4 裁决（4 条全保留，零口径重叠；
    裁决表 tmp_g_formula_review/GATE_RETIRE_TABLE.md）：本方法读体系 A parsed_data
    硬编码键，与新批 ``g_extra_checks``（g1/g4/g5/g6 共 7 条，走 checklist responses
    链）是两条独立数据链并存——VR-G7-01 待 g7_extra_checks 承接、VR-G11-01 待
    g11_extra_checks 承接、VR-G1-01 待 g1_extra_checks 承接（公允价值变动口径，
    非 g1.tb_diff 的跨表核对）、VR-G14-01 待 g14_extra_checks 承接。
    """
    checks: list[CheckItem] = []

    g1_data = await get_wp_parsed_data(db, project_id, "G1")
    g4_data = await get_wp_parsed_data(db, project_id, "G4")
    g6_data = await get_wp_parsed_data(db, project_id, "G6")
    g7_data = await get_wp_parsed_data(db, project_id, "G7")
    g8_data = await get_wp_parsed_data(db, project_id, "G8")
    g11_data = await get_wp_parsed_data(db, project_id, "G11")
    g14_data = await get_wp_parsed_data(db, project_id, "G14")

    # VR-G7-01: G7 权益法投资收益 = 净利润 × 持股比例 − 内部交易抵消 (blocking)
    # skip 逻辑：shareholding_ratio 为 0 或缺失时跳过
    try:
        recognized_income = extract_decimal(g7_data, "recognized_income")
        investee_net_profit = extract_decimal(g7_data, "investee_net_profit")
        shareholding_ratio = extract_decimal(g7_data, "shareholding_ratio")
        internal_offset = extract_decimal(g7_data, "internal_offset")

        # skip：持股比例为 0 或权益法投资未保存
        if shareholding_ratio is None or shareholding_ratio == Decimal("0"):
            checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.1.missing', reason='G7 持股比例为零或权益法投资未保存，跳过', severity='blocking'))
        elif (
            recognized_income is None
            or investee_net_profit is None
            or internal_offset is None
        ):
            checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.2.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = investee_net_profit * shareholding_ratio - internal_offset
            diff = abs(recognized_income - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', details=f"确认收益={recognized_income:,.2f}, "
                    f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                    f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', reason=f"确认收益={recognized_income:,.2f}, "
                    f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                    f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"确认收益={recognized_income:,.2f}, "
                    f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                    f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-G7-01 check failed: %s", e)
        checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.3.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-G11-01: G11 投资收益汇总 = G1+G4+G6+G7+G8 (blocking)
    # skip 逻辑：G11 已保存且至少 1 个子循环已保存才触发，全部子循环未保存时跳过
    try:
        g11_total = extract_decimal(g11_data, "g11_total")
        g1_income = extract_decimal(g1_data, "g1_income")
        g4_interest = extract_decimal(g4_data, "g4_interest")
        g6_interest = extract_decimal(g6_data, "g6_interest")
        g7_income = extract_decimal(g7_data, "g7_income")
        g8_disposal = extract_decimal(g8_data, "g8_disposal")

        # 校验时机约束：G11 未保存 → skip；任意子循环已保存才视为可触发
        g11_saved = g11_data is not None and g11_total is not None
        sub_values = [g1_income, g4_interest, g6_interest, g7_income, g8_disposal]
        any_sub_saved = any(v is not None for v in sub_values)

        if not g11_saved or not any_sub_saved:
            checks.append(_not_executed('G11勾稽:投资收益=G1+G4+G6+G7+G8', branch_id='g_cycle_triangle_reconciliation.4.missing', reason='子循环底稿未保存，跳过', severity='blocking'))
        else:
            # 缺失子循环视为 0（已至少 1 个保存，避免对方未填时误阻断的语义已覆盖）
            g1 = g1_income or Decimal("0")
            g4 = g4_interest or Decimal("0")
            g6 = g6_interest or Decimal("0")
            g7 = g7_income or Decimal("0")
            g8 = g8_disposal or Decimal("0")
            expected = g1 + g4 + g6 + g7 + g8
            diff = abs(g11_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('G11勾稽:投资收益=G1+G4+G6+G7+G8', details=f"G11 合计={g11_total:,.2f}, "
                    f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                    f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('G11勾稽:投资收益=G1+G4+G6+G7+G8', reason=f"G11 合计={g11_total:,.2f}, "
                    f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                    f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"G11 合计={g11_total:,.2f}, "
                    f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                    f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-G11-01 check failed: %s", e)
        checks.append(_not_executed('G11勾稽:投资收益=G1+G4+G6+G7+G8', branch_id='g_cycle_triangle_reconciliation.5.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-G1-01: G1 公允价值变动 = 期末公允价值 − 期初公允价值 (blocking)
    # 无 skip 逻辑（G1 内部勾稽）
    try:
        fv_change = extract_decimal(g1_data, "fv_change")
        fv_closing = extract_decimal(g1_data, "fv_closing")
        fv_opening = extract_decimal(g1_data, "fv_opening")

        if fv_change is None or fv_closing is None or fv_opening is None:
            checks.append(_not_executed('G1勾稽:公允价值变动=期末-期初', branch_id='g_cycle_triangle_reconciliation.6.missing', reason='数据不完整，跳过检查', severity='blocking'))
        else:
            expected = fv_closing - fv_opening
            diff = abs(fv_change - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('G1勾稽:公允价值变动=期末-期初', details=f"本期变动={fv_change:,.2f}, "
                    f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('G1勾稽:公允价值变动=期末-期初', reason=f"本期变动={fv_change:,.2f}, "
                    f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"本期变动={fv_change:,.2f}, "
                    f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-G1-01 check failed: %s", e)
        checks.append(_not_executed('G1勾稽:公允价值变动=期末-期初', branch_id='g_cycle_triangle_reconciliation.7.exception', reason=f"检查异常: {e}", severity='blocking'))

    # VR-G14-01: G14 信用减值损失 = G4 ECL 变动 + G6 ECL 变动 (blocking)
    # skip 逻辑：G14 已保存且至少 1 个子循环已保存才触发
    try:
        g14_total = extract_decimal(g14_data, "g14_total")
        g4_ecl_change = extract_decimal(g4_data, "g4_ecl_change")
        g6_ecl_change = extract_decimal(g6_data, "g6_ecl_change")

        g14_saved = g14_data is not None and g14_total is not None
        any_sub_saved = (g4_ecl_change is not None) or (g6_ecl_change is not None)

        if not g14_saved or not any_sub_saved:
            checks.append(_not_executed('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', branch_id='g_cycle_triangle_reconciliation.8.missing', reason='子循环底稿未保存，跳过', severity='blocking'))
        else:
            g4_ecl = g4_ecl_change or Decimal("0")
            g6_ecl = g6_ecl_change or Decimal("0")
            expected = g4_ecl + g6_ecl
            diff = abs(g14_total - expected)
            passed = diff < Decimal("1.0")
            if passed:
                checks.append(_ok('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', details=f"G14 合计={g14_total:,.2f}, "
                    f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
            else:
                checks.append(_fail('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', reason=f"G14 合计={g14_total:,.2f}, "
                    f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", details=f"G14 合计={g14_total:,.2f}, "
                    f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                    f"= {expected:,.2f}, "
                    f"差额={diff:,.2f}", severity="blocking"))
    except Exception as e:
        logger.warning("VR-G14-01 check failed: %s", e)
        checks.append(_not_executed('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', branch_id='g_cycle_triangle_reconciliation.9.exception', reason=f"检查异常: {e}", severity='blocking'))

    return checks
