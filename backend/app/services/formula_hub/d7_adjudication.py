"""D7 合同负债审定表 D7-1 模型（前端 ``d7AdjudicationModel.readD7AdjudicationModel`` 的移植，只读、不落库）。

口径见前端文件头与 spec d5-d6-d7-formula-hub-linkage §3（与 D3 同构）；夹具
``backend/tests/fixtures/d7_adjudication_parity.json`` 前后端逐值对拍。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.services.formula_hub import class_model as cm
from app.services.formula_hub.d3_adjudication import _sum
from app.services.formula_push.js_compat import parse_num

DETAIL_ITEM = "D7-2-rows"
TB_CURRENT = "D7-1-adj-aging-trial-balance-currentAudited"
TB_PRIOR = "D7-1-adj-aging-trial-balance-priorAudited"
DEDUCTION_KEY = "non-current-deduction"
TOLERANCE = cm.TOLERANCE
#: (rowKey, 款项性质)，顺序即模板 R8→R13
NATURE_ROWS: tuple[tuple[str, str], ...] = (
    ("revenue", "预收货款"), ("development", "开发项目预收款"), ("engineering", "预收工程款"), ("other", "其他"),
)
LEGACY_AGING_ROWKEY = {"within1": "within-1-year", "y1to2": "1-to-2-years", "y2to3": "2-to-3-years",
                       "over3": "over-3-years"}
SPEC = cm.ClassSpec(
    detail_item=DETAIL_ITEM, cell_prefix="D7-1-adj", class_field="natureType", name_field="companyName",
    columns={"E": "priorUnadjusted", "F": "priorAje", "G": "priorRje", "H": "priorAudited",
             "Q": "endUnadjusted", "R": "endAje", "S": "endRje", "T": "endAudited"},
)


def aging_row_key(seg_key: str) -> str:
    return LEGACY_AGING_ROWKEY.get(seg_key, seg_key)


def cell_id(section: str, row_key: str, field: str) -> str:
    return cm.cell_id(SPEC, section, row_key, field)


def detail_rows(raw: Any) -> list[dict[str, Any]]:
    return cm.detail_rows(SPEC, raw)


def _num_or_none(raw: Any) -> float | None:
    if raw is None or str(raw).strip() == "":
        return None
    return parse_num(raw)


def _box(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def totals(get: Callable[[str], Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """``readD7AdjudicationModel``；``segments`` = ``[(段 key, 段名, …)]``。"""
    rows = detail_rows(get(DETAIL_ITEM))
    has_detail = bool(rows)

    def manual(row_key: str, field: str) -> float:
        return parse_num(get(cell_id("aging", row_key, field)))

    nature_rows = cm.class_rows(get, SPEC, rows, "nature", [(k, label, label) for k, label in NATURE_ROWS])
    subtotal = cm.total(nature_rows)
    deduction = cm.manual_row(get, SPEC, "nature", DEDUCTION_KEY, "减：计入其他非流动负债的合同负债")

    def seg_sum(box: str, key: str) -> float:
        return _sum([parse_num(_box(r["raw"].get(box)).get(key)) for r in rows])

    aging_rows = []
    for seg in segments:
        key, label = str(seg[0]), str(seg[1])
        rk = aging_row_key(key)
        cur_aje, cur_rje = manual(rk, "currentAje"), manual(rk, "currentRje")
        prior_aje, prior_rje = manual(rk, "priorAje"), manual(rk, "priorRje")
        audited = seg_sum("agingAudited", key)
        prior_unadj = seg_sum("agingPrior", key) - prior_aje - prior_rje if has_detail else manual(rk, "priorUnadjusted")
        aging_rows.append(cm.build_row(get, SPEC, "aging", rk, label, (prior_unadj, prior_aje, prior_rje), cur_aje,
                                       cur_rje, audited - cur_aje - cur_rje if has_detail else 0.0))

    detail_total = cm.detail_total(rows)
    seg_audited = _sum([seg_sum("agingAudited", str(s[0])) for s in segments])
    seg_prior = _sum([seg_sum("agingPrior", str(s[0])) for s in segments])
    return {
        "hasDetail": has_detail,
        "nature": {"rows": nature_rows, "subtotal": subtotal, "deduction": deduction,
                   "total": cm.minus(subtotal, cm.total([deduction]))},
        "aging": {"rows": aging_rows, "total": cm.total(aging_rows)},
        "trialBalance": {"current": _num_or_none(get(TB_CURRENT)), "prior": _num_or_none(get(TB_PRIOR))},
        "unclassified": cm.unclassified(rows, {label for _k, label in NATURE_ROWS}),
        "agingGap": ({"current": detail_total["endAudited"] - seg_audited,
                      "prior": detail_total["priorAudited"] - seg_prior} if has_detail else {"current": 0.0, "prior": 0.0}),
        "detailTotal": detail_total,
    }


def totals_from_remarks(remarks: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    return totals(lambda item: remarks.get(item), segments)


def gap_reason(model: Mapping[str, Any]) -> str | None:
    """``d7GapReason``。"""
    if not model["hasDetail"]:
        return "D7-2 明细表还没有行"
    return cm.loose_reason("D7-2", "D7-1", "款项性质不在四类之内", model["unclassified"])
