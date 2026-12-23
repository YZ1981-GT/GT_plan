"""余额表 → 标准科目汇总的共用构件（spec post-push-residual-defect-closure R1）。

未审数重算（``TrialBalanceService.recalc_unadjusted``）与试算表端点的本期发生额（``include_movement``）
共用同一套口径，不各写一份：

* 只汇总**叶子节点**：客户科目表是多级树（1122 / 1122.01），父级余额 = 子级之和，父子全加会双计；
* 标准科目按**最长前缀映射**解析：叶子自身没映射就继承最近的已映射祖先（1651.02 → 1651 → 1641），
  无任何已映射祖先的叶子返回 NULL（不计入）。

🔴 损益类（5xxx / 6xxx）含年末结转分录时借贷两侧**恒相等**（见 ``four_table/pl_occurrence``），
本期发生额的借 / 贷是原始事实，不能拿「贷 − 借」当本期净发生额；损益金额以试算表单边口径为准。
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import AccountMapping, TbBalance


def leaf_condition(bal):
    """``bal`` 行是叶子：同项目、同年度、同数据集下没有以它为前缀的子科目。"""
    child = bal.alias("tb_child")
    return ~sa.exists(
        sa.select(sa.literal(1))
        .select_from(child)
        .where(
            child.c.project_id == bal.c.project_id,
            child.c.year == bal.c.year,
            child.c.is_deleted == sa.false(),
            child.c.account_code != bal.c.account_code,
            child.c.account_code.like(bal.c.account_code.concat(".%")),
            # 子级须与父级同数据集才算其子科目（active dataset 已由 balance_filter 锁定 bal）
            sa.or_(
                child.c.dataset_id == bal.c.dataset_id,
                sa.and_(child.c.dataset_id.is_(None), bal.c.dataset_id.is_(None)),
            ),
        )
    )


def resolved_standard_code(bal):
    """``bal`` 行的标准科目码：自身有映射用自身，否则取最近的已映射祖先（按原科目码长度取最长前缀）。"""
    mp_anc = AccountMapping.__table__.alias("mp_anc")
    return (
        sa.select(mp_anc.c.standard_account_code)
        .where(
            mp_anc.c.project_id == bal.c.project_id,
            mp_anc.c.is_deleted == sa.false(),
            sa.or_(
                bal.c.account_code == mp_anc.c.original_account_code,
                bal.c.account_code.like(mp_anc.c.original_account_code.concat(".%")),
            ),
        )
        .order_by(sa.func.length(mp_anc.c.original_account_code).desc())
        .limit(1)
        .correlate(bal)
        .scalar_subquery()
    )


def signed_balance_expr(table, period: str, *, fallback=None):
    """期初 / 期末余额归一为「借正贷负」（``period`` ∈ ``opening`` / ``closing``；tb_balance / tb_aux_balance 通用）。

    借贷分列（``{period}_debit`` / ``{period}_credit``）任一有值 ⇒ 取 ``借 − 贷``：分列是源文件原值，现行 converter、
    符号迁移脚本、2026-06 一次性方向回填都不改它；方向列却可能写错 —— 回填脚本把「借方栏填负数」判成 debit 且不动余额
    （和平药房 1122.11 余额 −40,319,819.03 / debit），按方向取绝对值就翻成正数，差额算两遍。
    分列全空（净额 + 方向导入）才按方向列：credit → −ABS、debit → +ABS、方向缺失 → 原值；
    调用方在分列全空时另有口径（如只对 v2 行按方向取号）就传 ``fallback``。
    """
    debit, credit = table.c[f"{period}_debit"], table.c[f"{period}_credit"]
    if fallback is None:
        amount, direction = table.c[f"{period}_balance"], table.c[f"{period}_direction"]
        fallback = sa.case(
            (direction == "credit", -sa.func.abs(amount)),
            (direction == "debit", sa.func.abs(amount)),
            else_=amount,
        )
    return sa.case(
        (sa.or_(debit.isnot(None), credit.isnot(None)), sa.func.coalesce(debit, 0) - sa.func.coalesce(credit, 0)),
        else_=fallback,
    )


def period_movement_query(bal, balance_filter, account_codes: list[str] | None = None):
    """按标准科目汇总叶子的本期借 / 贷方发生额：列 ``standard_account_code`` / ``total_debit`` / ``total_credit``。"""
    period_sub = (
        sa.select(
            resolved_standard_code(bal).label("std"),
            bal.c.debit_amount.label("dr"),
            bal.c.credit_amount.label("cr"),
        )
        .select_from(bal)
        .where(balance_filter)
        .where(leaf_condition(bal))
    ).subquery("period_sub")
    query = (
        sa.select(
            period_sub.c.std.label("standard_account_code"),
            sa.func.coalesce(sa.func.sum(period_sub.c.dr), 0).label("total_debit"),
            sa.func.coalesce(sa.func.sum(period_sub.c.cr), 0).label("total_credit"),
        )
        .where(period_sub.c.std.isnot(None))
        .group_by(period_sub.c.std)
    )
    if account_codes:
        query = query.where(period_sub.c.std.in_(account_codes))
    return query


async def aggregate_period_movement(
    db: AsyncSession, project_id: UUID, year: int, account_codes: list[str] | None = None,
    *, strict: bool = False,
) -> dict[str, tuple[Decimal, Decimal]]:
    """``{标准科目码: (本期借方发生额, 本期贷方发生额)}``（当前生效数据集，叶子 + 最长前缀映射）。

    ``strict=True``（写入方事务内查询用）：active dataset 查询失败原样上抛，不退化为
    ``get_active_filter`` 默认 fail-open 的整事务 ``db.rollback()``（会把调用方已 flush 的写入静默撤销）。
    """
    from app.services.dataset_query import get_active_filter

    bal = TbBalance.__table__
    balance_filter = await get_active_filter(db, bal, project_id, year, strict=strict)
    rows = (await db.execute(period_movement_query(bal, balance_filter, account_codes))).fetchall()
    return {
        r.standard_account_code: (Decimal(str(r.total_debit)), Decimal(str(r.total_credit)))
        for r in rows
    }


# ---------------------------------------------------------------------------
# 试算平衡：closing_balance 两种存储约定的借 / 贷合计
# ---------------------------------------------------------------------------
# tb_balance 里同一字段有两种约定并存（实测都存在于 active 数据集）：
#   * v2 类别自然正数：余额存正数、方向另存在 closing_direction（和平物流等新导入）
#   * v1 借正贷负：closing_balance 自带正负号（和平药房等历史数据）
# 只按正负号判借贷会把 v2 数据的贷方全算进借方（贷方合计 = 0）→ 误报不平衡。
# 故同时算出两组合计，取实际平衡的那一组（同 leaf_aggregation.resolve_leaf_totals 的自校验思路）。

_BAL_CREDIT_TOLERANCE = Decimal("1")


def closing_debit_credit_query(bal, balance_filter, *, level_one_only: bool = True):
    """返回借 / 贷合计查询：``debit_stored/credit_stored``（按正负号）与 ``debit_dir/credit_dir``（按方向列）。"""
    signed_stored = bal.c.closing_balance
    signed_dir = sa.case(
        (bal.c.closing_direction == "credit", -bal.c.closing_balance),
        (bal.c.closing_direction == "debit", bal.c.closing_balance),
        else_=bal.c.closing_balance,
    )

    def _dr(expr):
        return sa.func.coalesce(
            sa.func.sum(sa.case((expr > 0, expr), else_=sa.literal(0))), 0,
        )

    def _cr(expr):
        return sa.func.coalesce(
            sa.func.sum(sa.case((expr < 0, -expr), else_=sa.literal(0))), 0,
        )

    stmt = sa.select(
        _dr(signed_stored).label("debit_stored"),
        _cr(signed_stored).label("credit_stored"),
        _dr(signed_dir).label("debit_dir"),
        _cr(signed_dir).label("credit_dir"),
    ).select_from(bal).where(balance_filter)
    if level_one_only:
        stmt = stmt.where(bal.c.level == 1)
    return stmt


def pick_debit_credit_totals(row, tolerance: Decimal = _BAL_CREDIT_TOLERANCE) -> tuple[Decimal, Decimal, str]:
    """从两组口径合计里取平衡的一组。

    返回 ``(debit_total, credit_total, convention)``，``convention`` ∈
    ``{"v2_directional", "v1_as_stored", "ambiguous"}``。
    两组都平衡时优先方向列口径（v2 是现行入库约定）。
    """
    d_stored = Decimal(str(getattr(row, "debit_stored", 0) or 0))
    c_stored = Decimal(str(getattr(row, "credit_stored", 0) or 0))
    d_dir = Decimal(str(getattr(row, "debit_dir", 0) or 0))
    c_dir = Decimal(str(getattr(row, "credit_dir", 0) or 0))

    if abs(d_dir - c_dir) <= tolerance:
        return d_dir, c_dir, "v2_directional"
    if abs(d_stored - c_stored) <= tolerance:
        return d_stored, c_stored, "v1_as_stored"
    # 都不平衡：取差额更小的一组（暴露真实差额，不掩盖问题）
    if abs(d_dir - c_dir) <= abs(d_stored - c_stored):
        return d_dir, c_dir, "v2_directional"
    return d_stored, c_stored, "v1_as_stored"
