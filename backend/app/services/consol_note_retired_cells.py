"""合并附注「按公式填入」时清掉已撤销公式留下的旧值（spec consol-note-d1-refresh-integrity 任务 14 真实集团发现）。

``seed_note_formulas`` 在规则不再产出某格（如 BS-005 改为净额后，应收票据主表合计的种子从「账面余额」列移到
「账面价值」列）时物理删除种子，但 ``fill_rows`` 只写现有公式格，旧公式写下的值留在原格，整条记录仍标为公式来源，
上一次的公式值快照也被覆盖 ⇒ 旧时点、旧数据的数字看起来像本次公式结果（重庆医药集团 五-4-1 合计·账面余额
46,475,508.76 含两家已没有试算表的子企业，合并试算 1121 只有 20,209,198.18）。

判定：上一次公式值快照里有、本次公式集合里没有、当前值仍等于快照值、不是保护格 ⇒ 恢复为模板该格内容
（模板没有该格则留空）。当前值与快照不同说明有人或别的写入方改过，不动。纯函数，不读库。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any


def retired_cells(previous_snapshot: Any, cells: Sequence[Mapping[str, Any]]) -> dict[tuple[int, int], Any]:
    """上一次公式值快照中、本次已没有公式的格 ⇒ ``{(模板行, 列): 快照值}``（快照值为空的不算）。"""
    from app.services.consol_note_formula_service import _snapshot_cells

    live = {(int(c["row_index"]), int(c["col_index"])) for c in cells}
    return {key: value for key, value in _snapshot_cells(previous_snapshot).items()
            if key not in live and value is not None}


def _template_cell(template_rows: Sequence[Any], r: int, c: int, width: int) -> str:
    from app.services.consol_note_formula_service import _row_to_list

    if not 0 <= r < len(template_rows):
        return ""
    row = _row_to_list(template_rows[r], width)
    return row[c] if c < len(row) else ""


def clear_retired(
    out: list[list[str]], template_rows: Sequence[Any], retired: Mapping[tuple[int, int], Any],
    protected: set[tuple[int, int]], locate: Callable[[list[list[str]], Sequence[Any], int], tuple[int | None, str | None]],
) -> list[dict[str, Any]]:
    """就地把 ``out``（定长 list 行）里已撤销公式的旧值恢复为模板内容；返回清理清单。"""
    cleared: list[dict[str, Any]] = []
    for (r, c), old in sorted(retired.items()):
        target, _why = locate(out, template_rows, r)
        if target is None or (target, c) in protected or c >= len(out[target]):
            continue
        if str(out[target][c]) != str(old):
            continue
        out[target][c] = _template_cell(template_rows, r, c, len(out[target]))
        cleared.append({"row_index": r, "col_index": c, "target_row": target, "previous": str(old)})
    return cleared


__all__ = ["clear_retired", "retired_cells"]
