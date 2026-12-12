"""D3 预收账款审定表 D3-1 模型（前端 ``d3AdjudicationModel.readD3AdjudicationModel`` 的移植，只读、不落库）。

口径见前端文件头与 spec d3-d4-formula-hub-linkage §3.1：按性质 = D3-2 SUMIF(E / F / G / Q / R / S)（明细有行时），
按账龄 = Σ 审定账龄；期末未审保留逐格四态。夹具 ``backend/tests/fixtures/d3_adjudication_parity.json`` 前后端逐值对拍。
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.services.formula_push.js_compat import js_number, parse_num

DETAIL_ITEM = "D3-det-rows"
TB_ANCHOR = "D3-adj-trial-balance-amount"
TOLERANCE = 0.005
#: (rowKey, 款项性质) —— 前端 ``D3_NATURE_CATEGORIES``，顺序即模板 R8→R11
NATURE_ROWS: tuple[tuple[str, str], ...] = (
    ("fixed-asset-sales", "预收销售固定资产款"),
    ("land-use-right", "预收销售土地使用权款"),
    ("contract-invalid", "合同不成立时已收取的对价"),
    ("other", "其他"),
)
LEGACY_AGING_ROWKEY = {"within1": "within-1-year", "y1to2": "1-to-2-years", "y2to3": "2-to-3-years",
                       "over3": "over-3-years"}


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def _array(raw: Any) -> list[dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw, parse_constant=_reject_constant)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []  # JS：{} 也是对象


def _box(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def detail_rows(raw: Any) -> list[dict[str, Any]]:
    """``readD3DetailRows``。"""
    out = []
    for r in _array(raw):
        nature = r.get("nature")
        out.append({
            "nature": nature if isinstance(nature, str) else "",
            "E": parse_num(r.get("priorUnadjusted")), "F": parse_num(r.get("priorAdjustment")),
            "G": parse_num(r.get("priorReclass")), "H": parse_num(r.get("priorAudited")),
            "Q": parse_num(r.get("endUnadjusted")), "R": parse_num(r.get("endAje")),
            "S": parse_num(r.get("endRje")), "T": parse_num(r.get("endAudited")),
            "agingPrior": _box(r.get("agingPrior")), "agingAudited": _box(r.get("agingAudited")),
            "name": str(r.get("customerName") or ""), "rowId": r.get("rowId"),
        })
    return out


def cell_id(section: str, row_key: str, field: str) -> str:
    return f"D3-adj-{section}-{row_key}-{field}"


def aging_row_key(seg_key: str) -> str:
    return LEGACY_AGING_ROWKEY.get(seg_key, seg_key)


def _amounts(unadjusted: float, aje: float, rje: float) -> dict[str, float]:
    return {"unadjusted": unadjusted, "aje": aje, "rje": rje, "audited": unadjusted + aje + rje}


def _sum(values: Sequence[float]) -> float:
    total = 0.0
    for v in values:  # 与前端 reduce 同序逐项相加
        total += v
    return total


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    n = js_number(value)
    return n if math.isfinite(n) else None


def _cell_or_none(get: Callable[[str], Any], item: str) -> float | None:
    raw = get(item)
    if raw is None or raw == "":
        return None
    n = js_number(raw)
    return n if math.isfinite(n) else None


def _eq(a: float | None, b: float | None) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) <= TOLERANCE


def per_cell_state(stored: float | None, snap: float | None, derived: float) -> dict[str, Any]:
    """``resolvePerCellDerivedState``：``{state, display, stored, snap, derived}``。"""
    s, p, d = _finite_or_none(stored), _finite_or_none(snap), _finite_or_none(derived)
    d = 0.0 if d is None else d
    if p is None:
        overridden = s is not None and abs(s) > TOLERANCE
        state = "S2" if overridden else "S1"
    else:
        key = (not _eq(s, p), not _eq(p, d))
        state = {(False, False): "S1", (True, False): "S2", (False, True): "S3", (True, True): "S4"}[key]
    display = (s or 0.0) if state in ("S2", "S4") else d
    return {"state": state, "display": display, "stored": s, "snap": p, "derived": d}


def _row(get, section: str, row_key: str, label: str, prior: tuple[float, float, float], cur_aje: float,
         cur_rje: float, derived: float) -> dict[str, Any]:
    item = cell_id(section, row_key, "currentUnadjusted")
    r = per_cell_state(_cell_or_none(get, item), _cell_or_none(get, f"{item}-snap"), derived)
    row = {"section": section, "rowKey": row_key, "label": label, "prior": _amounts(*prior),
           "current": _amounts(r["display"], cur_aje, cur_rje), "derivedCurrentUnadjusted": derived}
    if r["state"] in ("S2", "S4"):
        row["override"] = {"state": r["state"], "stored": r["stored"] or 0.0, "snap": r["snap"] or 0.0,
                           "derived": r["derived"]}
    return row


def _total(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {p: _amounts(*(_sum([r[p][k] for r in rows]) for k in ("unadjusted", "aje", "rje")))
            for p in ("prior", "current")}


def totals(get: Callable[[str], Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """``readD3AdjudicationModel``；``segments`` = ``[(段 key, 段名, …)]``。"""
    rows = detail_rows(get(DETAIL_ITEM))
    has_detail = bool(rows)

    def manual(section: str, row_key: str, field: str) -> float:
        return parse_num(get(cell_id(section, row_key, field)))

    nature_rows = []
    for row_key, label in NATURE_ROWS:
        mine = [r for r in rows if r["nature"] == label]

        def pick(field: str, manual_field: str, _rk: str = row_key, _mine: list = mine) -> float:
            return _sum([r[field] for r in _mine]) if has_detail else manual("nature", _rk, manual_field)

        nature_rows.append(_row(get, "nature", row_key, label,
                                (pick("E", "priorUnadjusted"), pick("F", "priorAje"), pick("G", "priorRje")),
                                pick("R", "currentAje"), pick("S", "currentRje"),
                                _sum([r["Q"] for r in mine]) if has_detail else 0.0))

    def seg_sum(box: str, key: str) -> float:
        return _sum([parse_num(r[box].get(key)) for r in rows])

    aging_rows = []
    for seg in segments:
        key, label = str(seg[0]), str(seg[1])
        rk = aging_row_key(key)
        cur_aje, cur_rje = manual("aging", rk, "currentAje"), manual("aging", rk, "currentRje")
        prior_aje, prior_rje = manual("aging", rk, "priorAje"), manual("aging", rk, "priorRje")
        audited, prior_audited = seg_sum("agingAudited", key), seg_sum("agingPrior", key)
        prior_unadj = prior_audited - prior_aje - prior_rje if has_detail else manual("aging", rk, "priorUnadjusted")
        aging_rows.append(_row(get, "aging", rk, label, (prior_unadj, prior_aje, prior_rje), cur_aje, cur_rje,
                               audited - cur_aje - cur_rje if has_detail else 0.0))

    labels = {label for _rk, label in NATURE_ROWS}
    loose = [r for r in rows if r["nature"] not in labels]
    seg_audited = _sum([seg_sum("agingAudited", str(s[0])) for s in segments])
    seg_prior = _sum([seg_sum("agingPrior", str(s[0])) for s in segments])
    detail_total = {"endUnadjusted": _sum([r["Q"] for r in rows]), "endAudited": _sum([r["T"] for r in rows]),
                    "priorUnadjusted": _sum([r["E"] for r in rows]), "priorAudited": _sum([r["H"] for r in rows])}
    return {
        "hasDetail": has_detail,
        "nature": {"rows": nature_rows, "total": _total(nature_rows)},
        "aging": {"rows": aging_rows, "total": _total(aging_rows)},
        "unclassified": {"count": len(loose), "endAudited": _sum([r["T"] for r in loose]),
                         "endUnadjusted": _sum([r["Q"] for r in loose]), "priorAudited": _sum([r["H"] for r in loose])},
        "agingGap": ({"current": detail_total["endAudited"] - seg_audited, "prior": detail_total["priorAudited"] - seg_prior}
                     if has_detail else {"current": 0.0, "prior": 0.0}),
        "detailTotal": detail_total,
    }


def totals_from_remarks(remarks: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    return totals(lambda item: remarks.get(item), segments)


def gap_reason(model: Mapping[str, Any]) -> str | None:
    """``d3GapReason``：模型不完整的原因（附注主表改取试算表、来源点名）；完整返回 None。"""
    if not model["hasDetail"]:
        return "D3-2 明细表还没有行"
    u = model["unclassified"]
    if u["count"] and (abs(u["endAudited"]) >= TOLERANCE or abs(u["endUnadjusted"]) >= TOLERANCE
                       or abs(u["priorAudited"]) >= TOLERANCE):
        return (f"D3-2 明细表有 {u['count']} 行款项性质不在四类之内（期末审定合计 {u['endAudited']:,.2f}），"
                "未汇总进 D3-1 审定表")
    return None
