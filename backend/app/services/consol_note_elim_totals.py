"""合并附注子树汇总：差额户只在合计 / 小计有数时，差额并入本级合计并标「待分配到明细」。

spec consol-note-d1-refresh-integrity R6.5（design「差额户合计落位」第 2～4 条）。

差额户公式常只在合计行（五-42-1「合  计」= REPORT('BS-050')），或表的明细按账龄、票种、性质列示而分录无从拆分。
汇总合计按构成用本表明细重算，差额户合计里没有明细对应的部分原来按 R6.3 报「没有可安放的明细」、节点标未完整，
上级随之不汇总。:func:`place_elim_totals` 在 ``child_unplaced`` 之后调用：

- 直接下级是差额户的「来源合计没有可安放的明细」逐格并入本级同一合计格；
- 下级汇总户已并入的差额记在它的服务端旁注 ``_subtree_elim_unallocated``（骨架行号、列、金额、差额户），上级按骨架行号
  映到本级，同格同金额（按分）才认，对不上的照旧报未放置；下级最后写入方不是子树汇总时不认；
- 小计变了而外层合计没有单独差额的，按构成顺序把变动带到外层合计；手工 / 锁定格不改值，只把保留项的计算值加上差额；
  合计改过后按本表重算比例列；
- 认出的条目从 ``unplaced`` 去掉（节点不再因此未完整），写 ``_source_trace.issues``（``elim_unallocated``）、格说明、
  普通载荷可见的 ``_elim_unallocated_hint``，登记到本次重新汇总回报 ``elim_unallocated``。

构成这一列全空时合计本来就取各下级合计之和（R6.5 兜底，含差额户），该格不在判定范围内，不会重复计入。浮动行只放明细、
合计行都在骨架里，旁注按骨架行号记，与浮动区位置无关。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

__all__ = ["HINT_KEY", "ISSUE_CODE", "MARKER_KEY", "ElimPlacement", "elim_unallocated", "place_elim_totals"]

#: ``_source_trace.issues`` 提示码（``mark_incomplete`` 标未完成时保留）
ISSUE_CODE = "elim_unallocated"
#: 服务端旁注（``_subtree_`` 前缀：普通读写载荷不带，保存时按库里的还原）；上级据此认出下级合计里已并入的差额
MARKER_KEY = "_subtree_elim_unallocated"
#: 普通载荷可见的提示文字（附注页来源标签旁显示「合计含未分配差额」）
HINT_KEY = "_elim_unallocated_hint"
_ZERO = Decimal(0)
_CENT = Decimal("0.01")
_TAIL = "请在差额户表把差额补录到明细行后重新汇总"


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


@dataclass
class ElimPlacement:
    """一次 ``_aggregate`` 的并入结果；``deltas`` 为空表示本节点没有可并入的差额。"""

    rows: list[Any] = field(default_factory=list)
    children: dict[str, Any] = field(default_factory=dict)
    #: 直接认出的格 → {amount, sources, refs}（refs：整格都是该下级合计的下级节点，穿透挂来源）
    found: dict[tuple[int, int], dict[str, Any]] = field(default_factory=dict)
    #: 每格最终变动（直接认出 + 带到外层合计），含手工 / 锁定格（值未改、计算值已加）
    deltas: dict[tuple[int, int], Decimal] = field(default_factory=dict)
    sources: dict[tuple[int, int], list[str]] = field(default_factory=dict)
    protected: set[tuple[int, int]] = field(default_factory=set)
    issues: list[dict[str, Any]] = field(default_factory=list)

    def annotate(self, trace: dict[str, Any]) -> None:
        """``snapshot`` 之后：对应格写待分配金额与说明；整格都是下级合计的格挂该下级来源（可继续穿透到分录）。"""
        from app.services.consol_note_table_totals import fmt_amount
        from app.services.consol_note_trace_snapshot import child_links

        cells = {(item.get("row"), item.get("col")): item for item in trace.get("cells") or []}
        for key, amount in sorted(self.deltas.items()):
            item = cells.get(key)
            if item is None or _cents(amount) == 0:
                continue
            who = "、".join(f"「{s}」" for s in self.sources.get(key) or [])
            if key in self.found:
                note = f"含差额户{who}的差额 {_money(amount)}，没有对应明细，待分配到明细"
            else:
                note = f"含下方小计中差额户{who}待分配到明细的差额 {_money(amount)}"
            if key in self.protected:
                note += "（手工 / 锁定格，值未改，计算值已含该差额）"
            item["elim_unallocated"] = fmt_amount(amount)
            item["reason"] = "；".join(text for text in (item.get("reason"), note) if text)
            refs = (self.found.get(key) or {}).get("refs") or []
            if refs:
                links = child_links([(child, self.children[child.node_key]) for child in refs], self.rows)
                item.setdefault("children", []).extend((links.get(key) or {}).get("children") or [])


def place_elim_totals(run: Any, sid: str, node: Any, children: dict[str, Any], unplaced: list[dict[str, Any]],
                      built: Any, record: Any, data: dict[str, Any], skeleton: list[tuple[str, str | None]],
                      region: list[dict[str, Any]], start: int, table: dict | None) -> ElimPlacement:
    """把可认定为差额的「来源合计没有可安放的明细」并入本级合计（就地改 ``built.rows`` / ``built.kept`` / ``unplaced`` /
    ``data``），返回 :class:`ElimPlacement`。须在 ``remap_protected`` 之后调用（保护格已是新行号）。"""
    from app.services.consol_group_tree import KIND_ELIM
    from app.services.consol_note_reaggregate_result import _label
    from app.services.consol_note_unplaced_totals import ISSUE_CODE as UNPLACED
    from app.services.consol_note_unplaced_totals import _final_index, _message

    to_final = _final_index(built.kept_index, start, len(region), len(skeleton))
    kids = {child.node_key: child for child in node.children}
    placement = ElimPlacement(rows=built.rows, children=children)
    remaining: list[dict[str, Any]] = []
    for entry in unplaced:
        child = kids.get(entry.get("node_key"))
        if entry.get("code") != UNPLACED or child is None:
            remaining.append(entry)
            continue
        marks = None if child.kind == KIND_ELIM else _child_marks(children.get(child.node_key), skeleton, to_final)
        left = []
        for cell in entry.get("cells") or []:
            key, difference = (cell["row"], cell["col"]), Decimal(str(cell["difference"]))
            if marks is None:
                sources = [_label(child)]
            elif key in marks and _cents(marks[key]["amount"]) == _cents(difference):
                sources = marks[key]["sources"] or [_label(child)]
            else:
                left.append(cell)
                continue
            item = placement.found.setdefault(key, {"amount": _ZERO, "sources": [], "refs": []})
            item["amount"] += difference
            item["sources"] += [s for s in sources if s not in item["sources"]]
            if Decimal(str(cell["placed"])) == 0:
                item["refs"].append(child)
        if left:
            remaining.append({**entry, "cells": left,
                              "label": "、".join(dict.fromkeys(c["source_label"] for c in left)),
                              "reason": _message("下级", _label(child), left)})
    unplaced[:] = remaining
    if placement.found:
        _apply(placement, built, record, data, skeleton, region, start, table)
    _finish(run, sid, node, placement, built, data, skeleton, to_final, table)
    return placement


def elim_unallocated(run: Any) -> list[dict[str, Any]]:
    """本次重新汇总各节点合计里待分配到明细的差额（重新汇总回报），所选节点排在前面、其余按章节顺序。"""
    order = {sid: i for i, sid in enumerate(getattr(run, "section_ids", None) or [])}
    selected = getattr(getattr(run, "node", None), "node_key", None)
    items = list(getattr(run, "elim_placements", {}).values())
    return sorted(items, key=lambda s: (s["node_key"] != selected, order.get(s["section_id"], len(order)),
                                        s["section_id"], s["node_key"]))


# ─── 内部 ────────────────────────────────────────────────────────────────────


def _child_marks(record: Any, skeleton: list[tuple[str, str | None]], to_final: Any) -> dict[tuple[int, int], dict]:
    """下级汇总户旁注 → {本级 (行, 列): {amount, sources}}；行名对不上骨架、坏条目跳过（宁缺勿认）。"""
    from app.services.consol_note_row_identity import note_row_key

    data = record.data if record is not None and isinstance(getattr(record, "data", None), dict) else {}
    if data.get("_last_write_source") != "subtree_aggregate":
        return {}   # 别的写入方（明细映射拉数 / 按公式填入）覆盖过：旧旁注不再描述这些行
    marks: dict[tuple[int, int], dict] = {}
    for item in data.get(MARKER_KEY) or []:
        try:
            i, col, amount = int(item["skeleton_row"]), int(item["col"]), Decimal(str(item["amount"]))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if not 0 <= i < len(skeleton) or note_row_key(skeleton[i][0]) != note_row_key(str(item.get("label") or "")):
            continue
        row = to_final(i)
        if row is not None:
            marks[(row, col)] = {"amount": amount, "sources": [str(s) for s in item.get("sources") or []]}
    return marks


def _final_shape(built: Any, skeleton: list[tuple[str, str | None]], region: list[dict[str, Any]],
                 start: int) -> list[dict[str, str]] | None:
    """写入行的（行名, 行类型），与 ``build_scoped_rows`` 拼浮动区的方式相同；对不齐返回 None（不重算）。"""
    at = next((i for i, final in built.kept_index.items() if final == start), len(skeleton)) if region else len(skeleton)
    combined = [*skeleton[:at], *((str(item["cells"][0]), "data") for item in region), *skeleton[at:]]
    shaped: list[dict[str, str] | None] = [None] * len(built.rows)
    for i, row in built.kept_index.items():
        if 0 <= i < len(combined) and 0 <= row < len(shaped):
            name, row_type = combined[i]
            shaped[row] = {"label": name, "row_type": row_type or "data"}
    return shaped if all(item is not None for item in shaped) else None  # type: ignore[return-value]


def _apply(placement: ElimPlacement, built: Any, record: Any, data: dict[str, Any],
           skeleton: list[tuple[str, str | None]], region: list[dict[str, Any]], start: int,
           table: dict | None) -> None:
    from app.services.consol_note_protection import protected_cells
    from app.services.consol_note_table_totals import _derive_ratios, fmt_amount, to_decimal
    from app.services.note_total_terms import total_order

    rows, plans = built.rows, built.total_plans
    guard = protected_cells(record, data)   # remap_protected 之后：新行号
    kept = {(item["row"], item["col"]): item for item in built.kept}

    def shift(key: tuple[int, int], amount: Decimal, sources: list[str]) -> None:
        r, c = key
        if key in guard:
            placement.protected.add(key)
            item = kept.get(key)
            if item is not None:
                item["computed_value"] = fmt_amount((to_decimal(item.get("computed_value")) or _ZERO) + amount)
        else:
            rows[r][c] = fmt_amount((to_decimal(rows[r][c]) or _ZERO) + amount)
        placement.deltas[key] = placement.deltas.get(key, _ZERO) + amount
        known = placement.sources.setdefault(key, [])
        known += [s for s in sources if s not in known]

    for key, item in placement.found.items():
        if _cents(item["amount"]) != 0:
            shift(key, item["amount"], item["sources"])
    shaped = _final_shape(built, skeleton, region, start)
    if shaped is None:
        return
    columns = sorted({c for _r, c in placement.deltas})
    for total in total_order(shaped, plans):
        for c in columns:
            if (total, c) in placement.found:
                continue   # 直接认出的差额按明细全展开算，已含下方小计的部分
            moved = sum((placement.deltas.get((term, c), _ZERO) * sign for term, sign in plans[total]), _ZERO)
            if moved:
                shift((total, c), moved, [s for term, _sign in plans[total]
                                          for s in placement.sources.get((term, c)) or []])
    if (table or {}).get("headers") and any(key not in guard for key in placement.deltas):
        _derive_ratios(table, shaped, rows, guard, [])


def _finish(run: Any, sid: str, node: Any, placement: ElimPlacement, built: Any, data: dict[str, Any],
            skeleton: list[tuple[str, str | None]], to_final: Any, table: dict | None) -> None:
    """旁注、普通载荷提示、``_source_trace`` 提示与回报登记；没有并入时清掉上一次的旁注与提示。"""
    from app.services.consol_note_reaggregate_result import _label
    from app.services.consol_note_table_totals import fmt_amount

    live = {key: amount for key, amount in placement.deltas.items() if _cents(amount) != 0}
    inverse = {final: i for i in range(len(skeleton)) if (final := to_final(i)) is not None}
    markers = [{"skeleton_row": inverse[r], "label": skeleton[inverse[r]][0], "col": c, "amount": fmt_amount(amount),
                "sources": placement.sources.get((r, c)) or []}
               for (r, c), amount in sorted(live.items()) if r in inverse]
    direct = [key for key in sorted(live) if key in placement.found]
    if not direct:   # 没有并入（或正负抵消为零）：清掉上一次的旁注与提示
        data.pop(MARKER_KEY, None)
        data.pop(HINT_KEY, None)
        return
    data[MARKER_KEY] = markers
    headers = (table or {}).get("headers") or []
    rows = built.rows

    def column(c: int) -> str:
        text = re.sub(r"\s+", "", str(headers[c].get("name") if isinstance(headers[c], dict) else headers[c])) \
            if c < len(headers) else ""
        return text or f"第 {c + 1} 列"

    cells = [{"row": r, "col": c, "row_label": re.sub(r"\s+", "", str(rows[r][0] if rows[r] else "")),
              "column": column(c), "amount": fmt_amount(live[(r, c)]), "sources": placement.sources.get((r, c)) or [],
              "protected": (r, c) in placement.protected} for r, c in direct]
    parts = []
    for cell in cells:
        who = "、".join(f"「{s}」" for s in cell["sources"])
        money = _money(Decimal(cell["amount"]))
        if cell["protected"]:
            parts.append(f"「{cell['row_label']}」「{cell['column']}」列是手工 / 锁定格，值未改，计算值已含差额户{who}的差额 {money}")
        else:
            parts.append(f"「{cell['row_label']}」「{cell['column']}」列已计入差额户{who}的差额 {money}（没有对应明细）")
    reason = "差额待分配到明细：" + "；".join(parts) + f"；{_TAIL}"
    data[HINT_KEY] = reason
    placement.issues.append({"code": ISSUE_CODE, "reason": reason, "node_key": node.node_key})
    registry = getattr(run, "elim_placements", None)
    if registry is None:
        registry = run.elim_placements = {}
    registry[(sid, node.node_key)] = {"section_id": sid, "node_key": node.node_key, "label": _label(node),
                                      "cells": cells, "text": f"{sid}「{_label(node)}」{reason}"}
