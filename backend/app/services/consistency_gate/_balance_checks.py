"""一致性门控 — 平衡类检查的取数与口径（伴生模块，spec real-project-eval-defect-closure R2~R4）。

``_impl.py`` 只调这里的函数；分支 ID 字面量仍留在 ``_impl.py``（AST 双射守卫只扫它）。

- :func:`pick_bs_totals`：报表平衡取资产总计 / 负债和所有者权益总计两行。原先按名称子串匹配，
  「非流动资产合计」也含「资产合计」且后匹配覆盖、「负债和所有者权益总计」不含「合计」⇒ 恒 0，
  8 个真实项目全部误报（2026-12-22 实测）。
- :func:`tb_category_sums`：试算平衡的五类合计。叶子口径与报表取数同一规则（``tb_leaf_codes.select_leaves``，
  下级全为 0 时取本级）；方向与所属类别相反的科目（累计折旧、坏账准备、未确认融资费用等）按减项计，方向判定与
  试算表生成同一函数（``direction_resolver.resolve_direction_with_project_override``）。
- :func:`cfs_main_compiled`：现金流量表主表是否已编制（任一行次非零）。
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: 各准则模板现扫一致：BS-039 = 资产总计、BS-099 = 负债和所有者权益总计（is_total_row）
BS_ASSET_TOTAL_CODES: tuple[str, ...] = ("BS-039",)
BS_LIAB_EQUITY_TOTAL_CODES: tuple[str, ...] = ("BS-099",)
_ASSET_TOTAL_NAMES = frozenset({"资产总计", "资产合计"})

CFS_NOT_COMPILED_REASON = "现金流量表主表尚未编制（全部行次为 0），在现金流量表工作底稿编制并生成主表后再核对"

#: 五类科目的正常余额方向
NATURAL_DIRECTION: dict[str, str] = {
    "asset": "debit", "expense": "debit", "liability": "credit", "equity": "credit", "revenue": "credit",
}


def _is_liab_equity_total(name: str) -> bool:
    return name.startswith(("负债和", "负债及")) and "权益" in name and name.endswith(("总计", "合计"))


def pick_bs_totals(rows: Sequence[Any]) -> tuple[Any | None, Any | None]:
    """(资产总计行, 负债和所有者权益总计行)：先按行次，模板没有该行次再按准确名称；找不到为 None。"""
    ordered = sorted(rows, key=lambda r: (r.row_code or ""))
    by_code: dict[str, Any] = {}
    for row in ordered:
        by_code.setdefault((row.row_code or "").strip(), row)

    def pick(codes: tuple[str, ...], match) -> Any | None:
        for code in codes:
            if code in by_code:
                return by_code[code]
        return next((r for r in ordered if match((r.row_name or "").strip())), None)

    return pick(BS_ASSET_TOTAL_CODES, lambda n: n in _ASSET_TOTAL_NAMES), pick(BS_LIAB_EQUITY_TOTAL_CODES,
                                                                                _is_liab_equity_total)


def _dec(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return value if isinstance(value, Decimal) else Decimal(str(value))


async def _project_directions(db: AsyncSession, project_id: UUID) -> dict[str, tuple[Any, str | None]]:
    """项目标准科目表：科目码 → (direction, 名称)。同码多行取名称最短的一行（与试算表生成同口径）。"""
    from app.models.audit_platform_models import AccountChart, AccountSource

    rows = (await db.execute(
        sa.select(AccountChart.account_code, AccountChart.account_name, AccountChart.direction).where(
            AccountChart.project_id == project_id,
            AccountChart.source == AccountSource.standard,
            AccountChart.is_deleted == sa.false(),
        )
    )).all()
    out: dict[str, tuple[Any, str | None]] = {}
    for code, name, direction in rows:
        prev = out.get(code)
        if prev is None or len(name or "") < len(prev[1] or ""):
            out[code] = (direction, name)
    return out


async def tb_category_sums(
    db: AsyncSession, project_id: UUID, rows: Iterable[tuple[Any, Any, Any, Any]],
) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
    """``rows`` = (科目码, 类别, 审定数, 科目名)。返回 (原样合计, 方向化合计)，键为五类。

    原样合计用于识别口径（借正贷负 / 正数口径）；方向化合计把方向与类别相反的科目取负，用于正数口径算差额。
    """
    from app.services.ledger_import.direction_resolver import resolve_direction_with_project_override
    from app.services.tb_leaf_codes import select_leaves

    by_cat: dict[str, list[tuple[str, Decimal, str]]] = {}
    for row in rows:
        code, cat, amt, *rest = row  # 科目名可缺（旧调用方 / 测试替身只给三列）
        name = rest[0] if rest else ""
        key = str(getattr(cat, "value", cat) or "")
        if key in NATURAL_DIRECTION:
            by_cat.setdefault(key, []).append((str(code or ""), _dec(amt), str(name or "")))
    directions = await _project_directions(db, project_id)
    raw: dict[str, Decimal] = {}
    natural: dict[str, Decimal] = {}
    for cat, items in by_cat.items():
        leaves = select_leaves(items, lambda r: r[0], lambda r: r[1]).rows
        raw[cat] = sum((a for _c, a, _n in leaves), Decimal("0"))
        total = Decimal("0")
        for code, amount, name in leaves:
            project_direction, std_name = directions.get(code, (None, None))
            direction = resolve_direction_with_project_override(code, name, project_direction, standard_name=std_name)
            total += amount if direction == NATURAL_DIRECTION[cat] else -amount
        natural[cat] = total
    return raw, natural


async def cfs_main_compiled(db: AsyncSession, project_id: UUID, year: int) -> bool:
    """现金流量表主表是否已编制：任一行次本期金额非零。主表全 0 / 空 ⇒ 尚未编制。"""
    from app.models.report_models import FinancialReport, FinancialReportType

    hit = (await db.execute(
        sa.select(FinancialReport.id).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.report_type == FinancialReportType.cash_flow_statement,
            FinancialReport.is_deleted == sa.false(),
            FinancialReport.current_period_amount.is_not(None),
            FinancialReport.current_period_amount != 0,
        ).limit(1)
    )).first()
    return hit is not None
