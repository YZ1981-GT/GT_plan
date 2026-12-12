"""D3-4 / D7-4 分析表「试算表总计」两格跟随四表（spec d3-d4-formula-hub-linkage 续、d5-d6-d7-formula-hub-linkage §3）。

分析表（一）借方 / （二）贷方发生额分析的「差异 = 试算表总计 − 分拆合计」读两格试算表借 / 贷合计（D3：
``D3-ana-tb-debit-total`` / ``D3-ana-tb-credit-total``；D7：``D7-4-debit-total`` / ``D7-4-credit-total``）；这些格原来
没有统一写入方（D3 恒 0；D7 只有「从序时账导入」写，而那个按钮调的路由不存在）。统一刷新时按余额表（``tb_balance``
active 数据集）该科目叶子借 / 贷方发生额写入，科目前缀与明细「从余额表导入」同一解析（报表映射优先）。两格不是人工
录入格（页面只读），每次刷新按四表覆盖；四表里没有该科目则不写（不造 0）。
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from app.services.formula_push.js_compat import js_number_to_string

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnalysisTotals:
    wp_code: str
    debit_item: str
    credit_item: str
    label: str

    @property
    def items(self) -> tuple[str, str]:
        return (self.debit_item, self.credit_item)


D3 = AnalysisTotals("D3", "D3-ana-tb-debit-total", "D3-ana-tb-credit-total", "D3-4")
D7 = AnalysisTotals("D7", "D7-4-debit-total", "D7-4-credit-total", "D7-4")
DEBIT_ITEM, CREDIT_ITEM = D3.debit_item, D3.credit_item
ITEMS = D3.items


async def occurrence(db, project_id: uuid.UUID, year: int, spec: AnalysisTotals = D3) -> dict[str, Any] | None:
    """``{debit, credit, prefixes, leaf_codes}``；四表没有该科目（或读失败）返回 None。"""
    from app.services.d_cycle_extraction.d_aux_import import resolve_d_cycle_gross_prefixes
    from app.services.formula_hub.detail_seed import side_session_call
    from app.services.four_table.leaf_aggregation import resolve_leaf_totals
    from app.services.four_table.tb_fetch import fetch_tb_balance_all

    async def read(session):
        prefixes, _row, _src = await resolve_d_cycle_gross_prefixes(session, str(project_id), spec.wp_code)
        rows = await fetch_tb_balance_all(SimpleNamespace(db=session, project_id=project_id, year=year), label=spec.label)
        return prefixes, rows

    try:
        prefixes, rows = await side_session_call(db, read)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s 读取余额表发生额失败: %s", spec.label, exc)
        return None
    debit = credit = 0.0
    leaves: list[str] = []
    for prefix in prefixes:
        totals = resolve_leaf_totals(rows, prefix)
        if totals.leaf_codes:
            debit += totals.debit
            credit += totals.credit
            leaves.extend(totals.leaf_codes)
    if not leaves:
        return None
    return {"debit": round(debit, 2), "credit": round(credit, 2), "prefixes": list(prefixes), "leaf_codes": leaves}


def writes(remarks: Mapping[str, Any], occ: Mapping[str, Any] | None, spec: AnalysisTotals = D3) -> dict[str, str]:
    """与当前值不同的格 ``{item: remark}``。"""
    if occ is None:
        return {}
    out: dict[str, str] = {}
    for item, field in ((spec.debit_item, "debit"), (spec.credit_item, "credit")):
        new = js_number_to_string(float(occ[field]))
        if str(remarks.get(item) or "") != new:
            out[item] = new
    return out


def records(wp_id: Any, occ: Mapping[str, Any] | None, spec: AnalysisTotals = D3) -> list:
    from app.services.formula_hub.d2_value_sources import _atom, _key

    if occ is None:
        return []
    codes = "、".join(occ["leaf_codes"][:10]) + ("等" if len(occ["leaf_codes"]) > 10 else "")
    out = []
    for item, field, label in ((spec.debit_item, "debit", "借方"), (spec.credit_item, "credit", "贷方")):
        out.append((_key(wp_id, item, "total", "amount"), occ[field],
                    [_atom("FOUR_TABLE", f"余额表 {'/'.join(occ['prefixes'])} 叶子科目（{codes}）本期{label}发生额之和",
                           occ[field], f"tb_balance:{'/'.join(occ['prefixes'])}")],
                    f"{spec.label} 分析表 · {label}发生额 · 试算表总计", f"余额表叶子科目本期{label}发生额之和"))
    return out
