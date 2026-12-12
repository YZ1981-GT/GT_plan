"""D5 应收款项融资：D5-2 跟随四表、已审批调整带入、来源记录（spec d5-d6-d7-formula-hub-linkage §4）。

* 跟随四表：1124 往来单位辅助余额（``aggregate_d_cycle_aux(…, "D5")``，与「从余额表导入」同一共享件）；四表列 =
  期初未审 C / 本期增加 H / 本期减少 I ← 期初 / 借方 / 贷方；新行类别与导入一致记「应收账款」；种子 ``D5-seed-meta``；
* 调整带入：科目 ``1124``（借方科目：净额 = Σ借 − Σ贷），``aje → endAje``、``rje → endRje``；「往来单位」⇒ 明细项目行
  （没有就插行，类别取分录「类别」维度）；台账 ``D5-adj-central-applied``；
* 来源：D5-2 合计 ← 试算表 1124；D5-1 各格 ← D5-2 按类别汇总（值键段 ``D5-adj``）。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import class_value_sources as cv
from app.services.formula_hub import d5_adjudication as m
from app.services.formula_hub import detail_bringin
from app.services.formula_hub import detail_seed
from app.services.formula_hub.d2_value_sources import Record
from app.services.formula_push.js_compat import parse_num

SEED_META_ITEM = "D5-seed-meta"
LEDGER_ITEM = "D5-adj-central-applied"
GROSS_PREFIX = "1124"
ADJ_ITEM = "D5-adj"
FOUR_TABLE_FIELDS = ("priorUnadjusted", "periodIncrease", "periodDecrease")
DEFAULT_CATEGORY = "应收账款"
CATEGORIES = tuple(label for _k, label in m.CATEGORY_ROWS)
_ROW_AMOUNTS = ("priorUnadjusted", "priorAje", "priorRje", "ociImpairment", "periodIncrease", "periodDecrease",
                "entityReclass", "endAje", "endRje", "endOciImpairment", "postRealized")


def recalc_row(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``useD5Detail.recalcRow``：F = C + D + E，J = C + H − I，L = J + K，O = L + M + N。"""
    c = parse_num(row.get("priorUnadjusted"))
    row["priorAudited"] = c + parse_num(row.get("priorAje")) + parse_num(row.get("priorRje"))
    row["endBalance"] = c + parse_num(row.get("periodIncrease")) - parse_num(row.get("periodDecrease"))
    row["endUnadjusted"] = row["endBalance"] + parse_num(row.get("entityReclass"))
    row["endAudited"] = row["endUnadjusted"] + parse_num(row.get("endAje")) + parse_num(row.get("endRje"))
    return row


def empty_row(name: str, category: str = DEFAULT_CATEGORY, prefix: str = "row-seed") -> dict[str, Any]:
    """前端 ``createEmptyRow`` 的形状。"""
    row: dict[str, Any] = {"rowId": f"{prefix}-{uuid.uuid4().hex[:12]}", "category": category, "itemName": name,
                           "eclStage": "", "remark": ""}
    for f in (*_ROW_AMOUNTS, "priorAudited", "endBalance", "endUnadjusted", "endAudited"):
        row.setdefault(f, 0)
    return row


def seed_spec() -> detail_seed.SeedSpec:
    return detail_seed.SeedSpec(
        detail_item=m.DETAIL_ITEM, meta_item=SEED_META_ITEM, name_field="itemName",
        read_four=lambda r: [r.get(f) for f in FOUR_TABLE_FIELDS],
        write_four=lambda r, v: r.update(dict(zip(FOUR_TABLE_FIELDS, v))),
        entry_four=lambda e: [e.opening, e.debit, e.credit], entry_name=lambda e: e.aux_name,
        empty_row=lambda _seq, name: empty_row(name), recalc=recalc_row,
        detail_label="D5-2 ", source_label=" 1124 辅助余额",
        refollow_hint="要让这些行重新跟随四表：在 D5-2 点「从余额表导入」，导入后与四表一致的行自动跟随",
    )


def report_text(report: Mapping[str, Any], total: int) -> str:
    return detail_seed.report_text(seed_spec(), report, total)


async def seed_detail(db, project_id, year: int, remarks: Mapping[str, Any]):
    return await detail_seed.seed_from_aux(db, project_id, year, remarks, "D5", seed_spec(), len(FOUR_TABLE_FIELDS))


def _new_adj_row(name: str, dims: Mapping[str, Any]) -> dict[str, Any]:
    category = str(dims.get("category") or "").strip()
    return recalc_row(empty_row(name, category if category in CATEGORIES else "", prefix="row-adj"))


def bringin_spec() -> detail_bringin.BringinSpec:
    return detail_bringin.BringinSpec(
        detail_item=m.DETAIL_ITEM, ledger_item=LEDGER_ITEM, name_field="itemName",
        field_by_type={"aje": "endAje", "rje": "endRje"},
        new_row=lambda _seq, name, dims: _new_adj_row(name, dims), recalc=recalc_row, amount_fields=_ROW_AMOUNTS,
        detail_label="D5-2", adjudication_label="审定表", name_label="明细项目", dim_label="往来单位",
        class_field="category",
        class_missing_hint="新增明细行「{names}」没有类别，D5-1 不计入，请在分录里填类别（应收票据 / 应收账款）或到 D5-2 选择",
        sign=1,
    )


def plan_bringin(remarks: Mapping[str, Any], groups: list[dict[str, Any]]):
    return detail_bringin.plan(bringin_spec(), remarks, groups)


def labels() -> cv.Labels:
    return cv.Labels(detail="D5-2", adjudication="D5-1", account="1124", adj_item=ADJ_ITEM, class_label="类别",
                     seed_text=report_text)


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb: Mapping[str, float] | None,
                seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    lb = labels()
    model = m.totals_from_remarks(remarks)
    rows = m.detail_rows(remarks.get(m.DETAIL_ITEM))
    classes = [(k, label, label) for k, label in m.CATEGORY_ROWS]
    out: list[Record] = []
    if rows:
        out += cv.detail_records(wp_id, m.SPEC, lb, rows, tb, seed_report)
        out += cv.class_records(wp_id, m.SPEC, lb, rows, "", classes)
    hint = cv.loose_hint(lb, model["unclassified"], "类别不是应收票据 / 应收账款")
    out += cv.adjudication_records(wp_id, m.SPEC, lb, "", "按类别", model["rows"],
                                   from_detail=lambda _c: model["hasDetail"], loose_hint=hint)
    out += cv.adjudication_records(wp_id, m.SPEC, lb, "", "公允价值变动", [model["oci"]], from_detail=lambda _c: False)
    sub = model["subtotal"]
    out += cv.total_records(wp_id, lb, "", "小计", sub,
                            [(c["rowKey"], c["label"], c["prior"]["audited"], c["current"]["audited"])
                             for c in model["rows"]], row_key="subtotal")
    oci = model["oci"]
    out += cv.total_records(wp_id, lb, "", "应收款项融资公允价值合计", model["fairValueTotal"],
                            [("subtotal", "小计", sub["prior"]["audited"], sub["current"]["audited"]),
                             (oci["rowKey"], f"{oci['label']}（减）", -oci["prior"]["audited"],
                              -oci["current"]["audited"])],
                            rule="公允价值合计 = 小计 − 其他综合收益-公允价值变动", row_key="fv-total")
    return out
