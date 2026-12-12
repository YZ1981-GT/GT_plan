"""D2 应收账款审定表 D2-1 模型（前端 ``d2AdjudicationModel.readD2AdjudicationTotals`` 的移植，只读、不落库）。

审定表 D2-1 在前端是读时现算的（没有持久化的审定行）：分类行 = D2-2 明细按「信用风险组合方式」SUMIF（明细表有行时，
含真零；没有行时取审定表手工录入 ``D2-adj-{rowKey}-{period}-{part}``），期初未审 = 同分类期初审定、期初调整只取手工，
坏账准备 = D2-3 三区固定小计行，净值 = 原值合计 − 坏账准备合计。附注主表推送与公式管理来源记录都读这一份，
夹具 ``backend/tests/fixtures/d2_adjudication_parity.json`` 与前端逐值对拍（spec formula-hub-data-chain-closure §8.8）。
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from typing import Any

DETAIL_ITEM = "D2-detail-rows"
BD_KEYS: dict[str, str] = {
    "individual": "D2-bd-individual-rows", "aging": "D2-bd-aging-rows", "customerType": "D2-bd-customer-rows",
}
#: (rowKey, aggKey, 信用风险组合方式, 审定表行名)
CLASS_ROWS: tuple[tuple[str, str, str, str], ...] = (
    ("individual", "individual", "单项计提", "应收账款-单项计提"),
    ("aging", "aging", "账龄组合", "应收账款-账龄组合"),
    ("customer-type", "customerType", "客户类型组合", "应收账款-客户类型组合"),
)
TB_AMOUNT_ITEM = "D2-adj-tb-amount"
TOLERANCE = 0.005

#: JS ``parseFloat`` 认的前缀（去掉前导空白后）
_JS_FLOAT = re.compile(r"[+-]?(?:Infinity|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def _js_string(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join("" if v is None else _js_string(v) for v in value)
    if isinstance(value, dict):
        return "[object Object]"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def parse_num(value: Any) -> float:
    """前端 ``useD2FormulaEngine.parseNum``：空 → 0；数字原样（NaN → 0）；其余按 JS ``parseFloat``。"""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        return 0.0 if math.isnan(number) else number
    match = _JS_FLOAT.match(_js_string(value).lstrip(" \t\n\r\v\f\u00a0\u3000\ufeff\u2028\u2029"))
    if not match:
        return 0.0
    text = match.group(0)
    return float(text.replace("Infinity", "inf"))


def _truthy(value: Any) -> bool:
    """JS 真值：对象 / 数组恒真，``0`` / ``''`` / ``NaN`` / ``null`` 为假。"""
    if isinstance(value, (dict, list)):
        return True
    if isinstance(value, float) and math.isnan(value):
        return False
    return bool(value)


def _reject_constant(name: str) -> Any:
    raise ValueError(name)  # JS JSON.parse 不认 NaN / Infinity


def _array(raw: Any) -> list[dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw, parse_constant=_reject_constant)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    # 前端 ``r && typeof r === 'object'``：数组元素也算对象（按无字段处理）
    return [r if isinstance(r, dict) else {} for r in data if isinstance(r, (dict, list)) and _truthy(r)]


def _nullish(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if row.get(name) is not None:
            return row.get(name)
    return None


def detail_rows(raw: Any) -> list[dict[str, Any]]:
    """D2-2 明细行（``creditRiskClassification || AI``；金额兼容旧列名 S / Z / AA）。"""
    out = []
    for row in _array(raw):
        cls = next((row.get(k) for k in ("creditRiskClassification", "AI") if _truthy(row.get(k))), "")
        out.append({
            "rowId": row.get("rowId"), "cls": cls,
            "currentUnadjusted": parse_num(_nullish(row, "currentUnadjusted", "S")),
            "currentAje": parse_num(_nullish(row, "currentAje", "Z")),
            "currentRje": parse_num(_nullish(row, "currentRje", "AA")),
            "priorAudited": parse_num(row.get("priorAudited")),
            "currentAudited": parse_num(row.get("currentAudited")),
            "name": str(row.get("customerName") or ""),
        })
    return out


def _amounts(unadjusted: float, aje: float, rje: float) -> dict[str, float]:
    return {"unadjusted": unadjusted, "aje": aje, "rje": rje, "audited": unadjusted + aje + rje}


def _add(values: list[float]) -> float:
    total = 0.0
    for v in values:  # 与前端 reduce 同序逐项相加
        total += v
    return total


def totals(get: Callable[[str], Any]) -> dict[str, Any]:
    """``readD2AdjudicationTotals`` 的移植；``get(item_id)`` 取该条目的 remark。"""
    rows = detail_rows(get(DETAIL_ITEM))
    has_detail = bool(rows)

    def manual(row_key: str, period: str, part: str) -> float:
        return parse_num(get(f"D2-adj-{row_key}-{period}-{part}"))

    def summed(cls: str, field: str) -> float:
        return _add([r[field] or 0.0 for r in rows if isinstance(r["cls"], str) and r["cls"] == cls])

    classes = []
    for row_key, _agg, cls, label in CLASS_ROWS:
        def pick(field: str, period: str, part: str, _rk: str = row_key, _cls: str = cls) -> float:
            return summed(_cls, field) if has_detail else manual(_rk, period, part)

        classes.append({
            "rowKey": row_key, "label": label, "classification": cls,
            "prior": _amounts(pick("priorAudited", "prior", "unadjusted"), manual(row_key, "prior", "aje"),
                              manual(row_key, "prior", "rje")),
            "current": _amounts(pick("currentUnadjusted", "current", "unadjusted"), pick("currentAje", "current", "aje"),
                                pick("currentRje", "current", "rje")),
        })
    total = {p: _amounts(*(_add([c[p][k] for c in classes]) for k in ("unadjusted", "aje", "rje")))
             for p in ("prior", "current")}

    has_rows = False
    by_area: dict[str, dict[str, float]] = {}
    for key, item in BD_KEYS.items():
        fixed = next((r for r in _array(get(item)) if _truthy(r.get("isFixed"))), None)
        has_rows = has_rows or fixed is not None
        by_area[key] = {"prior": parse_num((fixed or {}).get("priorAudited")),
                        "current": parse_num((fixed or {}).get("currentAudited"))}
    provision_total = {p: _add([by_area[k][p] for k in ("individual", "aging", "customerType")])
                       for p in ("prior", "current")}
    known = {c[2] for c in CLASS_ROWS}
    loose = [r for r in rows if not (isinstance(r["cls"], str) and r["cls"] in known)]
    return {
        "hasDetail": has_detail,
        "classes": classes,
        "total": total,
        "provision": {**by_area, "total": provision_total, "hasRows": has_rows},
        "net": {p: total[p]["audited"] - provision_total[p] for p in ("prior", "current")},
        "unclassified": {
            "count": len(loose),
            "currentUnadjusted": _add([r["currentUnadjusted"] for r in loose]),
            "currentAudited": _add([r["currentAudited"] for r in loose]),
            "priorAudited": _add([r["priorAudited"] for r in loose]),
        },
    }


def totals_from_remarks(remarks: Mapping[str, Any]) -> dict[str, Any]:
    return totals(lambda item: remarks.get(item))


def gap_reason(model: Mapping[str, Any]) -> str | None:
    """审定表模型不完整的原因（附注主表推送改取试算表、公式管理来源点名）；完整返回 None。

    不完整 = 明细表没有行、有明细行没填「信用风险组合方式」（金额不进任何分类行），或 D2-3 没有坏账准备小计行。
    """
    if not model["hasDetail"]:
        return "D2-2 明细表还没有行"
    loose = model["unclassified"]
    if loose["count"] and (abs(loose["currentAudited"]) >= TOLERANCE or abs(loose["currentUnadjusted"]) >= TOLERANCE
                           or abs(loose["priorAudited"]) >= TOLERANCE):
        return (f"D2-2 明细表有 {loose['count']} 行未填「信用风险组合方式」"
                f"（期末审定合计 {loose['currentAudited']:,.2f}），未汇总进 D2-1 审定表")
    if not model["provision"]["hasRows"]:
        return "D2-3 坏账准备明细表还没有小计行"
    return None
