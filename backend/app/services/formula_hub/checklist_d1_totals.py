"""D1 检查表合计的来源记录（spec formula-center-generalization-and-coverage C9 B 类）。

主模块 :mod:`checklist_value_sources` 的伴生模块（行数门禁拆分），由 ``records(…, "D1")`` 懒加载调用。每个值与
页面同口径（逐函数对照前端，口径写在各函数说明里）；表里一行都没有 ⇒ 不记（宁缺勿造），有行的全零也记。

* D1-9 贴息：``useD1InterestCheck`` 合计行（``buildTotalRow`` Σ 票面 / 应计利息 / 账面利息 / 差异）、
  ``differenceCount``（差异 ≠ 0 的行数）、``maxDifference``（最大 |差异|）；全部行参与（页面不跳过行）；
* D1-15 ECL：``calculateGrandTotal(组合合计, 单项合计)``（应计提 / 期末坏账准备账面余额 / 差异逐列）；
* D1-16 转回核销：``reversalTotalE`` / ``reversalTotalF`` / ``writeoffTotalC``；
* D1-8 贴现背书：``discountTotal``（贴现区全部行 Σ 汇票金额）、``discountNotDerecognizedTotal``（贴现区非合计行
  中「是否终止确认」≠ 是）、``endorsedTransferTotal``（背书区非合计行）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.checklist_value_sources import (
    ROUND_AMOUNT,
    _amount_atom,
    _atom,
    d1_interest_values,
)
from app.services.formula_hub.checklist_aggregates import _field_label, _rows_of  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.js_compat import parse_num

Record = tuple[str, float, list[dict[str, Any]], str, str]

INTEREST_ITEM = "D1-interest-rows"
ECL_ITEMS = ("D1-ecl-portfolio-rows", "D1-ecl-individual-rows")  # calculateGrandTotal(组合, 单项) 的相加次序
ECL_TOTAL = "D1-ecl-total"
REVERSAL_ITEM, WRITEOFF_ITEM = "D1-writeoff-reversal-rows", "D1-writeoff-writeoff-rows"
WRITEOFF_TOTAL = "D1-writeoff-total"
DISCOUNT_ITEM, TRANSFER_ITEM = "D1-endorse-discount-rows", "D1-endorse-transfer-rows"
ENDORSE_TOTAL = "D1-endorse-total"
AGGREGATE_ROW = "_aggregate"


def _rec(wp_id: Any, item: str, field: str, value: float, inputs: list[dict[str, Any]], table: str,
         rule: str) -> Record:
    return (wp_value_key(wp_id, item, AGGREGATE_ROW, field), value, inputs,
            f"{table} · {_field_label(item, field)}", rule)


def _sum(values: list[float]) -> float:
    total = 0.0
    for v in values:  # calcSubtotal / reduce：从 0 起依次相加
        total = total + v
    return total


def interest_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    rows = _rows_of(responses, INTEREST_ITEM)
    if not rows:
        return []
    vals = [d1_interest_values(r) for r in rows]
    face, booked = _sum([v[0] for v in vals]), _sum([v[2] for v in vals])
    calculated, diffs = _sum([v[4] for v in vals]), [v[5] for v in vals]
    table, n = "D1-9 贴息测算 · 合计", len(rows)
    return [
        _rec(wp_id, INTEREST_ITEM, "noteAmountTotal", round(face, ROUND_AMOUNT),
             [_amount_atom("WP_ROW", f"{n} 行票面金额合计", face)], table, "Σ 各行票面金额"),
        _rec(wp_id, INTEREST_ITEM, "interestTotal", round(calculated, ROUND_AMOUNT),
             [_amount_atom("WP_ROW", f"{n} 行应计贴现利息合计", calculated)], table, "Σ 各行应计贴现利息"),
        _rec(wp_id, INTEREST_ITEM, "bookInterestTotal", round(booked, ROUND_AMOUNT),
             [_amount_atom("WP_ROW", f"{n} 行账面贴现利息合计", booked)], table, "Σ 各行账面贴现利息"),
        _rec(wp_id, INTEREST_ITEM, "differenceTotal", round(_sum(diffs), ROUND_AMOUNT),
             [_amount_atom("WP_ROW", f"{n} 行差异合计", _sum(diffs))], table, "Σ 各行差异"),
        _rec(wp_id, INTEREST_ITEM, "diffCount", float(sum(1 for d in diffs if d != 0)),
             [_atom("WP_ROW", "参与统计的行数", n)], table, "差异不为 0 的行数"),
        _rec(wp_id, INTEREST_ITEM, "maxAbsDiff", round(max((abs(d) for d in diffs), default=0.0), ROUND_AMOUNT),
             [_atom("WP_ROW", "参与统计的行数", n)], table, "各行差异绝对值的最大值"),
    ]


def ecl_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    sums: dict[str, list[float]] = {"shouldProvision": [], "actualProvision": [], "difference": []}
    present = False
    for item in ECL_ITEMS:
        rows = _rows_of(responses, item)
        present = present or bool(rows)
        should = _sum([parse_num(r.get("balance")) * parse_num(r.get("lossRate")) for r in rows])
        actual = _sum([parse_num(r.get("actualProvision")) for r in rows])
        diff = _sum([parse_num(r.get("balance")) * parse_num(r.get("lossRate")) - parse_num(r.get("actualProvision"))
                     for r in rows])
        for k, v in (("shouldProvision", should), ("actualProvision", actual), ("difference", diff)):
            sums[k].append(v)
    if not present:
        return []
    table = "D1-15 坏账准备测试 · 合计"
    names = {"shouldProvision": "应计提", "actualProvision": "期末坏账准备账面余额", "difference": "差异"}
    return [_rec(wp_id, ECL_TOTAL, k, round(v[0] + v[1], ROUND_AMOUNT),
                 [_amount_atom("WP_ROW", f"组合计提合计 · {names[k]}", v[0]),
                  _amount_atom("WP_ROW", f"单项计提合计 · {names[k]}", v[1])], table, "组合合计 + 单项合计")
            for k, v in sums.items()]


def writeoff_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    reversal, writeoff = _rows_of(responses, REVERSAL_ITEM), _rows_of(responses, WRITEOFF_ITEM)
    if not reversal and not writeoff:
        return []
    table = "D1-16 转回核销检查 · 合计"
    values = (("reversalTotal", reversal, "reversalAmount", "Σ 转回区收回或转回金额"),
              ("priorProvisionTotal", reversal, "priorProvisionAmount", "Σ 转回区转回前累计已计提"),
              ("writeoffTotal", writeoff, "writeoffAmount", "Σ 核销区核销金额"))
    out = []
    for field, rows, col, rule in values:
        total = _sum([parse_num(r.get(col)) for r in rows])
        out.append(_rec(wp_id, WRITEOFF_TOTAL, field, round(total, ROUND_AMOUNT),
                        [_amount_atom("WP_ROW", f"{len(rows)} 行合计", total)], table, rule))
    return out


def endorse_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    discount, transfer = _rows_of(responses, DISCOUNT_ITEM), _rows_of(responses, TRANSFER_ITEM)
    if not discount and not transfer:
        return []
    table = "D1-8 贴现背书明细 · 合计"
    not_derecognized = [r for r in discount if r.get("rowType") != "summary" and r.get("isDerecognized") != "是"]
    endorsed = [r for r in transfer if r.get("rowType") != "summary"]
    values = (("discountTotal", discount, "Σ 贴现区汇票金额"),
              ("discountNotDerecognized", not_derecognized, "Σ 贴现区未终止确认的汇票金额"),
              ("endorseTransferTotal", endorsed, "背书区各行汇票金额相加"))
    out = []
    for field, rows, rule in values:
        total = _sum([parse_num(r.get("billAmount")) for r in rows])
        out.append(_rec(wp_id, ENDORSE_TOTAL, field, round(total, ROUND_AMOUNT),
                        [_amount_atom("WP_ROW", f"{len(rows)} 行汇票金额合计", total)], table, rule))
    return out


def d1_total_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    from app.services.formula_hub.checklist_d1_details import d1_detail_records  # 伴生模块（D1-10/11/13/15 明细计算）

    return (interest_records(wp_id, responses) + ecl_records(wp_id, responses)
            + writeoff_records(wp_id, responses) + endorse_records(wp_id, responses)
            + d1_detail_records(wp_id, responses))
