"""D5 应收款项融资审定表 D5-1 模型（前端 ``d5AdjudicationModel.readD5AdjudicationModel`` 的移植，只读、不落库）。

口径见前端文件头与 spec d5-d6-d7-formula-hub-linkage §4；夹具 ``backend/tests/fixtures/d5_adjudication_parity.json``
前后端逐值对拍。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.services.formula_hub import class_model as cm
from app.services.formula_hub.d3_adjudication import _sum
from app.services.formula_push.js_compat import parse_num

DETAIL_ITEM = "D5-2-rows"
FAIR_VALUE_ITEM = "D5-4-rows"
TB_CURRENT = "D5-1-tb-amount"
TB_PRIOR = "D5-1-adj-trial-balance-priorUnadjusted"
OCI_KEY = "oci-change"
OCI_LABEL = "减：其他综合收益-公允价值变动"
TOLERANCE = cm.TOLERANCE
CATEGORY_ROWS: tuple[tuple[str, str], ...] = (("notes-receivable", "应收票据"), ("accounts-receivable", "应收账款"))
SPEC = cm.ClassSpec(
    detail_item=DETAIL_ITEM, cell_prefix="D5-1-adj", class_field="category", name_field="itemName",
    columns={"E": "priorUnadjusted", "F": "priorAje", "G": "priorRje", "H": "priorAudited",
             "Q": "endUnadjusted", "R": "endAje", "S": "endRje", "T": "endAudited"},
)


def cell_id(row_key: str, field: str) -> str:
    return cm.cell_id(SPEC, "", row_key, field)


def detail_rows(raw: Any) -> list[dict[str, Any]]:
    return cm.detail_rows(SPEC, raw)


def _num_or_none(raw: Any) -> float | None:
    if raw is None or str(raw).strip() == "":
        return None
    return parse_num(raw)


def totals(get: Callable[[str], Any]) -> dict[str, Any]:
    """``readD5AdjudicationModel``。"""
    rows = detail_rows(get(DETAIL_ITEM))
    class_rows = cm.class_rows(get, SPEC, rows, "", [(k, label, label) for k, label in CATEGORY_ROWS])
    subtotal = cm.total(class_rows)
    fv_rows = cm.parse_rows(get(FAIR_VALUE_ITEM))
    fair_value = _sum([parse_num(r.get("fairValue")) for r in fv_rows]) if fv_rows else None
    # 公允价值变动只按 D5-4 测算了的项目计：Σ(票面金额 − 公允价值)，D5-4 没列的明细按账面计量（同前端 2026-12-16 修订）
    fair_value_change = (_sum([parse_num(r.get("faceValue")) - parse_num(r.get("fairValue")) for r in fv_rows])
                         if fv_rows else None)

    def m(f: str) -> float:
        return parse_num(get(cell_id(OCI_KEY, f)))

    if fair_value_change is None:
        oci = cm.manual_row(get, SPEC, "", OCI_KEY, OCI_LABEL)
    else:
        oci = cm.build_row(get, SPEC, "", OCI_KEY, OCI_LABEL, (m("priorUnadjusted"), m("priorAje"), m("priorRje")),
                           m("currentAje"), m("currentRje"), fair_value_change)
    return {
        "hasDetail": bool(rows),
        "rows": class_rows,
        "subtotal": subtotal,
        "oci": oci,
        "fairValueTotal": cm.minus(subtotal, cm.total([oci])),
        "fairValue": fair_value,
        "trialBalance": {"current": _num_or_none(get(TB_CURRENT)), "prior": _num_or_none(get(TB_PRIOR))},
        "unclassified": cm.unclassified(rows, {label for _k, label in CATEGORY_ROWS}),
        "detailTotal": cm.detail_total(rows),
    }


def totals_from_remarks(remarks: Mapping[str, Any]) -> dict[str, Any]:
    return totals(lambda item: remarks.get(item))


def gap_reason(model: Mapping[str, Any]) -> str | None:
    if not model["hasDetail"]:
        return "D5-2 明细表还没有行"
    return cm.loose_reason("D5-2", "D5-1", "类别不是应收票据 / 应收账款", model["unclassified"])


def subtotal_tb_gap(model: Mapping[str, Any], tb_rows: list[dict[str, Any]] | None) -> str | None:
    """审定小计与试算表 1124 审定数对不上的原因；对得上 / 没明细 / 试算表没取到数返回 None。

    D5 附注主表不推送，此告警只用于统一刷新 push_formulas 步骤点名差异（与 D3/D4 同型，
    2026-12-12 D5 实测缺口：fill 行制造的小计↔TB 差额无告警）。
    """
    if not model["hasDetail"] or not tb_rows:
        return None
    row = next((r for r in tb_rows if not r.get("is_total")), None)
    if row is None:
        return None
    for side, prefix, name, col in (("current", "current", "期末", "ending"), ("prior", "prior", "期初", "opening")):
        if not row.get(f"{col}_resolved"):
            continue
        mine = float(model["subtotal"][side]["audited"])
        diff = round(mine - float(row.get(col) or 0), 2)
        if abs(diff) >= 0.01:
            return (f"D5-1 小计（{name}审定）{mine:,.2f} 与试算表 {float(row.get(col) or 0):,.2f} 差 {diff:,.2f}"
                    "（明细与试算表不一致、已审批调整没带入 D5-2 明细行，或四表辅助余额有误）")
    return None
