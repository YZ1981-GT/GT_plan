"""合并附注明细映射：来源合计 / 小计与它包含的行映射进同一目标行（spec consol-note-d1-refresh-integrity R4.3 / R6.2）。

来源表里合计 / 小计行包含哪些行，按 ``note_total_terms.total_terms``（单体附注、前端、合并汇总共用的合计构成）逐层展开；
构成判不准的，按它上方的行算（合计算到上一个合计为止，小计算到上一个合计 / 小计为止）。同一家企业把合计 / 小计和它
包含的行映射进同一目标行，金额就重复了（2026-12-22 真实集团：五-5-9「合 计」+ 明细 = 2 倍核销额；五-5-1「小 计」+「合 计」）：

- 确认时 ``confirm_mapping`` 用 ``covered_rows`` 拦下，报出企业、来源表、行与目标行；
- 汇总时 ``drop_overlaps``（已确认的旧规则）：某一金额列里它包含的行有非零数，这一列不再计入该合计 / 小计行，按明细计入；
  剔除的金额与原因写进贡献记录（``excluded_amounts`` / ``excluded_reason``）并回报穿透问题。

只有合计、没有明细的来源（各企业合计之和，R6.5）和映射到不同目标行的合计（模板合计按本表明细重算时只作兜底）不受影响。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.services.note_total_terms import row_kind, total_terms

__all__ = ["OVERLAP_ISSUE_CODE", "covered_rows", "drop_overlaps"]

OVERLAP_ISSUE_CODE = "source_total_overlap"
_AGGREGATE = ("total", "subtotal")


def _shape(rows: list[Any]) -> list[dict[str, str]]:
    """来源行 → 合计构成判定用的行（行类型与 apply 同一判定 ``_row_type``：声明的合计 / 小计 / 标题，其余按行名）。"""
    from app.services.consol_note_detail_source_service import _first_cell, _row_type

    return [{"label": _first_cell(row), "row_type": _row_type(row)} for row in rows]


def covered_rows(rows: list[Any]) -> dict[int, frozenset[int]]:
    """合计 / 小计行下标 → 它包含的行下标（含其中的小计，逐层展开）。"""
    shaped = _shape(rows)
    kinds = [row_kind(r) for r in shaped]
    plans, _reasons = total_terms(shaped)
    direct: dict[int, set[int]] = {}
    for i, kind in enumerate(kinds):
        if kind not in _AGGREGATE:
            continue
        if i in plans:
            direct[i] = {r for r, _sign in plans[i]}
            continue
        stop = ("total",) if kind == "total" else _AGGREGATE
        above: set[int] = set()
        for j in range(i - 1, -1, -1):
            if kinds[j] in stop:
                break
            if kinds[j] != "skip":
                above.add(j)
        direct[i] = above

    def expand(i: int, path: frozenset[int]) -> set[int]:
        out: set[int] = set()
        for j in direct.get(i, ()):
            if j not in path:
                out.add(j)
                out |= expand(j, path | {j})
        return out

    return {i: frozenset(expand(i, frozenset({i}))) for i in direct}


def _nonzero(raw: Any) -> bool:
    try:
        return Decimal(str(raw)) != 0
    except Exception:  # noqa: BLE001 —— 记录里只有 Decimal 的字符串；读不成数按没有数
        return False


def drop_overlaps(
    source_rows: list[Any], contributions: list[dict[str, Any]], target_amounts: dict[int, dict[int, Decimal]],
    target_index: dict[str, int], entity_node_key: str,
) -> list[dict[str, Any]]:
    """一家企业的贡献里，合计 / 小计与它包含的行进了同一目标行 ⇒ 剔除重复的列（就地改 ``contributions`` 与
    ``target_amounts``），返回穿透问题 ``[{code, reason, …}]``。判定只看本企业、本目标行内的贡献。"""
    covers = covered_rows(source_rows)
    if not covers:
        return []
    by_target: dict[str, list[dict[str, Any]]] = {}
    for item in contributions:
        by_target.setdefault(str(item.get("target_row_id") or ""), []).append(item)
    issues: list[dict[str, Any]] = []
    for target, items in by_target.items():
        original = {item["source_index"]: dict(item.get("amounts") or {}) for item in items}
        for item in items:
            peers = [j for j in covers.get(item["source_index"], ()) if j in original]
            if not peers:
                continue
            dropped = {col: raw for col, raw in original[item["source_index"]].items()
                       if any(_nonzero(original[j].get(col)) for j in peers)}
            if not dropped:
                continue
            labels = "、".join(f"「{next(i['source_label'] for i in items if i['source_index'] == j)}」" for j in sorted(peers))
            reason = (f"「{item['source_label']}」包含同时映射到「{item.get('target_name') or target}」的{labels}，"
                      f"按{labels}计入，不再重复计入「{item['source_label']}」")
            bucket = target_amounts.get(target_index.get(target, -1), {})
            for col, raw in dropped.items():
                item["amounts"].pop(col, None)
                if int(col) in bucket:
                    bucket[int(col)] -= Decimal(str(raw))
            item["excluded_amounts"], item["excluded_reason"] = dropped, reason
            issues.append({"code": OVERLAP_ISSUE_CODE, "reason": reason, "entity_node_key": entity_node_key,
                           "source_label": item["source_label"], "target_row_id": target, "amounts": dropped})
    return issues
