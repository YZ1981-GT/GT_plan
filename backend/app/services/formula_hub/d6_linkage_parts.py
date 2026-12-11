"""D6 合同资产：D6-2 跟随四表、已审批调整带入 D6-2 / D6-3、来源记录（spec d5-d6-d7-formula-hub-linkage §5）。

* 跟随四表：1141 客户辅助余额（``aggregate_d_cycle_aux(…, "D6")``，与「从余额表导入」同一共享件）；四表列 =
  期初未审 / 借方发生 / 贷方发生；种子 ``D6-seed-meta``；
* 调整带入：1141（借方科目：净额 = Σ借 − Σ贷）⇒ D6-2 客户行期末账项 / 重分类调整（插行的合同类型取分录「合同类型」
  维度），台账 ``D6-adj-central-applied``；1142 / 1231-05 坏账准备（贷方增加：净额 = Σ贷 − Σ借）⇒ D6-3 项目行
  （插行的计提方式取「计提方式」维度：含「组合」记 group，否则 single），台账 ``D6-bd-adj-central-applied``；
* 来源：D6-2 合计 ← 试算表 1141，D6-3 合计 ← 试算表 1142 + 1231-05；D6-1 各格 ← 明细按类型 / 计提方式汇总。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import class_model as cm
from app.services.formula_hub import class_value_sources as cv
from app.services.formula_hub import d6_adjudication as m
from app.services.formula_hub import detail_bringin
from app.services.formula_hub import detail_seed
from app.services.formula_hub.d2_value_sources import Record
from app.services.formula_push.js_compat import parse_num

SEED_META_ITEM = "D6-seed-meta"
LEDGER_ITEM = "D6-adj-central-applied"
PROVISION_LEDGER_ITEM = "D6-bd-adj-central-applied"
GROSS_PREFIX = "1141"
PROVISION_PREFIXES = ("1142", "1231-05")
ADJ_ITEM = "D6-adj"
FOUR_TABLE_FIELDS = ("priorUnadjusted", "debitAmount", "creditAmount")
_GROSS_AMOUNTS = ("priorUnadjusted", "priorAje", "priorRje", "agePrior1y", "agePrior1to2y", "agePrior2to3y",
                  "agePrior3yAbove", "debitAmount", "creditAmount", "endAje", "endRje", "ageEnd1y", "ageEnd1to2y",
                  "ageEnd2to3y", "ageEnd3yAbove", "receivableWithin1y", "receivableAbove1y", "postPeriodSettlement")
_PROVISION_AMOUNTS = ("priorUnadjusted", "priorAje", "priorRje", "provision", "otherIncrease", "reversal", "writeOff",
                      "otherDecrease", "endAje", "endRje")


def recalc_gross(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``useD6Detail.recalcRow``：期初审定 = 未审 + 调整；期末未审 = 期初未审 + 借 − 贷；期末审定 = 期末未审 + 调整。"""
    e = parse_num(row.get("priorUnadjusted"))
    row["priorAudited"] = e + parse_num(row.get("priorAje")) + parse_num(row.get("priorRje"))
    row["endUnadjusted"] = e + parse_num(row.get("debitAmount")) - parse_num(row.get("creditAmount"))
    row["endAudited"] = row["endUnadjusted"] + parse_num(row.get("endAje")) + parse_num(row.get("endRje"))
    return row


def recalc_provision(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``recalcImpairmentRow``：E = B + C + D，K = B + F + G − H − I − J，N = K + L + M。"""
    n = {f: parse_num(row.get(f)) for f in _PROVISION_AMOUNTS}
    row["priorAudited"] = n["priorUnadjusted"] + n["priorAje"] + n["priorRje"]
    row["endUnadjusted"] = (n["priorUnadjusted"] + n["provision"] + n["otherIncrease"] - n["reversal"] - n["writeOff"]
                            - n["otherDecrease"])
    row["endAudited"] = row["endUnadjusted"] + n["endAje"] + n["endRje"]
    return row


def empty_gross_row(seq: int, name: str, contract_type: str = "", prefix: str = "row-seed") -> dict[str, Any]:
    """前端 ``createEmptyRow`` 的形状（合同名 / 客户名都记往来单位名，同「从余额表导入」）。"""
    row: dict[str, Any] = {"rowId": f"{prefix}-{uuid.uuid4().hex[:12]}", "seqNo": seq, "contractName": name,
                           "contractType": contract_type, "customerName": name, "companyCode": "",
                           "relatedPartyType": "", "isInConstructionPeriod": "", "creditRiskGroup": "",
                           "isConfirmed": ""}
    for f in (*_GROSS_AMOUNTS, "priorAudited", "endUnadjusted", "endAudited"):
        row.setdefault(f, 0)
    return row


def empty_provision_row(name: str, category: str) -> dict[str, Any]:
    row: dict[str, Any] = {"rowId": f"row-adj-{uuid.uuid4().hex[:12]}", "itemName": name, "category": category}
    for f in (*_PROVISION_AMOUNTS, "priorAudited", "endUnadjusted", "endAudited"):
        row[f] = 0
    return row


def seed_spec() -> detail_seed.SeedSpec:
    return detail_seed.SeedSpec(
        detail_item=m.DETAIL_ITEM, meta_item=SEED_META_ITEM, name_field="customerName",
        read_four=lambda r: [r.get(f) for f in FOUR_TABLE_FIELDS],
        write_four=lambda r, v: r.update(dict(zip(FOUR_TABLE_FIELDS, v))),
        entry_four=lambda e: [e.opening, e.debit, e.credit], entry_name=lambda e: e.aux_name,
        empty_row=lambda seq, name: empty_gross_row(seq, name), recalc=recalc_gross,
        detail_label="D6-2 ", source_label=" 1141 客户辅助余额",
        refollow_hint="要让这些行重新跟随四表：在 D6-2 点「从余额表导入」，导入后与四表一致的行自动跟随",
    )


def report_text(report: Mapping[str, Any], total: int) -> str:
    return detail_seed.report_text(seed_spec(), report, total)


async def seed_detail(db, project_id, year: int, remarks: Mapping[str, Any]):
    return await detail_seed.seed_from_aux(db, project_id, year, remarks, "D6", seed_spec(), len(FOUR_TABLE_FIELDS))


def gross_bringin_spec() -> detail_bringin.BringinSpec:
    return detail_bringin.BringinSpec(
        detail_item=m.DETAIL_ITEM, ledger_item=LEDGER_ITEM, name_field="customerName",
        field_by_type={"aje": "endAje", "rje": "endRje"},
        new_row=lambda seq, name, dims: recalc_gross(empty_gross_row(seq, name, str(dims.get("category") or "").strip(),
                                                                     prefix="row-adj")),
        recalc=recalc_gross, amount_fields=_GROSS_AMOUNTS, detail_label="D6-2", adjudication_label="审定表",
        name_label="客户", dim_label="往来单位", sign=1,
    )


def _provision_class(dims: Mapping[str, Any]) -> str:
    return "group" if "组合" in str(dims.get("classification") or "") else "single"


def provision_bringin_spec() -> detail_bringin.BringinSpec:
    return detail_bringin.BringinSpec(
        detail_item=m.PROVISION_ITEM, ledger_item=PROVISION_LEDGER_ITEM, name_field="itemName",
        field_by_type={"aje": "endAje", "rje": "endRje"},
        new_row=lambda _seq, name, dims: recalc_provision(empty_provision_row(name, _provision_class(dims))),
        recalc=recalc_provision, amount_fields=_PROVISION_AMOUNTS, detail_label="D6-3", adjudication_label="审定表",
        name_label="项目", dim_label="往来单位", sign=-1,
    )


def labels() -> cv.Labels:
    return cv.Labels(detail="D6-2", adjudication="D6-1", account="1141", adj_item=ADJ_ITEM, class_label="合同类型",
                     seed_text=report_text)


def provision_labels() -> cv.Labels:
    return cv.Labels(detail="D6-3", adjudication="D6-1", account="1142/1231-05", adj_item=ADJ_ITEM,
                     class_label="计提方式")


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb_gross: Mapping[str, float] | None,
                tb_provision: Mapping[str, float] | None, seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    model = m.totals_from_remarks(remarks)
    out: list[Record] = []
    for section, spec, lb, block, tb, report in (
            ("block1", m.GROSS_SPEC, labels(), model["gross"], tb_gross, seed_report),
            ("block2", m.PROVISION_SPEC, provision_labels(), model["provision"], tb_provision, None)):
        rows = cm.detail_rows(spec, remarks.get(spec.detail_item))
        classes = [(c["rowKey"], c["label"], c["rowKey"]) for c in block["rows"]]
        if rows:
            out += cv.detail_records(wp_id, spec, lb, rows, tb, report)
            out += cv.class_records(wp_id, spec, lb, rows, section, classes)
        matched = {r["cls"] for r in rows}
        head = "原值" if section == "block1" else "坏账准备"
        out += cv.adjudication_records(wp_id, spec, lb, section, head, block["rows"],
                                       from_detail=lambda c, _m=matched: c["rowKey"] in _m)
        out += cv.adjudication_records(wp_id, spec, lb, section, head, [block["deduction"]], from_detail=lambda _c: False)
        out += cv.total_records(wp_id, lb, section, f"{head}小计", block["subtotal"],
                                [(f"{section}-{c['rowKey']}", c["label"], c["prior"]["audited"], c["current"]["audited"])
                                 for c in block["rows"]], row_key="subtotal")
        ded = block["deduction"]
        out += cv.total_records(wp_id, lb, section, f"{head}合计", block["total"],
                                [(f"{section}-subtotal", "小计", block["subtotal"]["prior"]["audited"],
                                  block["subtotal"]["current"]["audited"]),
                                 (f"{section}-deduction", f"{ded['label']}（减）", -ded["prior"]["audited"],
                                  -ded["current"]["audited"])], rule="合计 = 小计 − 列示于其他非流动资产的合同资产")
    out += cv.total_records(wp_id, labels(), "block3", "净值合计", model["net"]["total"],
                            [("block1-total", "原值合计", model["gross"]["total"]["prior"]["audited"],
                              model["gross"]["total"]["current"]["audited"]),
                             ("block2-total", "坏账准备合计（减）", -model["provision"]["total"]["prior"]["audited"],
                              -model["provision"]["total"]["current"]["audited"])], rule="净值 = 原值合计 − 坏账准备合计")
    return out
