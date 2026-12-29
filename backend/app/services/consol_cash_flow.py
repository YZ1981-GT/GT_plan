"""合并现金流量表：个别数与内部现金流抵销（spec consol-five-feature-closure R3）。

现金流量表没有科目，不进 ``CalcBasis`` 的科目口径。两类行值随节点度量一起传给报表求值：

- 个别数：数据叶子单体项目 ``financial_report``（``cash_flow_statement``）本期数，按行次编码对应；
  单体与合并模板编码对不上时按行名对应，仍对不上的行不计入并记入 ``basis.cf_unmatched``；
- 抵销：已审批（含草稿预览口径时含草稿）``internal_cashflow`` 分录，按「借 − 贷」净额记到差额节点；
  求值时按行方向换算：流入行（被「…现金流入小计」引用）影响 = −净额，流出行影响 = +净额 ——
  生成器约定流入行记借、流出行记贷，所以两行都冲减该笔金额、分录借贷平衡。

这些值挂在 ``MeasureAmounts`` 的属性上，不作为科目键出现（科目平衡、附注取数、母公司汇总等按科目
遍历度量的消费方看不到它们）；只有 ``consol_report_values`` 对**无公式的现金流量表明细行**取用。
"""
from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

CF_REPORT_TYPE = "cash_flow_statement"
CF_ENTRY_TYPE = "internal_cashflow"
ZERO = Decimal("0")
_NAME_NOISE = re.compile(r"[\s△▲*＊:：、，,（）()]|^[一二三四五六七八九十]+、|其中")
DIRECTION_IN = "in"
DIRECTION_OUT = "out"


class MeasureAmounts(dict):
    """科目 → 金额（与原 dict 完全兼容）；另带现金流量表行值，不作为科目键出现。

    ``cash_flow``：已定号的行值（个别数）；``cash_flow_elim``：抵销分录「借 − 贷」净额，求值时按行方向换算。
    ``dict(x)`` 复制只复制科目键（按科目消费的地方本来就不需要现金流）。
    """

    __slots__ = ("cash_flow", "cash_flow_elim")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.cash_flow: dict[str, Decimal] = {}
        self.cash_flow_elim: dict[str, Decimal] = {}

    def add_cash_flow(self, other: "MeasureAmounts") -> None:
        for target, source in ((self.cash_flow, other.cash_flow), (self.cash_flow_elim, other.cash_flow_elim)):
            for code, amount in source.items():
                total = target.get(code, ZERO) + amount
                if total:
                    target[code] = total
                else:
                    target.pop(code, None)


def normalize_row_name(name: str | None) -> str:
    return _NAME_NOISE.sub("", str(name or "")).strip()


def cash_flow_directions(rows: Iterable[Any]) -> dict[str, str]:
    """现金流量表明细行的方向：被「…流入小计」公式引用 ⇒ 流入；被「…流出小计」引用 ⇒ 流出。

    不在任何小计里的行（期初余额、汇率影响、「其中」行、标题行）没有方向，内部现金流不能选它们。
    """
    from app.services.consol_report_values import analyze_formula

    out: dict[str, str] = {}
    for row in rows:
        if getattr(row, "report_type", CF_REPORT_TYPE) != CF_REPORT_TYPE:
            continue
        name = str(getattr(row, "row_name", "") or "")
        formula = str(getattr(row, "formula", "") or "").strip()
        if not formula:
            continue
        direction = DIRECTION_IN if "流入小计" in name else DIRECTION_OUT if "流出小计" in name else None
        if direction is None:
            continue
        for ref in analyze_formula(formula).row_refs:
            out.setdefault(ref, direction)
    return out


def cash_flow_items(rows: Iterable[Any]) -> list[dict[str, str]]:
    """可选的内部现金流项目（明细行 + 方向），按报表行序；前端下拉与后端生成器同一来源。"""
    rows = list(rows)
    directions = cash_flow_directions(rows)
    items = []
    for row in rows:
        if getattr(row, "report_type", None) != CF_REPORT_TYPE or (getattr(row, "formula", "") or "").strip():
            continue
        direction = directions.get(row.row_code)
        if direction is None:
            continue
        items.append({"row_code": row.row_code, "row_name": row.row_name, "direction": direction})
    return items


def cash_flow_row_value(code: str, values: Mapping[str, Decimal], directions: Mapping[str, str]) -> Decimal | None:
    """某现金流量表明细行在一组度量上的值；度量不带现金流 ⇒ None（按原逻辑记 0）。"""
    cash_flow = getattr(values, "cash_flow", None)
    elim = getattr(values, "cash_flow_elim", None)
    if not cash_flow and not elim:
        return None
    amount = (cash_flow or {}).get(code, ZERO)
    net_debit = (elim or {}).get(code, ZERO)
    if net_debit:
        amount += -net_debit if directions.get(code) == DIRECTION_IN else net_debit
    return amount


def cash_flow_elim_net(entries: Iterable[Any]) -> dict[str, Decimal]:
    """一组 ``internal_cashflow`` 分录记录的「借 − 贷」净额（按行次编码）。"""
    out: dict[str, Decimal] = {}
    for entry in entries:
        for line in entry.lines:
            total = out.get(line.account_code, ZERO) + line.debit - line.credit
            if total:
                out[line.account_code] = total
            else:
                out.pop(line.account_code, None)
    return out


async def attach_leaf_cash_flow(db: Any, project_id: UUID, bases: Iterable[Any], year: int) -> None:
    """给同一棵树的计算口径（含草稿预览那份）挂上数据叶子的现金流个别数；读一次、共用。"""
    bases = [b for b in bases if b is not None]
    if not bases:
        return
    from app.services.consol_calc_basis import data_leaves

    leaf, unmatched = await load_leaf_cash_flow(db, project_id, data_leaves(bases[0].tree), year)
    for basis in bases:
        basis.cf_leaf = leaf
        basis.cf_unmatched = list(unmatched)


async def load_leaf_cash_flow(
    db: Any, project_id: UUID, leaves: Iterable[Any], year: int,
) -> tuple[dict[str, dict[str, Decimal]], list[dict[str, str]]]:
    """数据叶子单体项目的现金流量表本期数 ⇒ ``({node_key: {行次: 金额}}, 对不上的行)``。

    读失败（如测试库没有报表表）只记日志返回空：现金流是附加口径，不能让科目口径的合并计算失败。
    """
    import sqlalchemy as sa

    from app.models.report_models import FinancialReport, FinancialReportType
    from app.services.consol_report_values import load_report_rows, resolve_consol_standard

    by_project: dict[UUID, str] = {}
    for leaf in leaves:
        pid = getattr(leaf, "project_id", None)
        if pid is not None and pid not in by_project:
            by_project[pid] = leaf.node_key
    if not by_project:
        return {}, []
    try:
        async with db.begin_nested():
            template = [
                r for r in await load_report_rows(db, await resolve_consol_standard(db, project_id), project_id)
                if r.report_type == CF_REPORT_TYPE and not (r.formula or "").strip()
            ]
            records = (await db.execute(
                sa.select(
                    FinancialReport.project_id, FinancialReport.row_code,
                    FinancialReport.row_name, FinancialReport.current_period_amount,
                ).where(
                    FinancialReport.project_id.in_(list(by_project)),
                    FinancialReport.year == year,
                    FinancialReport.report_type == FinancialReportType.cash_flow_statement,
                    FinancialReport.is_deleted == sa.false(),
                )
            )).all()
    except Exception as exc:  # noqa: BLE001 —— 附加口径，失败不阻断科目合并
        logger.warning("合并现金流个别数读取失败（按 0 计）：%s", exc)
        return {}, []
    codes = {r.row_code: normalize_row_name(r.row_name) for r in template}
    by_name: dict[str, str] = {}
    for code, name in codes.items():
        by_name.setdefault(name, code)
    out: dict[str, dict[str, Decimal]] = {}
    unmatched: list[dict[str, str]] = []
    for pid, code, name, amount in records:
        if amount is None or not Decimal(amount):
            continue
        normalized = normalize_row_name(name)
        target = code if code in codes and (not normalized or codes[code] == normalized) else by_name.get(normalized)
        if target is None:
            unmatched.append({"node_key": by_project[pid], "row_code": code, "row_name": name or ""})
            continue
        bucket = out.setdefault(by_project[pid], {})
        bucket[target] = bucket.get(target, ZERO) + Decimal(amount)
    return out, unmatched


__all__ = [
    "CF_ENTRY_TYPE",
    "CF_REPORT_TYPE",
    "DIRECTION_IN",
    "DIRECTION_OUT",
    "MeasureAmounts",
    "cash_flow_directions",
    "cash_flow_elim_net",
    "cash_flow_items",
    "cash_flow_row_value",
    "load_leaf_cash_flow",
    "normalize_row_name",
]
