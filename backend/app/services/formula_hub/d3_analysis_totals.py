"""D3-4 预收账款分析表「试算表总计」两格跟随四表（spec d3-d4-formula-hub-linkage 续）。

D3-4（一）借方 / （二）贷方发生额分析的「差异 = 试算表总计 − 分拆合计」读 ``D3-ana-tb-debit-total`` /
``D3-ana-tb-credit-total``；这两格原来没有任何写入方（恒 0 ⇒ 差异恒等于负的分拆合计）。统一刷新时按余额表
（``tb_balance`` active 数据集）预收账款科目的叶子借 / 贷方发生额写入，科目前缀与 D3-2「从余额表导入」同一解析
（报表映射优先）。两格不是人工录入格（页面只读），每次刷新按四表覆盖；四表里没有该科目则不写（不造 0）。
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from app.services.formula_push.js_compat import js_number_to_string

logger = logging.getLogger(__name__)

DEBIT_ITEM = "D3-ana-tb-debit-total"
CREDIT_ITEM = "D3-ana-tb-credit-total"
ITEMS = (DEBIT_ITEM, CREDIT_ITEM)


async def occurrence(db, project_id: uuid.UUID, year: int) -> dict[str, Any] | None:
    """``{debit, credit, prefixes, leaf_codes}``；四表没有该科目（或读失败）返回 None。"""
    from app.services.d_cycle_extraction.d_aux_import import resolve_d_cycle_gross_prefixes
    from app.services.formula_hub.detail_seed import side_session_call
    from app.services.four_table.leaf_aggregation import resolve_leaf_totals
    from app.services.four_table.tb_fetch import fetch_tb_balance_all

    async def read(session):
        prefixes, _row, _src = await resolve_d_cycle_gross_prefixes(session, str(project_id), "D3")
        rows = await fetch_tb_balance_all(SimpleNamespace(db=session, project_id=project_id, year=year), label="D3-4")
        return prefixes, rows

    try:
        prefixes, rows = await side_session_call(db, read)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D3-4 读取余额表发生额失败: %s", exc)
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


def writes(remarks: Mapping[str, Any], occ: Mapping[str, Any] | None) -> dict[str, str]:
    """与当前值不同的格 ``{item: remark}``。"""
    if occ is None:
        return {}
    out: dict[str, str] = {}
    for item, field in ((DEBIT_ITEM, "debit"), (CREDIT_ITEM, "credit")):
        new = js_number_to_string(float(occ[field]))
        if str(remarks.get(item) or "") != new:
            out[item] = new
    return out


def records(wp_id: Any, occ: Mapping[str, Any] | None) -> list:
    from app.services.formula_hub.d2_value_sources import _atom, _key

    if occ is None:
        return []
    codes = "、".join(occ["leaf_codes"][:10]) + ("等" if len(occ["leaf_codes"]) > 10 else "")
    out = []
    for item, field, label in ((DEBIT_ITEM, "debit", "借方"), (CREDIT_ITEM, "credit", "贷方")):
        out.append((_key(wp_id, item, "total", "amount"), occ[field],
                    [_atom("FOUR_TABLE", f"余额表 {'/'.join(occ['prefixes'])} 叶子科目（{codes}）本期{label}发生额之和",
                           occ[field], f"tb_balance:{'/'.join(occ['prefixes'])}")],
                    f"D3-4 分析表 · {label}发生额 · 试算表总计", f"余额表叶子科目本期{label}发生额之和"))
    return out
