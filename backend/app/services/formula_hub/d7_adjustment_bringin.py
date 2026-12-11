"""D7：已审批的集中调整分录 → D7-2 明细单位行的期末账项调整 / 重分类调整（spec d5-d6-d7-formula-hub-linkage §3）。

规则见通用件 :mod:`detail_bringin`；D7 声明：科目 ``2205``；合同负债是贷方科目 ⇒ 净额 = Σ贷 − Σ借；
``aje → endAje``、``rje → endRje``；「往来单位」⇒ 单位行（没有就插行，款项性质取「款项性质」维度，不在四类则留空并提示）；
「账龄段」⇒ ``agingAudited.{段}``；台账 ``D7-adj-central-applied``。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_bringin as core
from app.services.formula_hub.d7_adjudication import DETAIL_ITEM, NATURE_ROWS
from app.services.formula_hub.d7_detail_seed import empty_row, recalc_row

LEDGER_ITEM = "D7-adj-central-applied"
GROSS_PREFIX = "2205"
NATURES = tuple(label for _rk, label in NATURE_ROWS)
AGING_HINT = "分录没带账龄段，审定账龄不推算，请到 D7-2 把该单位行的审定账龄按实际分配"
_ROW_AMOUNTS = ("priorUnadjusted", "priorAje", "priorRje", "debitAmount", "creditAmount", "entityReclass",
                "endAje", "endRje", "postTransfer")


def new_row(name: str, dims: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    nature = str(dims.get("category") or "").strip()
    return recalc_row(empty_row(name, segments, prefix="row-adj", nature=nature if nature in NATURES else ""))


def spec_for(segments: Sequence[Sequence[Any]]) -> core.BringinSpec:
    return core.BringinSpec(
        detail_item=DETAIL_ITEM, ledger_item=LEDGER_ITEM, name_field="companyName",
        field_by_type={"aje": "endAje", "rje": "endRje"},
        new_row=lambda _seq, name, dims: new_row(name, dims, segments), recalc=recalc_row,
        amount_fields=_ROW_AMOUNTS, aging_boxes=("agingPrior", "agingAudited"),
        detail_label="D7-2", adjudication_label="审定表", name_label="单位", dim_label="往来单位",
        aging_field="agingAudited", aging_hint=AGING_HINT, class_field="natureType",
        class_missing_hint="新增单位行「{names}」没有款项性质，D7-1 按性质分类不计入，请在分录里填款项性质或到 D7-2 选择",
        sign=-1,
    )


def plan(remarks: Mapping[str, Any], groups: list[dict[str, Any]],
         segments: Sequence[Sequence[Any]] = ()) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(新 D7-2-rows 或 None, 新台账或 None, 逐组结果)``；纯函数。"""
    return core.plan(spec_for(segments), remarks, groups, segments)
