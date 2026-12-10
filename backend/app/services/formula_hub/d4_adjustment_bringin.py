"""D4：已审批的集中调整分录 → D4-2 产品行「本期审计调整」/ D4-3 项目行「账项调整」（spec d3-d4-formula-hub-linkage §4.2）。

规则见通用件 :mod:`detail_bringin`；D4 声明：

* 主营 ``6001`` ⇒ D4-2 ``auditAdjustment``（行名 ``product``），其他业务 ``6051`` ⇒ D4-3 ``currentAdjustment``（行名 ``item``）；
* 收入是贷方科目 ⇒ 净额 = Σ贷 − Σ借（调增收入为正）；
* 「收入类别」维度 ⇒ 行名（没有就插行）；没带维度时按科目名 / 摘要唯一命中（D4-2 产品名就是 6001 叶子科目名，
  分录记到叶子科目时自然命中）；
* 只带账项调整：D4-2 / D4-3 没有重分类调整列，重分类调整不带入，提示在 D4-1 录入；
* 台账 ``D4-2-adj-central-applied`` / ``D4-3-adj-central-applied``。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import detail_bringin as core
from app.services.formula_hub.d4_adjudication import MAIN_ITEM, OTHER_ITEM
from app.services.formula_hub.d4_detail_seed import empty_row as main_empty_row

RJE_REASON = "D4-2 / D4-3 没有重分类调整列，重分类调整不带入，请在 D4-1 审定表对应行录入"


def _main_row(name: str) -> dict[str, Any]:
    row = main_empty_row(name)
    row["rowId"] = core.new_row_id("rv-adj")
    row["remark"] = "调整分录带入"
    return row


def _other_row(name: str) -> dict[str, Any]:
    """前端 ``useD4OtherRevenue.addRow`` 的形状。"""
    return {"rowId": f"or-adj-{uuid.uuid4().hex[:12]}", "item": name, "currentUnadjusted": 0, "currentAdjustment": 0,
            "priorUnadjusted": 0, "priorAdjustment": 0, "remark": "调整分录带入"}


MAIN = core.BringinSpec(
    detail_item=MAIN_ITEM, ledger_item="D4-2-adj-central-applied", name_field="product",
    field_by_type={"aje": "auditAdjustment"}, new_row=lambda _s, name, _d: _main_row(name), recalc=lambda r: r,
    amount_fields=("months", "auditAdjustment", "priorUnadjusted", "priorAdjustment"),
    detail_label="D4-2", adjudication_label="D4-2 明细表", name_dim="category", name_label="产品",
    dim_label="收入类别", sign=-1, unsupported_reason=RJE_REASON,
)
OTHER = core.BringinSpec(
    detail_item=OTHER_ITEM, ledger_item="D4-3-adj-central-applied", name_field="item",
    field_by_type={"aje": "currentAdjustment"}, new_row=lambda _s, name, _d: _other_row(name), recalc=lambda r: r,
    amount_fields=("currentUnadjusted", "currentAdjustment", "priorUnadjusted", "priorAdjustment"),
    detail_label="D4-3", adjudication_label="D4-3 明细表", name_dim="category", name_label="项目",
    dim_label="收入类别", sign=-1, unsupported_reason=RJE_REASON,
)
#: 科目前缀 → 规格
SPECS: dict[str, core.BringinSpec] = {"6001": MAIN, "6051": OTHER}


def plan(spec: core.BringinSpec, remarks: Mapping[str, Any],
         groups: list[dict[str, Any]]) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    return core.plan(spec, remarks, groups)
