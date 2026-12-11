"""D6 合同资产审定表 D6-1 模型（前端 ``d6AdjudicationModel.readD6AdjudicationModel`` 的移植，只读、不落库）。

口径见前端文件头与 spec d5-d6-d7-formula-hub-linkage §5；夹具 ``backend/tests/fixtures/d6_adjudication_parity.json``
前后端逐值对拍。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.services.formula_hub import class_model as cm
from app.services.formula_push.js_compat import parse_num

DETAIL_ITEM = "D6-2-rows"
PROVISION_ITEM = "D6-3-rows"
TB_CURRENT = "D6-1-tb-amount"
BLOCK1_KEYS = "D6-1-adj-block1-rowKeys"
BLOCK2_KEYS = "D6-1-adj-block2-rowKeys"
TOLERANCE = cm.TOLERANCE
PROVISION_LABELS = {"single": "按单项评估计提", "group": "按组合评估计提"}
DEDUCTION_LABEL = "减：列示于其他非流动资产的合同资产"
_COLUMNS = {"E": "priorUnadjusted", "F": "priorAje", "G": "priorRje", "H": "priorAudited",
            "Q": "endUnadjusted", "R": "endAje", "S": "endRje", "T": "endAudited"}
GROSS_SPEC = cm.ClassSpec(detail_item=DETAIL_ITEM, cell_prefix="D6-1-adj", class_field="contractType",
                          name_field="customerName", columns=_COLUMNS, empty_class="其他", per_class_manual=True)
PROVISION_SPEC = cm.ClassSpec(detail_item=PROVISION_ITEM, cell_prefix="D6-1-adj", class_field="category",
                              name_field="itemName", columns=_COLUMNS, allowed_classes=("single", "group"),
                              fallback_class="single", per_class_manual=True)
_ZERO = {p: cm.amounts(0.0, 0.0, 0.0) for p in ("prior", "current")}


def cell_id(block: str, row_key: str, field: str) -> str:
    return cm.cell_id(GROSS_SPEC, block, row_key, field)


def _block(get, spec: cm.ClassSpec, section: str, keys_item: str, label: Callable[[str], str]):
    rows = cm.detail_rows(spec, get(spec.detail_item))
    keys = cm.dynamic_classes(rows, cm.stored_keys(get(keys_item)))
    out = cm.class_rows(get, spec, rows, section, [(k, label(k), k) for k in keys])
    subtotal = cm.total(out)
    deduction = cm.manual_row(get, spec, section, "deduction", DEDUCTION_LABEL)
    return {"rows": out, "subtotal": subtotal, "deduction": deduction,
            "total": cm.minus(subtotal, cm.total([deduction]))}, rows


def totals(get: Callable[[str], Any]) -> dict[str, Any]:
    """``readD6AdjudicationModel``。"""
    gross, g_rows = _block(get, GROSS_SPEC, "block1", BLOCK1_KEYS, lambda k: k)
    provision, p_rows = _block(get, PROVISION_SPEC, "block2", BLOCK2_KEYS, lambda k: PROVISION_LABELS.get(k, k))
    keys: list[str] = []
    for r in [*gross["rows"], *provision["rows"]]:
        if r["rowKey"] not in keys:
            keys.append(r["rowKey"])
    net_rows = []
    for key in keys:
        a = next((r for r in gross["rows"] if r["rowKey"] == key), None)
        b = next((r for r in provision["rows"] if r["rowKey"] == key), None)
        label = (a or b or {"label": key})["label"]
        net_rows.append({"rowKey": key, "label": label, **cm.minus(a or _ZERO, b or _ZERO)})
    tb = get(TB_CURRENT)
    return {
        "hasDetail": bool(g_rows),
        "hasProvisionDetail": bool(p_rows),
        "gross": gross,
        "provision": provision,
        "net": {"rows": net_rows, "subtotal": cm.minus(gross["subtotal"], provision["subtotal"]),
                "deduction": cm.minus(cm.total([gross["deduction"]]), cm.total([provision["deduction"]])),
                "total": cm.minus(gross["total"], provision["total"])},
        "trialBalance": {"current": None if tb is None or str(tb).strip() == "" else parse_num(tb)},
        "detailTotal": cm.detail_total(g_rows),
        "provisionTotal": cm.detail_total(p_rows),
    }


def totals_from_remarks(remarks: Mapping[str, Any]) -> dict[str, Any]:
    return totals(lambda item: remarks.get(item))


def gap_reason(model: Mapping[str, Any]) -> str | None:
    return None if model["hasDetail"] else "D6-2 明细表还没有行"
