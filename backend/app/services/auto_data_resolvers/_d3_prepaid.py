"""D3 预收账款 Auto Data Resolvers.

2个resolver:
- d3_tb_unadjusted: trial_balance 科目2203 期初/期末未审数
- d3_ledger_analysis: tb_ledger 科目2203 借方/贷方发生额+按对方科目分拆

口径（与 D4 resolver 同，spec d3-d4-formula-hub-linkage 续）：
- 取数走 ``get_active_filter``（数据集隔离；原先裸 ``is_deleted = false`` 会把 superseded 数据集一起算，
  重药安徽 2203 辅助余额就有两份数据集）；
- 上期没有数据返回 None（原先塌成 0，与「上期为 0」分不清）。

Usage:
    result = await resolve_auto_data_source(db, project_id, year, "d3_tb_unadjusted")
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

_CODE = "2203"


async def _tb_unadjusted(db: AsyncSession, project_id: UUID, year: int) -> float | None:
    active = await get_active_filter(db, TrialBalance.__table__, project_id, year)
    row = (await db.execute(sa.select(
        sa.func.sum(TrialBalance.unadjusted_amount).label("amt"), sa.func.count().label("n"),
    ).where(active, TrialBalance.standard_account_code == _CODE))).one()
    return None if not row.n else float(row.amt or 0)


# ═══════════════════════════════════════════════════════════════════════════════
# Resolver 1: d3_tb_unadjusted — 科目2203期初/期末未审数
# ═══════════════════════════════════════════════════════════════════════════════


@auto_resolver("d3_tb_unadjusted")
async def _resolve_d3_tb_unadjusted(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    **kwargs: Any,
) -> dict[str, Any]:
    """从 trial_balance 获取科目2203的本期/上期未审数（上期 = 上年试算表；没有返回 None）。

    Returns:
        {"summary": str, "prior_unadjusted": float | None, "current_unadjusted": float | None}
    """
    current: float | None = None
    prior: float | None = None
    try:
        current = await _tb_unadjusted(db, project_id, year)
        prior = await _tb_unadjusted(db, project_id, year - 1)
    except Exception as e:  # noqa: BLE001
        logger.warning("d3_tb_unadjusted 查询失败: %s", e)

    def fmt(v: float | None) -> str:
        return "无数据" if v is None else f"{v:,.0f}"

    summary = f"预收账款2203: 期末未审={fmt(current)}，期初未审={fmt(prior)}"
    return {"summary": summary, "prior_unadjusted": prior, "current_unadjusted": current}


# ═══════════════════════════════════════════════════════════════════════════════
# Resolver 2: d3_ledger_analysis — 科目2203借方/贷方发生额+对方科目分拆
# ═══════════════════════════════════════════════════════════════════════════════


@auto_resolver("d3_ledger_analysis")
async def _resolve_d3_ledger_analysis(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    **kwargs: Any,
) -> dict[str, Any]:
    """从 tb_ledger 科目2203取借方/贷方发生额+按对方科目分拆。

    🔴 数据可用性警示：``tb_ledger.counterpart_account`` 真库填充率仅 **0.2%**（2026-09-06 实测
    15,162 / 6,954,511 行非空），绝大多数行落进「未知」—— 这是数据侧缺口而非取数缺陷。

    Returns:
        {"summary", "debit_total", "credit_total", "debit_by_counter": [...], "credit_by_counter": [...]}
    """
    debit_total = 0.0
    credit_total = 0.0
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
                bucket.append({"account": row.counter, "amount": float(row.amount)})
        debit_total = sum(r["amount"] for r in debit_by_counter)
        credit_total = sum(r["amount"] for r in credit_by_counter)
    except Exception as e:  # noqa: BLE001
        logger.warning("d3_ledger_analysis 查询失败: %s", e)

    summary = f"预收2203: 借方合计={debit_total:,.0f}，贷方合计={credit_total:,.0f}"

    return {
        "summary": summary,
        "debit_total": debit_total,
        "credit_total": credit_total,
        "debit_by_counter": debit_by_counter,
        "credit_by_counter": credit_by_counter,
    }
