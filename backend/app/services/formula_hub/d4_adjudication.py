"""D4 营业收入审定表 D4-1 派生行口径（前端 ``d4AdjudicationModel.readD4DetailAggregates`` 的移植，只读、不落库）。

主营 = D4-2 按 ``product`` 归并（本期未审 = Σ 月份 N、审计调整 = O、上期未审 = Q、上期调整 = R），其他业务 = D4-3 按
``item`` 归并。夹具 ``backend/tests/fixtures/d4_adjudication_parity.json`` 前后端逐值对拍（spec d3-d4-formula-hub-linkage §4.1）。
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

MAIN_ITEM = "D4-2-rows"
OTHER_ITEM = "D4-3-rows"
UNNAMED = "未命名"
TOLERANCE = 0.005
_FIELDS = ("currentUnadjusted", "currentAje", "priorUnadjusted", "priorAje")


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def array(raw: Any) -> list[dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw, parse_constant=_reject_constant)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _sum(values) -> float:
    total = 0.0
    for v in values:  # 与前端 reduce 同序逐项相加
        total += v
    return total


def main_amounts(r: Mapping[str, Any]) -> dict[str, float]:
    months = r.get("months")
    return {"currentUnadjusted": _sum(parse_num(v) for v in months) if isinstance(months, list) else 0.0,
            "currentAje": parse_num(r.get("auditAdjustment")), "priorUnadjusted": parse_num(r.get("priorUnadjusted")),
            "priorAje": parse_num(r.get("priorAdjustment"))}


def other_amounts(r: Mapping[str, Any]) -> dict[str, float]:
    return {"currentUnadjusted": parse_num(r.get("currentUnadjusted")), "currentAje": parse_num(r.get("currentAdjustment")),
            "priorUnadjusted": parse_num(r.get("priorUnadjusted")), "priorAje": parse_num(r.get("priorAdjustment"))}


def row_name(r: Mapping[str, Any], field: str) -> str:
    raw = r.get(field)
    return raw if isinstance(raw, str) and raw else UNNAMED


def _group(rows: list[dict[str, Any]], field: str, amounts: Callable) -> tuple[list[dict[str, Any]], int]:
    by_name: dict[str, dict[str, Any]] = {}
    unnamed = 0
    for r in rows:
        name = row_name(r, field)
        if name == UNNAMED:
            unnamed += 1
        g = by_name.setdefault(name, {"label": name, "rows": 0, **dict.fromkeys(_FIELDS, 0.0)})
        a = amounts(r)
        for f in _FIELDS:
            g[f] += a[f]
        g["rows"] += 1
    # 前端对象字段顺序：label、rows、四个金额
    return [{"label": g["label"], "rows": g["rows"], **{f: g[f] for f in _FIELDS}} for g in by_name.values()], unnamed


def _total(groups: list[dict[str, Any]]) -> dict[str, float]:
    t = {f: _sum(g[f] for g in groups) for f in _FIELDS}
    return {**t, "currentAudited": t["currentUnadjusted"] + t["currentAje"],
            "priorAudited": t["priorUnadjusted"] + t["priorAje"]}


def aggregates(get: Callable[[str], Any]) -> dict[str, Any]:
    """``readD4DetailAggregates``。"""
    main_rows, other_rows = array(get(MAIN_ITEM)), array(get(OTHER_ITEM))
    main, main_unnamed = _group(main_rows, "product", main_amounts)
    other, other_unnamed = _group(other_rows, "item", other_amounts)
    return {"main": main, "other": other, "total": {"main": _total(main), "other": _total(other)},
            "hasDetail": bool(main_rows or other_rows), "unnamed": {"main": main_unnamed, "other": other_unnamed}}


def aggregates_from_remarks(remarks: Mapping[str, Any]) -> dict[str, Any]:
    return aggregates(lambda item: remarks.get(item))


def gap_reason(model: Mapping[str, Any], section: str) -> str | None:
    """某区（main / other）明细不完整的原因：没有行、或有行没填产品 / 项目；完整返回 None。"""
    rows = model[section]
    sheet = "D4-2 主营业务收入明细" if section == "main" else "D4-3 其他业务收入明细"
    if not rows:
        return f"{sheet}还没有行"
    if model["unnamed"][section]:
        return f"{sheet}有 {model['unnamed'][section]} 行没填{'产品' if section == 'main' else '项目'}"
    return None
