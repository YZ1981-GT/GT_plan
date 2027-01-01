"""E1 货币资金与现金流量表交叉勾稽（3 条规则）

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
from app.services.consistency_gate._helpers import (
    get_dynamic_tolerance, get_e1_audited_amount, get_cfs_ending_cash,
    get_cfs_net_change, get_e1_period_change, get_tb_cash_total,
)

logger = logging.getLogger(__name__)


async def build_e1_cfs_checks(db: AsyncSession, project_id: UUID, year: int) -> list[CheckItem]:
    """3 条 E1↔CFS 勾稽规则

    1. E1-1!R18 期末审定数 == CFS 期末现金等价物
    2. E1-1 期末-期初 == CFS 现金净增加额
    3. E1-1!R20 试算平衡表数 == TB(1001+1002+1012+1502)

    容差: max(1.0, 重要性水平 × 0.001) — 三档判定:
    - 偏差 ≤ 容差        → passed=True (severity=info, 等价)
    - 容差 < 偏差 ≤ 2× 容差 → passed=False, severity=warning
    - 偏差 > 2× 容差     → passed=False, severity=blocking
    """
    from app.services.consistency_gate._balance_checks import CFS_NOT_COMPILED_REASON, cfs_main_compiled

    tolerance = await get_dynamic_tolerance(db, project_id, year)
    checks: list[CheckItem] = []

    # 规则 1:E1 期末审定数 vs CFS 期末现金等价物
    try:
        # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
        async with db.begin_nested():
            e1_end = await get_e1_audited_amount(db, project_id, year)
            cfs_end = await get_cfs_ending_cash(db, project_id, year)
            cfs_ready = await cfs_main_compiled(db, project_id, year)
        if cfs_end is not None and not cfs_ready:  # 主表全 0 = 还没编制，不按 0 比对报失败
            checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.1.missing', reason=CFS_NOT_COMPILED_REASON, severity='warning'))
        elif e1_end is None or cfs_end is None:
            checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.1.missing', reason=f"数据不完整(E1={e1_end}, CFS={cfs_end}),跳过检查", severity='warning'))
        else:
            diff = abs(e1_end - cfs_end)
            if diff <= tolerance:
                sev, ok = "warning", True
            elif diff <= tolerance * Decimal("2"):
                sev, ok = "warning", False
            else:
                sev, ok = "blocking", False
            if ok:
                checks.append(_ok('E1↔CFS:期末现金等价物勾稽', details=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                    f"CFS 期末现金等价物={cfs_end:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
            else:
                checks.append(_fail('E1↔CFS:期末现金等价物勾稽', reason=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                    f"CFS 期末现金等价物={cfs_end:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                    f"CFS 期末现金等价物={cfs_end:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
    except Exception as e:
        logger.warning("E1↔CFS rule 1 failed: %s", e)
        checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.2.exception', reason=f"检查异常: {e}", severity='warning'))

    # 规则 2:E1 期末-期初 vs CFS 现金净增加额
    try:
        # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
        async with db.begin_nested():
            e1_change = await get_e1_period_change(db, project_id, year)
            cfs_change = await get_cfs_net_change(db, project_id, year)
            cfs_ready = await cfs_main_compiled(db, project_id, year)
        if cfs_change is not None and not cfs_ready:
            checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.3.missing', reason=CFS_NOT_COMPILED_REASON, severity='warning'))
        elif e1_change is None or cfs_change is None:
            checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.3.missing', reason=f"数据不完整(E1 变动={e1_change}, CFS 净增={cfs_change}),跳过", severity='warning'))
        else:
            diff = abs(e1_change - cfs_change)
            if diff <= tolerance:
                sev, ok = "warning", True
            elif diff <= tolerance * Decimal("2"):
                sev, ok = "warning", False
            else:
                sev, ok = "blocking", False
            if ok:
                checks.append(_ok('E1↔CFS:本期现金净增加额勾稽', details=f"E1 期末-期初={e1_change:,.2f}, "
                    f"CFS 现金净增加额={cfs_change:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
            else:
                checks.append(_fail('E1↔CFS:本期现金净增加额勾稽', reason=f"E1 期末-期初={e1_change:,.2f}, "
                    f"CFS 现金净增加额={cfs_change:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 期末-期初={e1_change:,.2f}, "
                    f"CFS 现金净增加额={cfs_change:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
    except Exception as e:
        logger.warning("E1↔CFS rule 2 failed: %s", e)
        checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

    # 规则 3:E1-1 vs TB(1001+1002+1012+1502)
    try:
        # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
        async with db.begin_nested():
            e1_total = await get_e1_audited_amount(db, project_id, year)
            tb_total = await get_tb_cash_total(db, project_id, year)
        if e1_total is None or tb_total is None:
            checks.append(_not_executed('E1↔TB:试算平衡表数勾稽', branch_id='e1_cfs_reconciliation.5.missing', reason=f"数据不完整(E1={e1_total}, TB={tb_total}),跳过", severity='warning'))
        else:
            diff = abs(e1_total - tb_total)
            if diff <= tolerance:
                sev, ok = "warning", True
            elif diff <= tolerance * Decimal("2"):
                sev, ok = "warning", False
            else:
                sev, ok = "blocking", False
            if ok:
                checks.append(_ok('E1↔TB:试算平衡表数勾稽', details=f"E1 货币资金审定数={e1_total:,.2f}, "
                    f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
            else:
                checks.append(_fail('E1↔TB:试算平衡表数勾稽', reason=f"E1 货币资金审定数={e1_total:,.2f}, "
                    f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 货币资金审定数={e1_total:,.2f}, "
                    f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                    f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
    except Exception as e:
        logger.warning("E1↔CFS rule 3 failed: %s", e)
        checks.append(_not_executed('E1↔TB:试算平衡表数勾稽', branch_id='e1_cfs_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

    return checks
