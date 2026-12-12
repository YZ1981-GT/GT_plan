"""附注刷新：模板把一格的公式撤掉了 ⇒ 清空本绑定当初自动写进去的值（``DisclosureEngine.refill_sections`` 伴生模块）。

原则（用户 2026-12-10）：数据都靠公式刷新，公式变了才改数据。绑定从「取试算表余额」改为手工（无预填）也是公式变动，
原先刷新遇到没有公式的格一律保留原值（R5：不拿空值覆盖推送 / 公式 / 人工写入的值），八、81「公允价值变动」列按期末
余额写进去的错值因此刷新不掉。这里只认得出「确实是本绑定写的」才清，其余照 R5 保留。
"""
from __future__ import annotations

from typing import Any


def binding_retired_cell(
    section: str, label: str, col_idx: int, cell_modes: dict, cell_binding: Any, cell_meta: dict,
    values: list, td: dict, table_index: int, row_idx: int, table: Any,
) -> bool:
    """这一格的现值是本绑定自动写的、模板现在把公式撤掉了 ⇒ True。

    全部成立才清：绑定还在（读不到绑定文件 / 整行缺失不算撤掉，避免读取故障清空整章）、格子显式记为 auto（用户改过会标
    manual / locked）、``_cell_meta`` 的 ``binding_id`` 正是「章节.行名.列语义」、当前表头认出的列语义仍是元数据里那一种
    （浮动列：编辑器插列 / 移列只挪 ``values`` 与表头，按列下标存的元数据不跟着挪 ⇒ 对不上宁可不清）、附注公式没写过这一格。
    """
    if not isinstance(cell_binding, dict) or values[col_idx] is None:
        return False
    if (cell_modes or {}).get(str(col_idx)) != "auto":
        return False
    meta = cell_meta.get(str(col_idx))
    if not isinstance(meta, dict) or meta.get("unbound") or not meta.get("semantic"):
        return False
    if meta.get("binding_id") != f"{section}.{label}.{meta['semantic']}":
        return False
    headers = table.get("headers") if isinstance(table, dict) else None
    if not isinstance(headers, list) or col_idx + 1 >= len(headers):
        return False
    from app.services.note_column_semantics import NoteColumnSemantics

    if NoteColumnSemantics.identify(headers[col_idx + 1]) != meta["semantic"]:
        return False
    prov = (td.get("_formula_provenance") or {}).get(f"note:{section}!t{table_index}:{row_idx}:{col_idx}")
    return not (isinstance(prov, dict) and prov.get("applied_attempt"))


def retire_cell(row: dict, col_idx: int, cell_modes: dict, cell_meta: dict) -> Any:
    """清空这一格并记为没有绑定（之后按 R5 不再覆盖）；返回原值。"""
    values = row["values"]
    old = values[col_idx]
    values[col_idx] = None
    cell_modes.pop(str(col_idx), None)
    row["_cell_modes"] = cell_modes
    cell_meta[str(col_idx)] = {**cell_meta[str(col_idx)], "binding_id": None, "unbound": True}
    row["_cell_meta"] = cell_meta
    return old


def zero_retired_totals(rows: list, retired_cols: set[int], table_index: int, push_held: Any) -> None:
    """合计行的预设公式保留：回填遇到「构成全空」不写、旧合计会留着 ⇒ 撤掉公式的列，同列有数的合计格先置 0（推送写定的
    不动），回填再按剩下的明细重算；原本空白的合计仍空白（不给空表补一排 0）。"""
    for r_i, r in enumerate(rows):
        if not (isinstance(r, dict) and r.get("is_total") and isinstance(r.get("values"), list)):
            continue
        for c_i in retired_cols:
            if c_i < len(r["values"]) and r["values"][c_i] is not None and (table_index, r_i, c_i) not in (push_held or {}):
                r["values"][c_i] = 0.0
