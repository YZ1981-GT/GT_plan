"""资产负债表合计行识别与配平判定（单一口径）：按「合计标记 + 规范化行名精确匹配」认行。

不按行次子串认行：国企模板 BS-001~BS-099 都含 ``BS-0``，合并配平原先把资产总计认成 BS-099（负债和所有者权益总计），
负债合计认成 BS-155（备忘行，0）。也不按行名子串：「流动资产合计」「非流动资产合计」都含「资产合计」。

report_config 现查（2026-12-22，四套标准模板 soe / listed × standalone / consolidated）：
资产总计 BS-039、负债合计 BS-070、负债和所有者权益总计 BS-099 四套相同；所有者权益合计合并模板是 BS-091、
单体模板是 BS-089（行次不同、行名相同）；上市模板行名带「股东（或所有者）」。另有 ``row_number >= 900`` 的别名行
（行名相同、公式 ``ROW('BS-xxx')`` 指向正表行），合计标记都是否 ⇒ 只认合计标记为是的行，别名行自然排除。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.report_template_binding import normalize_row_label

ASSETS = "assets"
LIABILITIES = "liabilities"
EQUITY = "equity"
LIABILITIES_AND_EQUITY = "liabilities_and_equity"

TOTAL_LABELS: dict[str, str] = {
    ASSETS: "资产总计",
    LIABILITIES: "负债合计",
    EQUITY: "所有者权益合计",
    LIABILITIES_AND_EQUITY: "负债和所有者权益总计",
}

#: 规范化后（``normalize_row_label``：NFKC 全角括号转半角、去空白与 *△▲# 标记）的合计行名
TOTAL_ROW_NAMES: dict[str, frozenset[str]] = {
    ASSETS: frozenset({"资产总计", "资产合计"}),
    LIABILITIES: frozenset({"负债合计"}),
    EQUITY: frozenset({"所有者权益合计", "股东(或所有者)权益合计", "所有者权益(或股东权益)合计", "股东权益合计"}),
    LIABILITIES_AND_EQUITY: frozenset({
        "负债和所有者权益总计", "负债和股东(或所有者)权益总计", "负债和所有者权益(或股东权益)总计", "负债和股东权益总计",
        "负债和所有者权益合计", "负债和股东权益合计", "负债及所有者权益总计", "负债及所有者权益合计",
    }),
}

BALANCED = "balanced"
UNBALANCED = "unbalanced"
UNKNOWN = "unknown"


def _field(row: Any, name: str) -> Any:
    return row.get(name) if isinstance(row, dict) else getattr(row, name, None)


def _amount(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def total_kind(row_name: Any, is_total_row: Any) -> str | None:
    """合计行的种类（资产总计 / 负债合计 / 所有者权益合计 / 负债和所有者权益总计）；不是这四种 ⇒ ``None``。"""
    if not is_total_row:
        return None
    key, _markers = normalize_row_label(row_name)
    for kind, names in TOTAL_ROW_NAMES.items():
        if key in names:
            return kind
    return None


def is_assets_total_row(row: Any) -> bool:
    return total_kind(_field(row, "row_name"), _field(row, "is_total_row")) == ASSETS


def is_assets_total_label(row_name: Any) -> bool:
    """只看行名（调用方已按合计行过滤，或行数据不带合计标记）：是不是「资产总计」，「流动资产合计」不算。"""
    return total_kind(row_name, True) == ASSETS


def pick_amount(rows: Iterable[Any], row_name_key: str, amount_field: str = "current_period_amount") -> Decimal | None:
    """按规范化行名取行次最小那一行的金额（少数股东权益 / 商誉这类展示项；别名行行次在 900 以后）。"""
    hits = sorted(((str(_field(r, "row_code") or ""), _amount(_field(r, amount_field))) for r in rows
                   if normalize_row_label(_field(r, "row_name"))[0] == row_name_key), key=lambda hit: hit[0])
    return hits[0][1] if hits else None


@dataclass(frozen=True)
class BsBalance:
    """配平判定：``status`` 为 balanced / unbalanced / unknown；``liabilities_and_equity`` 是实际拿来比的右侧
    （有总计行用总计行，没有时 = 负债合计 + 所有者权益合计）。``unknown`` 时不得当成平。"""

    status: str
    assets: Decimal | None = None
    liabilities: Decimal | None = None
    equity: Decimal | None = None
    liabilities_and_equity: Decimal | None = None
    difference: Decimal | None = None
    issues: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_balanced(self) -> bool:
        return self.status == BALANCED


def _fmt(value: Decimal) -> str:
    return f"{value:,.2f}"


def judge_bs_balance(
    rows: Iterable[Any], within: Callable[[Decimal], bool], *, amount_field: str = "current_period_amount",
) -> BsBalance:
    """资产总计 vs 负债和所有者权益总计；``within(差额)`` 为真算平（各调用方沿用自己的容差口径）。

    缺必需合计行、同种合计行有多行且金额不同、金额为空、两侧都为 0（报表未生成或被清零）⇒ ``unknown``；
    负债合计 + 所有者权益合计与总计行不一致 ⇒ ``unbalanced``（报表自身不自洽，不能算平）。
    """
    found: dict[str, list[tuple[str, Decimal | None]]] = {kind: [] for kind in TOTAL_ROW_NAMES}
    for row in rows:
        kind = total_kind(_field(row, "row_name"), _field(row, "is_total_row"))
        if kind is not None:
            found[kind].append((str(_field(row, "row_code") or ""), _amount(_field(row, amount_field))))
    values: dict[str, Decimal | None] = {}
    issues: list[str] = []
    for kind, hits in found.items():
        amounts = {amount for _code, amount in hits}
        if len(amounts) > 1:
            codes = "、".join(sorted(code for code, _amount_ in hits))
            issues.append(f"「{TOTAL_LABELS[kind]}」有 {len(hits)} 行合计行且金额不同（{codes}），无法确定取哪一行")
        elif hits and None in amounts:
            issues.append(f"「{TOTAL_LABELS[kind]}」没有取到数")
        values[kind] = next(iter(amounts)) if len(amounts) == 1 else None
    assets, liab, equity, total = (values[ASSETS], values[LIABILITIES], values[EQUITY],
                                   values[LIABILITIES_AND_EQUITY])
    # 没有总计行才用「负债合计 + 所有者权益合计」代替；总计行在但有歧义 / 没取到数 ⇒ 不代替（按未知处理）
    total_missing = not found[LIABILITIES_AND_EQUITY]
    if total is not None:
        right = total
    elif total_missing and liab is not None and equity is not None:
        right = liab + equity
    else:
        right = None
    base = {"assets": assets, "liabilities": liab, "equity": equity, "liabilities_and_equity": right}
    if not found[ASSETS]:
        issues.append("缺少「资产总计」合计行")
    if total_missing and not (found[LIABILITIES] and found[EQUITY]):
        issues.append("缺少「负债和所有者权益总计」合计行（也没有「负债合计」与「所有者权益合计」可代替）")
    if assets is None or right is None:
        return BsBalance(UNKNOWN, **base, issues=tuple(issues + ["无法判断资产负债表是否平衡"]))
    difference = assets - right
    if assets == 0 and within(right):
        return BsBalance(UNKNOWN, **base, difference=difference, issues=tuple(
            issues + ["资产总计为 0、负债和所有者权益总计也约为 0：报表未生成或已被清零，无法判断是否平衡"]))
    if assets == 0:
        issues.append("资产总计为 0，请先生成报表")
    consistent = True
    if total is not None and liab is not None and equity is not None and not within(liab + equity - total):
        consistent = False
        issues.append(f"负债合计 {_fmt(liab)} + 所有者权益合计 {_fmt(equity)} 与负债和所有者权益总计 {_fmt(total)} "
                      f"不一致，差 {_fmt(liab + equity - total)}")
    balanced = assets != 0 and within(difference)  # 资产总计为 0 一律不算平
    if not balanced:
        issues.append(f"资产负债表不平衡：资产总计 {_fmt(assets)}，负债和所有者权益总计 {_fmt(right)}，差额 {_fmt(difference)}")
    return BsBalance(BALANCED if balanced and consistent else UNBALANCED, **base, difference=difference,
                     issues=tuple(issues))
