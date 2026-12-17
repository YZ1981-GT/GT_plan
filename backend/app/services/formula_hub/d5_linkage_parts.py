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
from app.services.formula_hub.d1_value_sources import template_change_rate
from app.services.formula_hub.d2_value_sources import Record, _atom, _key
from app.services.formula_push.js_compat import parse_num

SEED_META_ITEM = "D5-seed-meta"
LEDGER_ITEM = "D5-adj-central-applied"
GROSS_PREFIX = "1124"
ADJ_ITEM = "D5-adj"  # = d5_adjudication 审定表值键条目（class_value_sources.labels().adj_item 同字面量）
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


#: 明细逐行记录的字段：(明细字段, 显示名, 计算口径)，输入分量 = 同式里的加项列。
#: 期初审定 / 期末余额 / 期末审定在模型行里不现成（``detail_rows`` 只映射明细表录入列，H / T 是 0，
#: 期末余额不在映射里）⇒ 一律从原始行 ``raw`` 按 :func:`recalc_row` 同式现算，不读模型行
#: （前端 ``useD5FormulaEngine.calcAuditedAmount`` / ``calcEndBalance`` / ``calcEndAudited`` 同口径）。
_ROW_VALUE_FIELDS: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
    ("priorAudited", "期初审定", "期初未审 + 期初账项调整 + 期初重分类调整",
     (("priorUnadjusted", "期初未审"), ("priorAje", "期初账项调整"), ("priorRje", "期初重分类调整"))),
    ("endBalance", "期末余额", "期初未审 + 本期增加 − 本期减少",
     (("priorUnadjusted", "期初未审"), ("periodIncrease", "本期增加"), ("periodDecrease", "本期减少"))),
    ("endAudited", "期末审定", "期末未审 + 期末账项调整 + 期末重分类调整",
     (("endUnadjusted", "期末未审"), ("endAje", "期末账项调整"), ("endRje", "期末重分类调整"))),
)
_ROW_FIELD_LABELS = {"priorUnadjusted": "期初未审", "priorAje": "期初账项调整", "priorRje": "期初重分类调整",
                     "periodIncrease": "本期增加", "periodDecrease": "本期减少",
                     "endUnadjusted": "期末未审", "endAje": "期末账项调整", "endRje": "期末重分类调整"}


def _row_field_value(field: str, raw: Mapping[str, Any]) -> float:
    """:func:`recalc_row` 同式里的三个派生值（期初审定 = C+D+E；期末余额 = C+H−I；
    期末审定 = 期末未审 + 期末调整 + 期末重分类，其中期末未审 = 期末余额 + 被审计单位重分类 = L）。"""
    prior = parse_num(raw.get("priorUnadjusted"))
    if field == "priorAudited":
        return prior + parse_num(raw.get("priorAje")) + parse_num(raw.get("priorRje"))
    balance = prior + parse_num(raw.get("periodIncrease")) - parse_num(raw.get("periodDecrease"))
    if field == "endBalance":
        return balance
    return balance + parse_num(raw.get("entityReclass")) + parse_num(raw.get("endAje")) + parse_num(raw.get("endRje"))


def row_value_records(wp_id: Any, rows: list[dict[str, Any]]) -> list[Record]:
    """D5-2 明细逐行的期初审定 / 期末余额 / 期末审定；值从原始行按 :func:`recalc_row` 同式现算。

    键 ``D5-2-rows:{rowId}:{明细字段}``；rowId 缺失或重复的行不记（键不唯一，同 D1 ``customer_records``），
    合计与按类别汇总照常含这些行。
    """
    out: list[Record] = []
    seen: set[str] = set()
    for model_row in rows:
        row_id = str(model_row.get("rowId") or "").strip()
        if not row_id or row_id in seen:
            continue
        seen.add(row_id)
        raw = model_row.get("raw") if isinstance(model_row.get("raw"), Mapping) else {}
        name = str(model_row.get("name") or "").strip() or "未命名明细"
        for field, label, rule, inputs_spec in _ROW_VALUE_FIELDS:
            value = round(_row_field_value(field, raw), 2)
            parts = [_atom("WP_ROW", f"D5-2 明细表 · {name} · {_ROW_FIELD_LABELS.get(src, src)}",
                           round(parse_num(raw.get(src)), 2), _key(wp_id, m.DETAIL_ITEM, row_id, src))
                     for src, _name in inputs_spec]
            out.append((_key(wp_id, m.DETAIL_ITEM, row_id, field), value, parts,
                        f"D5-2 明细表 · {name} · {label}", rule))
    return out


def _change_records(wp_id: Any, rows: list[Mapping[str, Any]], head: str) -> list[Record]:
    """D5-1 审定表各行变动额 / 变动率（spec d-cycle-formula-second-tier-closure 任务 2A，照 D3 ``d3_value_sources`` 先例）。

    变动额 = 期末审定 − 期初审定，逐行、0 也写（页面 ``fromTotals.changeAmount = calcChangeAmount`` 每行都显示）；
    变动率 = 变动额 ÷ 期初审定（D 循环模板口径 ``calcTemplateChangeRate`` = :func:`template_change_rate`，
    期初为 0、期末为正取 100%，期初、期末都为 0 或期末为负算不出 ⇒ 不记，禁记 0 冒充 0%）。
    键 ``D5-adj:{rowKey}:change[/-rate]``（行段同 :func:`class_value_sources.seg`，D5 区为空只写 rowKey）。
    """
    out: list[Record] = []
    for c in rows:
        row_key = str(c["rowKey"])
        prior = round(float(c["prior"]["audited"]), 2)
        current = round(float(c["current"]["audited"]), 2)
        base = f"{head} · {c['label']}"
        change = round(current - prior, 2)
        change_parts = [
            _atom("WP_ROW", "期末审定", current, _key(wp_id, ADJ_ITEM, row_key, "current-aud")),
            _atom("WP_ROW", "期初审定", prior, _key(wp_id, ADJ_ITEM, row_key, "prior-aud")),
        ]
        out.append((_key(wp_id, ADJ_ITEM, row_key, "change"), change,
                    change_parts, f"{base} · 变动额", "变动额 = 期末审定 − 期初审定"))
        rate = template_change_rate(prior, current)
        if rate is not None:
            out.append((_key(wp_id, ADJ_ITEM, row_key, "change-rate"), round(rate, 4),
                        [_atom("WP_ROW", "变动额", change, _key(wp_id, ADJ_ITEM, row_key, "change")),
                         change_parts[1]],
                        f"{base} · 变动率",
                        "变动率 = 变动额 ÷ 期初审定；期初为 0、期末为正时取 100%，期初、期末都为 0 或期末为负时不计算"))
    return out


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
        out += row_value_records(wp_id, rows)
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
    # 变动额 / 变动率（任务 2A）：页面 ``fromTotals`` 对类别行 / OCI 行 / 小计 / 公允价值合计每行都显示，
    # 写入方同批补记（试算平衡表数 / 差异数两行不是审定表模型行，不记；小计 / 公允价值合计的 totals
    # 没有 rowKey / label ⇒ 行段照 total_records 用的 subtotal / fv-total 字面量，显示名同 total_records）
    out += _change_records(wp_id, [*model["rows"], model["oci"]], "D5-1 审定表 · 按类别")
    out += _change_records(wp_id, [{"rowKey": "subtotal", "label": "小计", **sub}], "D5-1 审定表 · 小计")
    out += _change_records(wp_id, [{"rowKey": "fv-total", "label": "应收款项融资公允价值合计",
                                    **model["fairValueTotal"]}], "D5-1 审定表 · 公允价值合计")
    return out
