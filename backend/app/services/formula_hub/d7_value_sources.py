"""D7 合同负债：审定表 D7-1 各值的来源记录（spec d5-d6-d7-formula-hub-linkage §3；D3 ``d3_value_sources`` 同款）。

附注 八、39 / 五、39 合计 → D7-1 按性质合计 → 各性质行 → D7-2 明细按款项性质汇总 → D7-2 明细合计 → 试算表 2205；
按账龄 → D7-2 各行审定账龄。值键见 :mod:`class_value_sources`（审定表段 ``D7-adj``）。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import class_value_sources as cv
from app.services.formula_hub import d7_adjudication as m
from app.services.formula_hub.d2_value_sources import Record, _atom, _key
from app.services.formula_push.js_compat import parse_num

ADJ_ITEM = "D7-adj"


def _labels() -> cv.Labels:
    from app.services.formula_hub.d7_detail_seed import report_text

    return cv.Labels(detail="D7-2", adjudication="D7-1", account="2205", adj_item=ADJ_ITEM, class_label="款项性质",
                     seed_text=report_text)


#: 明细逐行记录的字段：(明细字段, 显示名, 计算口径)，输入分量 = 同式里的加项列。
#: 🔴 值一律从原始行按 :func:`d7_detail_seed.recalc_row` 同式现算，不读模型行的派生列
#: （``class_model.detail_rows`` 映射的 H / T 来自原始行录入值，页面 recalcRow 每行重算覆盖；
#: 模型行没有期末余额列的独立可信来源——同 D5 教训「取模型列会全 0」，见 ``d5_linkage_parts._ROW_VALUE_FIELDS``）。
#: 贷方科目公式链（前端 ``useD7Detail.recalcRow``）：
#: 期初审定 = 期初未审 + 账项调整 + 重分类调整；期末余额 = 期初未审 + 贷方发生 − 借方发生；
#: 期末未审 = 期末余额 + 被审计单位重分类；期末审定 = 期末未审 + 账项调整 + 重分类调整。
_ROW_VALUE_FIELDS: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
    ("priorAudited", "期初审定", "期初未审 + 账项调整 + 重分类调整",
     (("priorUnadjusted", "期初未审"), ("priorAje", "账项调整"), ("priorRje", "重分类调整"))),
    ("endBalance", "期末余额", "期初未审 + 贷方发生 − 借方发生",
     (("priorUnadjusted", "期初未审"), ("creditAmount", "贷方发生"), ("debitAmount", "借方发生"))),
    ("endAudited", "期末审定", "期末未审 + 账项调整 + 重分类调整",
     (("endUnadjusted", "期末未审"), ("endAje", "账项调整"), ("endRje", "重分类调整"))),
)
_ROW_FIELD_LABELS = {"priorUnadjusted": "期初未审", "priorAje": "账项调整", "priorRje": "重分类调整",
                     "creditAmount": "贷方发生", "debitAmount": "借方发生",
                     "endUnadjusted": "期末未审", "endAje": "账项调整", "endRje": "重分类调整"}


def _row_field_value(field: str, raw: Mapping[str, Any]) -> float:
    """:func:`d7_detail_seed.recalc_row` 同式里的三个派生值（贷方科目口径，见 :data:`_ROW_VALUE_FIELDS` 注释）。"""
    prior = parse_num(raw.get("priorUnadjusted"))
    if field == "priorAudited":
        return prior + parse_num(raw.get("priorAje")) + parse_num(raw.get("priorRje"))
    balance = prior + parse_num(raw.get("creditAmount")) - parse_num(raw.get("debitAmount"))
    if field == "endBalance":
        return balance
    return balance + parse_num(raw.get("entityReclass")) + parse_num(raw.get("endAje")) + parse_num(raw.get("endRje"))


def row_value_records(wp_id: Any, rows: list[dict[str, Any]]) -> list[Record]:
    """D7-2 明细逐行的期初审定 / 期末余额 / 期末审定；值从原始行按 :func:`d7_detail_seed.recalc_row` 同式现算。

    键 ``D7-2-rows:{rowId}:{明细字段}``；rowId 缺失或重复的行不记（键不唯一，同 D1 ``customer_records`` /
    D5 ``row_value_records``），合计与按款项性质汇总照常含这些行。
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
            parts = [_atom("WP_ROW", f"D7-2 明细表 · {name} · {_ROW_FIELD_LABELS.get(src, src)}",
                           round(parse_num(raw.get(src)), 2), _key(wp_id, m.DETAIL_ITEM, row_id, src))
                     for src, _name in inputs_spec]
            out.append((_key(wp_id, m.DETAIL_ITEM, row_id, field), value, parts,
                        f"D7-2 明细表 · {name} · {label}", rule))
    return out


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb: Mapping[str, float] | None,
                segments: Sequence[Sequence[Any]], *, seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    labels = _labels()
    model = m.totals_from_remarks(remarks, segments)
    rows = m.detail_rows(remarks.get(m.DETAIL_ITEM))
    classes = [(k, label, label) for k, label in m.NATURE_ROWS]
    out: list[Record] = []
    if rows:
        out += cv.detail_records(wp_id, m.SPEC, labels, rows, tb, seed_report)
        out += cv.class_records(wp_id, m.SPEC, labels, rows, "nature", classes)
        out += cv.aging_records(wp_id, m.SPEC, labels, rows, segments)
        out += row_value_records(wp_id, rows)
    hint = cv.loose_hint(labels, model["unclassified"], "款项性质不在四类")
    nature = model["nature"]
    out += cv.adjudication_records(wp_id, m.SPEC, labels, "nature", "按性质", nature["rows"],
                                   from_detail=lambda _c: model["hasDetail"], loose_hint=hint)
    out += cv.adjudication_records(wp_id, m.SPEC, labels, "nature", "按性质", [nature["deduction"]],
                                   from_detail=lambda _c: False)
    seg_keys = {m.aging_row_key(str(s[0])): str(s[0]) for s in segments}

    def aging_box(c: Mapping[str, Any], period: str) -> tuple[str, str] | None:
        if not model["hasDetail"]:
            return None
        return f"aging-{seg_keys.get(c['rowKey'], c['rowKey'])}", "agingAudited" if period == "current" else "agingPrior"

    out += cv.adjudication_records(wp_id, m.SPEC, labels, "aging", "按账龄", model["aging"]["rows"],
                                   from_detail=lambda _c: False, aging_box=aging_box)
    members = [(f"nature-{c['rowKey']}", c["label"], c["prior"]["audited"], c["current"]["audited"])
               for c in nature["rows"]]
    out += cv.total_records(wp_id, labels, "nature", "按性质小计", nature["subtotal"], members, row_key="subtotal")
    ded = nature["deduction"]
    out += cv.total_records(wp_id, labels, "nature", "合同负债合计", nature["total"],
                            [("nature-subtotal", "小计", nature["subtotal"]["prior"]["audited"],
                              nature["subtotal"]["current"]["audited"]),
                             (f"nature-{ded['rowKey']}", f"{ded['label']}（减）", -ded["prior"]["audited"],
                              -ded["current"]["audited"])], rule="合计 = 小计 − 计入其他非流动负债的合同负债")
    out += cv.total_records(wp_id, labels, "aging", "按账龄合计", model["aging"]["total"],
                            [(f"aging-{c['rowKey']}", c["label"], c["prior"]["audited"], c["current"]["audited"])
                             for c in model["aging"]["rows"]])
    return out
