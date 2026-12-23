"""合并附注汇总的未计入来源：企业完整性 + 来源合计没有可安放的明细（spec consol-note-d1-refresh-integrity R6.2 / R6.3）。

合计 / 小计行按合计构成（``note_total_terms``）用本表明细重算；构成这一列全空时才用来源同一行之和（R6.5，
``consol_note_table_totals.build_note_rows``）。混合来源下，有的来源只报合计、有的来源合计与自己的明细不符，来源合计里
没有明细对应的那部分进不了合计，修复前也不提示（2026-12-23 真实集团五-5-1：宜宾临港店只报「合 计」959,122.72；
医疗器械「合 计」期初 979,524,432.79，账龄行期初却是 0）。合计数照旧按构成重算，这里只按现有「未放置」口径报出：

- ``unplaced_totals``：两条路径共用的判定。逐个按构成重算（构成这一列不全空）的合计 / 小计格、逐个来源，比较
  「来源记在该格的金额」与「来源记在构成各行的金额按构成符号之和」（构成里的小计按同一规则逐层展开，兜底 / 判不准的
  行取来源记在该行的金额），按分不等即报出；来源在该格没记数、构成整列为空走兜底的列都不报；
- 明细汇总（``apply_detail_refresh``）：来源 = 企业（D-FIX 重复认领剔除之后的贡献），``entity_unplaced`` 并入
  ``incomplete_entities``，章节按现有逻辑标待更新；
- 子树汇总（``_aggregate``）：来源 = 直接下级（按汇总同一行身份对齐已保存行），``child_unplaced`` 并入 ``unplaced``，
  节点按「存在未放置行」标未完整，上级随之处理。

``detail_completeness`` 是明细汇总原有的企业完整性判定（结构变化、读不到来源、未绑定的数据叶子），从
``consol_note_detail_apply_service`` 原样搬来（该文件行数到顶）。
"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from typing import Any, Callable

__all__ = ["ISSUE_CODE", "child_unplaced", "detail_completeness", "entity_unplaced", "unplaced_issues",
           "unplaced_reason", "unplaced_totals"]

#: 来源合计没有可安放的明细（与「整行对不上模板」的 ``unplaced`` 同一处理，代码分开便于筛选）
ISSUE_CODE = "unplaced_total"
_ZERO = Decimal(0)
_CENT = Decimal("0.01")


def unplaced_totals(rows: list[Any], plans: dict[int, list[tuple[int, int]]], columns: list[int],
                    contributions: dict[Any, dict[tuple[int, int], Decimal]]) -> list[dict[str, Any]]:
    """``rows`` 本次写入的行，``plans`` 合计构成（``BuiltRows.total_plans``），``columns`` 判定的金额列，
    ``contributions`` {来源: {(行, 列): 金额}}（都是写入行号）。返回 [{source, row, col, amount, placed, difference}]。"""
    from app.services.consol_note_table_totals import to_decimal
    from app.services.note_total_terms import sum_terms

    def final(r: int, c: int) -> Decimal | None:
        cells = rows[r] if 0 <= r < len(rows) and isinstance(rows[r], (list, tuple)) else ()
        return to_decimal(cells[c]) if c < len(cells) else None

    computed = {(i, c) for i in plans for c in columns if sum_terms(plans[i], lambda r, c=c: final(r, c)) is not None}

    def share(cells: dict[tuple[int, int], Decimal], r: int, c: int, seen: frozenset[int] = frozenset()) -> Decimal:
        """来源在 (r, c) 最终值里的份额：按构成重算的格 = 构成各行份额按符号相加；其余格 = 来源记在该格的数。"""
        if (r, c) not in computed or r in seen:
            return cells.get((r, c), _ZERO)
        return sum((share(cells, t, c, seen | {r}) * sign for t, sign in plans[r]), _ZERO)

    found: list[dict[str, Any]] = []
    for source, cells in contributions.items():
        for i, c in sorted(computed):
            amount = cells.get((i, c))
            if amount is None:
                continue
            placed = share(cells, i, c)
            difference = amount - placed
            if difference.quantize(_CENT, rounding=ROUND_HALF_UP) != 0:
                found.append({"source": source, "row": i, "col": c, "amount": amount, "placed": placed,
                              "difference": difference})
    return found


def entity_unplaced(built: Any, table: dict | None, template_rows: list[dict], provenance: list[dict],
                    region: list[dict], start: int, name_of: Callable[[Any], str]) -> list[dict[str, Any]]:
    """明细汇总：按企业贡献（``_detail_provenance``、浮动区 ``_agg_provenance``）判定，每家企业一条 incomplete_entities。"""
    to_final = _final_index(built.kept_index, start, len(region), len(template_rows))
    targets = {str(row.get("target_row_id")): to_final(i) for i, row in enumerate(template_rows)}
    contributions: dict[Any, dict[tuple[int, int], Decimal]] = {}
    labels: dict[tuple[Any, int], list[str]] = {}
    for entity in provenance:
        cells = contributions.setdefault(entity["entity_node_key"], {})
        for item in entity.get("contributions") or []:
            r = targets.get(str(item.get("target_row_id")))
            if r is None:
                continue
            labels.setdefault((entity["entity_node_key"], r), []).append(str(item.get("source_label") or ""))
            for col, raw in (item.get("amounts") or {}).items():
                _add(cells, r, int(col), raw)
    for r, item in enumerate(region, start):
        prov = item.get("_agg_provenance") or {}
        for member in prov.get("merged_from") or [prov]:
            if member.get("entity") is None:
                continue
            for col, raw in (member.get("amounts") or {}).items():
                _add(contributions.setdefault(member["entity"], {}), r, int(col), raw)
    found = unplaced_totals(built.rows, built.total_plans, _columns(table, built.rows), contributions)
    return _entries(found, built.rows, table, "企业", name_of, labels)


def child_unplaced(node: Any, records: dict[str, Any], provenance: list[dict], skeleton: list[tuple[str, str | None]],
                   index: dict[tuple[str, int], int], amount_cols: set[int] | None, built: Any, region: list[dict],
                   start: int, table: dict | None) -> list[dict[str, Any]]:
    """子树汇总：直接下级已保存行按汇总同一行身份（``accumulate_child_rows``）对齐，浮动区按 ``_child_refs``。"""
    from app.services.consol_group_tree import KIND_ELIM
    from app.services.consol_note_confirmed_agg import split_floating_region
    from app.services.consol_note_reaggregate_result import _label
    from app.services.consol_note_reaggregate_rows import accumulate_child_rows
    from app.services.consol_note_table_totals import to_decimal

    to_final = _final_index(built.kept_index, start, len(region), len(skeleton))
    included = {entry["node_key"] for entry in provenance if entry.get("included")}
    contributions: dict[Any, dict[tuple[int, int], Decimal]] = {}
    names: dict[Any, str] = {}
    for child in node.children:
        if child.node_key not in included:
            continue
        record = records[child.node_key]
        rows = record.data["rows"]
        if child.kind != KIND_ELIM:
            rows, _region = split_floating_region(record.data)
        own: dict[int, dict[int, Decimal]] = {}
        accumulate_child_rows(rows, index, skeleton, own, [], child, amount_cols)
        cells = contributions.setdefault(child.node_key, {})
        names[child.node_key] = _label(child)
        for i, values in own.items():
            r = to_final(i)
            if r is None:
                continue
            for c, value in values.items():
                _add(cells, r, c, value)
    for r, item in enumerate(region, start):
        prov = item.get("_agg_provenance") or {}
        seen: set[tuple[Any, Any, Any]] = set()
        for member in prov.get("merged_from") or [prov]:
            for ref in member.get("_child_refs") or ():
                identity = (ref.get("node_key"), ref.get("row"), ref.get("col"))
                if identity not in seen and to_decimal(ref.get("value")) is not None:
                    seen.add(identity)
                    _add(contributions.setdefault(ref.get("node_key"), {}), r, int(ref["col"]), ref["value"])
    found = unplaced_totals(built.rows, built.total_plans, _columns(table, built.rows), contributions)
    return _entries(found, built.rows, table, "下级", lambda key: names.get(key, ""), {})


def unplaced_issues(unplaced: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """子树汇总的穿透问题：整行对不上模板沿用原提示；来源合计没有可安放的明细逐个下级给中文提示。"""
    plain = any(item.get("code") != ISSUE_CODE for item in unplaced)
    return ([{"code": "unplaced", "reason": "来源明细未能落入当前模板"}] if plain else []) + [
        {"code": ISSUE_CODE, "reason": item["reason"], "node_key": item["node_key"]}
        for item in unplaced if item.get("code") == ISSUE_CODE]


def unplaced_reason(items: Any, plain: str | None = "存在未放置行，需复核") -> str | None:
    """节点未完整的原因（重新汇总写进待更新提示）：有来源合计没有可安放的明细时给出前 3 条中文提示；
    另有其他未放置项时前面加 ``plain``（明细汇总的企业缺失等不在此列，传 ``plain=None``）。"""
    items = list(items or ())
    texts = [item["reason"] for item in items if item.get("code") == ISSUE_CODE]
    head = [plain] if plain and len(texts) < len(items) else []
    more = [f"另有 {len(texts) - 3} 个来源的合计未计入"] if len(texts) > 3 else []
    return "；".join(head + texts[:3] + more) or None


def detail_completeness(entity_bindings: list[Any], stale: list[Any], confirmed: list[Any], applied_entities: list[str],
                        scope_leaves: list[Any] | None, sources: dict[Any, Any],
                        _rows_of: Callable[[Any], list[Any]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """明细汇总的 (未绑定企业, 未完整企业)；原样搬自 ``apply_detail_refresh``。"""
    # 本节点范围内读到了来源、却还没确认映射的企业（合并数会缺它们）
    bound_keys = {b.entity_node_key for b in entity_bindings if b.status in ("confirmed", "stale", "excluded")}
    unbound_entities = [
        {"node_key": leaf.node_key, "company_name": getattr(leaf, "company_name", "") or ""}
        for leaf in (scope_leaves or [])
        if leaf.node_key not in bound_keys and leaf.project_id is not None and _rows_of(leaf.project_id)
    ]
    # 完整性按“实际计入”判，不按“有 binding”判。stale binding、读不出来源，以及未绑定但
    # 来源 missing/stale/unreadable/no_source 的数据叶子都会让本次结果保持待更新；本期明确
    # not_applicable 或用户显式 excluded 才可安全按零贡献处理。
    incomplete_by_key: dict[str, dict[str, str]] = {
        b.entity_node_key: {
            "node_key": b.entity_node_key,
            "reason": "来源结构已变化，需重新确认映射",
        }
        for b in stale
    }
    applied_keys = set(applied_entities)
    for binding_item in confirmed:
        if binding_item.entity_node_key in applied_keys:
            continue
        source = sources.get(binding_item.entity_project_id)
        incomplete_by_key[binding_item.entity_node_key] = {
            "node_key": binding_item.entity_node_key,
            "reason": (getattr(source, "reason", None) if source is not None else None) or "未读到可用来源",
        }
    for leaf in scope_leaves or []:
        if leaf.project_id is None or leaf.node_key in bound_keys:
            continue
        source = sources.get(leaf.project_id)
        status = getattr(source, "status_code", "missing") if source is not None else "missing"
        if status == "not_applicable":
            continue
        incomplete_by_key[leaf.node_key] = {
            "node_key": leaf.node_key,
            "reason": (getattr(source, "reason", None) if source is not None else None) or "来源未生成或不可读",
        }
    incomplete_entities = list(incomplete_by_key.values())
    return unbound_entities, incomplete_entities


# ─── 内部辅助 ────────────────────────────────────────────────────────────────


def _final_index(kept_index: dict[int, int], start: int, size: int, length: int) -> Callable[[int], int | None]:
    """``build_scoped_rows`` 前的行号（明细模板行 / 汇总骨架行）→ 写入行号；浮动区插在 ``start`` 对应的骨架行之前
    （与 ``consol_note_trace_snapshot.detail_snapshot`` 同一换算）。不写的占位行没有写入行号。"""
    at = next((i for i, final in kept_index.items() if final == start), length) if size else length
    return lambda i: kept_index.get(i if i < at else i + size)


def _add(cells: dict[tuple[int, int], Decimal], row: int, col: int, raw: Any) -> None:
    from app.services.consol_note_table_totals import to_decimal

    value = to_decimal(raw)
    if value is not None:
        cells[(row, col)] = cells.get((row, col), _ZERO) + value


def _columns(table: dict | None, rows: list[Any]) -> list[int]:
    """与 ``build_note_rows`` 重算合计的列相同：有表头只取金额列（比例 / 说明列不判），没有表头取全部列。"""
    from app.services.consol_note_table_totals import _amount_cols

    width = max((len(row) for row in rows if isinstance(row, (list, tuple))), default=0)
    return _amount_cols(table if (table or {}).get("headers") else None, width)


def _entries(found: list[dict[str, Any]], rows: list[Any], table: dict | None, who: str,
             name_of: Callable[[Any], str], labels: dict[tuple[Any, int], list[str]]) -> list[dict[str, Any]]:
    """判定结果按来源归并：{node_key, code, label, reason, cells: [{row, row_label, source_label, col, column, amount,
    placed, difference}]}。"""
    from app.services.consol_note_table_totals import fmt_amount

    headers = (table or {}).get("headers") or []
    entries: dict[Any, dict[str, Any]] = {}
    for item in found:
        entry = entries.setdefault(item["source"], {"node_key": item["source"], "code": ISSUE_CODE, "cells": []})
        row_label = re.sub(r"\s+", "", str(rows[item["row"]][0] if rows[item["row"]] else ""))
        column = re.sub(r"\s+", "", str(headers[item["col"]])) if item["col"] < len(headers) else ""
        entry["cells"].append({
            "row": item["row"], "row_label": row_label,
            "source_label": "、".join(dict.fromkeys(labels.get((item["source"], item["row"])) or [row_label])),
            "col": item["col"], "column": column or f"第 {item['col'] + 1} 列",
            "amount": fmt_amount(item["amount"]), "placed": fmt_amount(item["placed"]),
            "difference": fmt_amount(item["difference"]),
        })
    for entry in entries.values():
        entry["label"] = "、".join(dict.fromkeys(cell["source_label"] for cell in entry["cells"]))
        entry["reason"] = _message(who, name_of(entry["node_key"]) or str(entry["node_key"]), entry["cells"])
    return list(entries.values())


def _message(who: str, name: str, cells: list[dict[str, Any]]) -> str:
    """「企业「宜宾临港店」的「合 计」「期末数/账面余额」列 959,122.72 没有可安放的明细，未计入合计；请补充明细或复核来源」。"""
    def money(text: str) -> str:
        return f"{Decimal(text):,.2f}"

    parts: list[str] = []
    for (_row, label, target), group in groupby(cells, key=lambda c: (c["row"], c["source_label"], c["row_label"])):
        group = list(group)
        bare = [c for c in group if Decimal(c["placed"]) == 0]
        if bare:
            parts.append(f"「{label}」" + "、".join(f"「{c['column']}」列 {money(c['amount'])}" for c in bare)
                         + f" 没有可安放的明细，未计入{target}")
        parts += [f"「{label}」「{c['column']}」列 {money(c['amount'])} 与可安放的明细之和 {money(c['placed'])} "
                  f"相差 {money(c['difference'])}，差额未计入{target}" for c in group if Decimal(c["placed"]) != 0]
    return f"{who}「{name}」的" + "；".join(parts) + "；请补充明细或复核来源"
