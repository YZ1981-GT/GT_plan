"""D7 合同负债 auto_data resolvers.

2个resolver:
- d7_tb_unadjusted: trial_balance 科目2205 期初/期末未审数
- d7_ledger_analysis: tb_ledger 科目2205 借方/贷方发生额 + 按对方科目分拆（D7-4「从序时账导入」）

口径（与 D3 resolver 同，spec d5-d6-d7-formula-hub-linkage §3）：
- 取数走 ``get_active_filter``（数据集隔离；原先裸 ``is_deleted = false`` 会把 superseded 数据集一起算）；
- 序时账按科目前缀匹配 ``2205%``（原先 ``account_code = '2205'`` 只认一级码，明细科目全漏）、按凭证日期限本年；
- 上期没有数据返回 None（原先塌成 0，与「上期为 0」分不清）。

Usage:
    result = await resolve_auto_data_source(db, project_id, year, "d7_tb_unadjusted")
    result = await resolve_auto_data_source(db, project_id, year, "d7_ledger_analysis")
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TbLedger, TrialBalance
from app.services.auto_data_resolvers import auto_resolver
from app.services.dataset_query import get_active_filter

logger = logging.getLogger(__name__)

_CODE = "2205"


async def _tb_unadjusted(db: AsyncSession, project_id: UUID, year: int) -> float | None:
    active = await get_active_filter(db, TrialBalance.__table__, project_id, year)
    row = (await db.execute(sa.select(
        sa.func.sum(TrialBalance.unadjusted_amount).label("amt"), sa.func.count().label("n"),
    ).where(active, TrialBalance.standard_account_code == _CODE))).one()
    return None if not row.n else float(row.amt or 0)


@auto_resolver("d7_tb_unadjusted")
async def _resolve_d7_tb_unadjusted(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    **kwargs: Any,
) -> dict[str, Any]:
    """从 trial_balance 获取科目2205的本期/上期未审数（上期 = 上年试算表；没有返回 None）。"""
    current: float | None = None
    prior: float | None = None
    try:
        current = await _tb_unadjusted(db, project_id, year)
        prior = await _tb_unadjusted(db, project_id, year - 1)
    except Exception as e:  # noqa: BLE001
        logger.warning("d7_tb_unadjusted 查询失败: %s", e)

    def fmt(v: float | None) -> str:
        return "无数据" if v is None else f"{v:,.0f}"

    return {"summary": f"合同负债2205: 期末未审={fmt(current)}，期初未审={fmt(prior)}",
            "prior_unadjusted": prior, "current_unadjusted": current}


@auto_resolver("d7_ledger_analysis")
async def _resolve_d7_ledger_analysis(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    **kwargs: Any,
) -> dict[str, Any]:
    """从 tb_ledger 获取科目2205的借方/贷方发生额，按对方科目分拆。

    🔴 数据可用性警示：``tb_ledger.counterpart_account`` 真库填充率极低，绝大多数行落进「未知」—— 数据侧缺口。
    分析表的「试算表总计」两格由公式管理刷新按余额表写（``formula_hub.d3_analysis_totals.D7``），本 resolver 只给分拆。

    Returns:
        {"summary", "debit_total", "credit_total",
         "debit_by_counter": [{"counter_account", "amount"}], "credit_by_counter": [...]}
    """
    debit_by_counter: list[dict[str, Any]] = []
    credit_by_counter: list[dict[str, Any]] = []
    try:
        active = await get_active_filter(db, TbLedger.__table__, project_id, year)
        counter = sa.func.coalesce(TbLedger.counterpart_account, sa.literal("未知"))
        for column, bucket in ((TbLedger.debit_amount, debit_by_counter), (TbLedger.credit_amount, credit_by_counter)):
            amount = sa.func.coalesce(sa.func.sum(column), 0)
            result = await db.execute(
                sa.select(counter.label("counter"), amount.label("amount")).where(
                    active,
                    sa.extract("year", TbLedger.voucher_date) == year,
                    TbLedger.account_code.like(f"{_CODE}%"),
                    column > 0,
                ).group_by(counter).order_by(amount.desc())
            )
            for row in result.fetchall():
                bucket.append({"counter_account": row.counter, "amount": float(row.amount)})
    except Exception as e:  # noqa: BLE001
        logger.warning("d7_ledger_analysis 查询失败: %s", e)
    debit_total = sum(r["amount"] for r in debit_by_counter)
    credit_total = sum(r["amount"] for r in credit_by_counter)
    return {
        "summary": f"合同负债2205: 借方发生={debit_total:,.0f}，贷方发生={credit_total:,.0f}",
        "debit_total": debit_total,
        "credit_total": credit_total,
        "debit_by_counter": debit_by_counter,
        "credit_by_counter": credit_by_counter,
    }
