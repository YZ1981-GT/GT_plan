"""序时账抽样范围过滤：结转损益凭证排除、锚点往来单位凭证、总体统计。

spec voucher-sampling-subject-rules 任务 2（需求 R1.4、R4.2，design ADR-7、§4.4）。

- 结转凭证 = 同一张凭证（项目 + 账套 + 主体 + 日期 + 凭证字 + 凭证号）里有本年利润分录；
  本年利润的客户科目由调用方经科目映射取（``resolve_effective_codes(['4103'])``）。
  写成非相关 NOT IN（先取结转凭证键），原因见 :func:`closing_voucher_clause`。
- 锚点往来单位：K3-5 / K3-6 的总体只取锚点行往来单位在辅助明细账里出现过的凭证。
- ``population_stats``：与抽样同一组条件一次查出笔数、金额、≥ 阈值的笔数与金额、第 k 大金额。

本模块在 ``ledger_sampling_service`` 之后加载（那边在 ``build_ledger_query`` 里延迟导入本模块）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Iterable, Literal, Optional
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.util import ClauseAdapter

from app.models.audit_platform_models import TbAuxLedger
from app.services.dataset_query import get_active_filter
from app.services.ledger_sampling_service import (
    AUX_PARTY_TYPES,
    ledger_line_amount,
    ledger_line_magnitude,
)
from app.services.voucher_identity import (
    VoucherKey,
    norm_text,
    parse_voucher_keys,
    voucher_key_sql,
    voucher_key_tuple,
    voucher_keys_in,
)

if TYPE_CHECKING:
    from app.services.ledger_sampling_service import LedgerQueryFilters


def _clean_codes(codes: Iterable[Any]) -> list[str]:
    return sorted({norm_text(c) for c in codes or () if norm_text(c)})


def closing_voucher_clause(
    tbl: sa.Table,
    codes: Iterable[Any],
    scope: ColumnElement,
    *,
    date_start: Optional[date] = None,
    date_end: Optional[date] = None,
) -> ColumnElement:
    """本行所在凭证里没有 ``codes``（前缀匹配）科目的分录。``codes`` 为空 = 不限。

    ``scope`` 是外层的当前账套条件（``get_active_filter`` 对 ``tbl`` 的结果），换到别名上后限定子查询
    与外层同项目、同年度、同账套 —— 等价于逐行相关的「同项目 + 账套 + 主体 + 日期 + 凭证字 + 号」
    NOT EXISTS。写成非相关 NOT IN 是因为华氏实测（tmp_voucher_rules/explain_notin_result.txt）：
    相关 NOT EXISTS 走逐行嵌套循环，6001 全年 32 万行 21.8 秒；先取本年利润凭证键（全年 13 行）
    走 hashed SubPlan 1.7 秒，12 月 0.18 秒。凭证键四列在 tb_ledger 上都非空（凭证字已 COALESCE），
    子查询另加非空条件，避免 NOT IN 遇 NULL 整体失效。结转凭证的本年利润那一行本身也一并排除。
    """
    prefixes = _clean_codes(codes)
    if not prefixes:
        return sa.true()
    c = tbl.alias("closing_line")
    inner = sa.select(*voucher_key_sql(c)).where(
        ClauseAdapter(c).traverse(scope),
        c.c.company_code.isnot(None),
        c.c.voucher_date.isnot(None),
        c.c.voucher_no.isnot(None),
        sa.or_(*(c.c.account_code.like(f"{p}%") for p in prefixes)),
    )
    if date_start is not None:
        inner = inner.where(c.c.voucher_date >= date_start)
    if date_end is not None:
        inner = inner.where(c.c.voucher_date <= date_end)
    return voucher_key_tuple(tbl).not_in(inner)


def include_vouchers_clause(tbl: sa.Table, keys: Iterable[Any]) -> ColumnElement:
    """只取这些凭证（凭证键串或 VoucherKey）的分录；空集合 = 一行都不取。"""
    items = list(keys)
    parsed = [k for k in items if isinstance(k, VoucherKey)] + parse_voucher_keys(
        k for k in items if not isinstance(k, VoucherKey)
    )
    return voucher_keys_in(tbl, parsed)


def apply_scope_filters(
    stmt: Select, tbl: sa.Table, filters: "LedgerQueryFilters", scope: ColumnElement,
) -> Select:
    """``build_ledger_query`` 的接入点：结转排除 + 锚点凭证（``None`` 不限，``[]`` 空抽）。"""
    if filters.exclude_closing_codes:
        stmt = stmt.where(closing_voucher_clause(
            tbl, filters.exclude_closing_codes, scope, date_start=filters.date_start, date_end=filters.date_end))
    if filters.include_voucher_keys is not None:
        stmt = stmt.where(include_vouchers_clause(tbl, list(filters.include_voucher_keys)))
    return stmt


async def anchor_voucher_keys(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    party_names: Iterable[Any],
    account_codes: Iterable[Any] = (),
) -> list[VoucherKey]:
    """锚点往来单位在辅助明细账（当前账套）里出现过的凭证键，按凭证键排序。

    ``party_names`` 全空 → 返回 ``[]``（调用方据此空抽并说明）；``account_codes`` 为客户科目，
    前缀匹配，空 = 不限科目。只认交易对手类维度（客户 / 供应商 / 往来单位 / 职员）。
    """
    names = _clean_codes(party_names)
    if not names:
        return []
    aux = TbAuxLedger.__table__
    active = await get_active_filter(db, aux, project_id, year)
    stmt = sa.select(*voucher_key_sql(aux)).where(
        active,
        aux.c.aux_type.in_(list(AUX_PARTY_TYPES)),
        aux.c.aux_name.in_(names),
        aux.c.voucher_no.isnot(None),
        aux.c.voucher_date.isnot(None),
    )
    prefixes = _clean_codes(account_codes)
    if prefixes:
        stmt = stmt.where(sa.or_(*(aux.c.account_code.like(f"{p}%") for p in prefixes)))
    stmt = stmt.group_by(*voucher_key_sql(aux))
    rows = (await db.execute(stmt)).all()
    keys = {
        VoucherKey.of(year=year, company_code=r[0], voucher_date=r[1], voucher_type=r[2], voucher_no=r[3])
        for r in rows
        if norm_text(r[3])
    }
    return sorted(keys, key=VoucherKey.parts)


@dataclass(frozen=True)
class PopulationStats:
    count: int
    amount: Decimal
    key_count: int = 0  # 金额 ≥ 阈值的笔数（没给阈值为 0）
    key_amount: Decimal = Decimal("0")
    kth_amount: Optional[Decimal] = None  # 第 k 大金额；总体不足 k 笔或没给 k 为 None


def _amount_expr(sub: Any, basis: str) -> ColumnElement:
    return ledger_line_magnitude(sub) if basis == "magnitude" else ledger_line_amount(sub)


def _dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


async def kth_amount(
    db: AsyncSession, query: Select, k: int, *, amount_basis: Literal["signed", "magnitude"] = "magnitude",
) -> Optional[Decimal]:
    """总体里第 ``k`` 大的单行金额（1 起）；不足 ``k`` 笔返回 None。"""
    if k < 1:
        return None
    sub = query.order_by(None).limit(None).offset(None).subquery()
    amt = _amount_expr(sub, amount_basis)
    value = (await db.execute(sa.select(amt).order_by(amt.desc()).offset(k - 1).limit(1))).scalar()
    return None if value is None else _dec(value)


async def top_amounts(
    db: AsyncSession, query: Select, n: int, *, amount_basis: Literal["signed", "magnitude"] = "magnitude",
) -> list[Decimal]:
    """总体里金额最大的 ``n`` 笔（降序）；第 k 大 = 结果第 k 个（与 :func:`kth_amount` 同一排序），一次查询取多个 k。"""
    if n < 1:
        return []
    sub = query.order_by(None).limit(None).offset(None).subquery()
    amt = _amount_expr(sub, amount_basis)
    return [_dec(v) for v in (await db.execute(sa.select(amt).order_by(amt.desc()).limit(n))).scalars()]


async def count_at_least(
    db: AsyncSession, query: Select, thresholds: list[Decimal], *,
    amount_basis: Literal["signed", "magnitude"] = "magnitude",
) -> dict[Decimal, int]:
    """每个阈值下金额 ≥ 阈值的笔数（与 :func:`population_stats` 的 key_count 同一比较），一次查询。"""
    values = sorted(set(thresholds))
    if not values:
        return {}
    sub = query.order_by(None).limit(None).offset(None).subquery()
    amt = _amount_expr(sub, amount_basis)
    row = (await db.execute(sa.select(*[sa.func.sum(sa.case((amt >= v, 1), else_=0)) for v in values])
                            .select_from(sub))).one()
    return {v: int(row[i] or 0) for i, v in enumerate(values)}


async def population_stats(
    db: AsyncSession,
    query: Select,
    *,
    threshold: Optional[Decimal] = None,
    k: Optional[int] = None,
    amount_basis: Literal["signed", "magnitude"] = "magnitude",
) -> PopulationStats:
    """``query`` 为 ``build_ledger_query`` 的结果（同一组条件、同一排除口径）。"""
    sub = query.order_by(None).limit(None).offset(None).subquery()
    amt = _amount_expr(sub, amount_basis)
    cols = [sa.func.count(), sa.func.sum(amt)]
    if threshold is not None:
        hit = amt >= threshold
        cols += [sa.func.sum(sa.case((hit, 1), else_=0)), sa.func.sum(sa.case((hit, amt), else_=0))]
    row = (await db.execute(sa.select(*cols).select_from(sub))).one()
    kth = await kth_amount(db, query, k, amount_basis=amount_basis) if k else None
    return PopulationStats(
        count=int(row[0] or 0),
        amount=_dec(row[1]),
        key_count=int(row[2] or 0) if threshold is not None else 0,
        key_amount=_dec(row[3]) if threshold is not None else Decimal("0"),
        kth_amount=kth,
    )
