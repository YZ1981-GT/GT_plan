"""D7 合同负债：审定表 D7-1 各值的来源记录（spec d5-d6-d7-formula-hub-linkage §3；D3 ``d3_value_sources`` 同款）。

附注 八、39 / 五、39 合计 → D7-1 按性质合计 → 各性质行 → D7-2 明细按款项性质汇总 → D7-2 明细合计 → 试算表 2205；
按账龄 → D7-2 各行审定账龄。值键见 :mod:`class_value_sources`（审定表段 ``D7-adj``）。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import class_value_sources as cv
from app.services.formula_hub import d7_adjudication as m
from app.services.formula_hub.d2_value_sources import Record

ADJ_ITEM = "D7-adj"


def _labels() -> cv.Labels:
    from app.services.formula_hub.d7_detail_seed import report_text

    return cv.Labels(detail="D7-2", adjudication="D7-1", account="2205", adj_item=ADJ_ITEM, class_label="款项性质",
                     seed_text=report_text)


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
