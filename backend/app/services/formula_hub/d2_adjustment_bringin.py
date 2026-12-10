"""D2：已审批的集中调整分录 → D2-2 明细客户行的审计调整 / 重分类调整（spec formula-hub-data-chain-closure §8.11、
adjustment-detail-dimensions）。

D2-1 审定表的调整列是 D2-2 明细按信用风险组合方式 SUMIF 现算的（明细有行时审定表手工格不参与），所以调整要落到 D2-2
的客户行上。规则见通用件 :mod:`detail_bringin`；本模块只放 D2 声明：

* 科目 ``1122`` 前缀；净额 = Σ借 − Σ贷；``aje → currentAje``、``rje → currentRje``；
* 「往来单位」维度 ⇒ 客户行（没有就插行，信用风险组合取计提方式维度）；「账龄段」⇒ ``agingAudited.{段}``；
* 台账 ``D2-adj-central-applied``。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_bringin as core
from app.services.formula_hub.d2_adjudication import DETAIL_ITEM
from app.services.formula_hub.d2_detail_seed import empty_row, recalc_row

LEDGER_ITEM = "D2-adj-central-applied"
GROSS_PREFIX = "1122"
CELLS_KEY = core.CELLS_KEY
AGING_FIELD = "agingAudited"
AGING_HINT = "分录没带账龄段，审定账龄不推算，请到 D2-2 把该客户行的审定账龄按实际分配"
CLASSIFICATIONS = ("单项计提", "账龄组合", "客户类型组合")
INSERTED_MARK = core.INSERTED_MARK
read_ledger = core.read_ledger
get_field = core.get_field
set_field = core.set_field

_ROW_AMOUNTS = ("priorUnadjusted", "priorAje", "priorRje", "debitOccurrence", "creditOccurrence", "reclassification",
                "currentAje", "currentRje")


def new_row(seq: int, name: str, dims: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """分录带的往来单位在 D2-2 没有 ⇒ 插一行（形状同前端 ``createEmptyRow``；信用风险组合取分录的计提方式维度）。"""
    row = empty_row(seq, name, segments)
    row["rowId"] = core.new_row_id("dr-adj")
    classification = str(dims.get("classification") or "").strip()
    row["creditRiskClassification"] = classification if classification in CLASSIFICATIONS else ""
    row[INSERTED_MARK] = "adjustment"
    return recalc_row(row)


def spec_for(segments: Sequence[Sequence[Any]]) -> core.BringinSpec:
    return core.BringinSpec(
        detail_item=DETAIL_ITEM, ledger_item=LEDGER_ITEM, name_field="customerName",
        field_by_type={"aje": "currentAje", "rje": "currentRje"},
        new_row=lambda seq, name, dims: new_row(seq, name, dims, segments), recalc=recalc_row,
        amount_fields=_ROW_AMOUNTS, aging_boxes=("agingPrior", "agingCurrent", "agingAudited"),
        detail_label="D2-2", adjudication_label="审定表", name_label="客户", dim_label="往来单位",
        aging_field=AGING_FIELD, aging_hint=AGING_HINT, class_field="creditRiskClassification",
        class_missing_hint="新增客户行「{names}」没有信用风险组合，D2-1 审定表不计入，请在分录里填计提方式或到 D2-2 选择",
    )


def plan(remarks: Mapping[str, Any], groups: list[dict[str, Any]],
         segments: Sequence[Sequence[Any]] = ()) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(新 D2-detail-rows 或 None, 新台账或 None, 逐组结果)``；纯函数。``segments`` = 项目账龄段 ``[(key, label, …)]``。"""
    return core.plan(spec_for(segments), remarks, groups, segments)
