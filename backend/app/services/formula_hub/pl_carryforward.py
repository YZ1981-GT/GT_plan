"""损益类调整是否已结转到未分配利润（spec real-project-eval-defect-closure R7）。

资产负债表取未分配利润是从试算表读 ``4104`` / ``3201``（国企码）。调整分录批准后计入试算表的 ``aje_adjustment`` /
``rje_adjustment``，但损益类的那一半不会自动进权益 —— 结转只在 M6 未分配利润底稿「从试算表取数 + 显式发布」
时写 ``wp_adjustment``。所以批准一笔「借 信用减值损失 / 贷 坏账准备」之后，资产侧少了 100、权益侧没动，
资产负债表就差 100，而刷新与门禁都不说为什么（2026-12-22 重药安徽实测：报表差额随 AJE 同步扩大）。

本模块只算差额并给一句中文提示，**不写试算表**（审定数入试算表只走显式发布门，见 #conventions）。

口径（与报表取数一致）：
- 损益类调整净额 = Σ 收入类(aje+rje) − Σ 费用类(aje+rje)，每类按 ``tb_leaf_codes.select_leaves`` 的叶子规则；
  试算表金额按科目自然方向存正数（收入正 = 收入增加、费用正 = 费用增加）⇒ 净额为正表示利润增加。
- 权益侧已反映额 = Σ 未分配利润族(aje+rje+wp)，同叶子规则。``wp_adjustment`` 是 M6 发布写的那一笔，
  ``aje+rje`` 覆盖「分录直接贷记未分配利润」的做法。
- 差额 = 净额 − 权益侧；``|差额| > 0.01`` 才提示（差额同时等于资产负债表两侧的差额）。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: 未分配利润 / 本年利润族：上市码 4104（利润分配）、4103（本年利润）；国企码 3201（利润分配）。
#: 按前缀匹配 ⇒ 覆盖 410401 / 320104 这类下级码。
RETAINED_EARNINGS_PREFIXES: tuple[str, ...] = ("4103", "4104", "3201")

#: 差额容差（元）：与门禁 / 报表配平同一量级
TOLERANCE = Decimal("0.01")

#: 结转入口（提示里指给用户的去处）
CARRYFORWARD_HINT = "请到 M6 未分配利润底稿「从试算表取数」后发布，把损益结转计入未分配利润"


def _dec(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _fmt(value: Decimal) -> str:
    return f"{value:,.2f}"


def build_notice(net: Decimal, equity: Decimal, difference: Decimal) -> str:
    """中文提示：两个金额、差额、后果、去处。"""
    direction = "多" if difference > 0 else "少"
    return (
        f"损益类调整净额 {_fmt(net)}，未分配利润侧已反映 {_fmt(equity)}，相差 {_fmt(difference)}："
        f"损益调整尚未结转到未分配利润，资产负债表资产侧会比负债和所有者权益侧{direction} {_fmt(abs(difference))}。"
        f"{CARRYFORWARD_HINT}。"
    )


async def check_pl_carryforward(db: AsyncSession, project_id: UUID, year: int) -> dict[str, Any]:
    """返回 ``{"pending": bool, "pl_net", "equity_adjustment", "difference", "notice"}``。

    ``pending`` 为真表示有损益调整没结转；没有损益调整、或已全额结转 ⇒ ``pending=False``、``notice=None``。
    只读。
    """
    from app.models.audit_platform_models import TrialBalance
    from app.services.tb_leaf_codes import select_leaves

    rows = (await db.execute(
        sa.select(
            TrialBalance.standard_account_code,
            TrialBalance.account_category,
            TrialBalance.aje_adjustment,
            TrialBalance.rje_adjustment,
            TrialBalance.wp_adjustment,
        ).where(
            TrialBalance.project_id == project_id,
            TrialBalance.year == year,
            TrialBalance.is_deleted == sa.false(),
        )
    )).all()

    def total(items: list[Any], amount_of) -> Decimal:
        return select_leaves(items, lambda r: str(r[0] or ""), amount_of).total if items else Decimal("0")

    def by_category(name: str) -> list[Any]:
        return [r for r in rows if str(getattr(r[1], "value", r[1]) or "") == name]

    entry_adj = lambda r: _dec(r[2]) + _dec(r[3])  # noqa: E731 —— 分录调整（aje + rje）
    net = total(by_category("revenue"), entry_adj) - total(by_category("expense"), entry_adj)
    retained = [r for r in rows if str(r[0] or "").startswith(RETAINED_EARNINGS_PREFIXES)]
    equity = total(retained, lambda r: entry_adj(r) + _dec(r[4]))
    difference = net - equity
    pending = abs(difference) > TOLERANCE
    return {
        "pending": pending,
        "pl_net": net,
        "equity_adjustment": equity,
        "difference": difference,
        "notice": build_notice(net, equity, difference) if pending else None,
    }


async def carryforward_notices(db: AsyncSession, project_id: UUID, year: int) -> list[str]:
    """提示列表（没有待结转就是空表）。读失败只回空表：提示不该让刷新步骤失败。"""
    import logging

    try:
        result = await check_pl_carryforward(db, project_id, year)
    except Exception:  # noqa: BLE001 —— 纯提示，失败不影响刷新
        logging.getLogger(__name__).warning(
            "损益结转提示计算失败 project=%s year=%s", project_id, year, exc_info=True,
        )
        return []
    return [result["notice"]] if result["notice"] else []
