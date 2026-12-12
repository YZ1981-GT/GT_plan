"""D3：已审批的集中调整分录 → D3-2 明细客户行的期末审计调整 R / 期末重分类调整 S（spec d3-d4-formula-hub-linkage §3.2）。

规则见通用件 :mod:`detail_bringin`；D3 声明：

* 科目 ``2203`` 前缀；预收账款是贷方科目 ⇒ 净额 = Σ贷 − Σ借（审定余额增加为正）；``aje → endAje``、``rje → endRje``；
* 「往来单位」维度 ⇒ 客户行（没有就插行，款项性质取「款项性质」维度，不在四类则留空并提示）；「账龄段」⇒
  ``agingAudited.{段}``；
* 台账 ``D3-adj-central-applied``。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_bringin as core
from app.services.formula_hub.d3_adjudication import DETAIL_ITEM, NATURE_ROWS
from app.services.formula_hub.d3_detail_seed import empty_row, recalc_row

LEDGER_ITEM = "D3-adj-central-applied"
GROSS_PREFIX = "2203"
NATURES = tuple(label for _rk, label in NATURE_ROWS)
AGING_HINT = "分录没带账龄段，审定账龄不推算，请到 D3-2 把该客户行的审定账龄按实际分配"
_ROW_AMOUNTS = ("priorUnadjusted", "priorAdjustment", "priorReclass", "debit", "credit", "entityReclass",
                "endAje", "endRje")


def new_row(name: str, dims: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    row = empty_row(name, segments, prefix="row-adj")
    nature = str(dims.get("category") or "").strip()
    row["nature"] = nature if nature in NATURES else ""
    return recalc_row(row)


def spec_for(segments: Sequence[Sequence[Any]]) -> core.BringinSpec:
    return core.BringinSpec(
        detail_item=DETAIL_ITEM, ledger_item=LEDGER_ITEM, name_field="customerName",
        field_by_type={"aje": "endAje", "rje": "endRje"},
        new_row=lambda _seq, name, dims: new_row(name, dims, segments), recalc=recalc_row,
        amount_fields=_ROW_AMOUNTS, aging_boxes=("agingPrior", "agingAudited"),
        detail_label="D3-2", adjudication_label="审定表", name_label="客户", dim_label="往来单位",
        aging_field="agingAudited", aging_hint=AGING_HINT, class_field="nature",
        class_missing_hint="新增客户行「{names}」没有款项性质，D3-1 按性质分类不计入，请在分录里填款项性质或到 D3-2 选择",
        sign=-1,
    )


def plan(remarks: Mapping[str, Any], groups: list[dict[str, Any]],
         segments: Sequence[Sequence[Any]] = ()) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(新 D3-det-rows 或 None, 新台账或 None, 逐组结果)``；纯函数。"""
    return core.plan(spec_for(segments), remarks, groups, segments)
