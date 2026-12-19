"""D1 检查表明细计算的来源记录（2026-12-15：D1-10 / D1-11 / D1-13 检查比例 / D1-15 从 D1-4 取数）。

主模块 :mod:`checklist_value_sources` 的伴生模块（与 :mod:`checklist_d1_totals` 同型），由 ``records(…, "D1")`` 经
``checklist_d1_totals.d1_total_records`` 调用。计算一律取 :mod:`d1_extra_checks`（勾稽同一份实现），口径逐函数对照页面：

* D1-10：``sumAmount`` = Σ 金额（``useD1InventoryCount``）；
* D1-11：逐行期末余额 = 期初 + 借方 − 贷方、账面价值 = 期末余额 − 坏账准备，合计行七列 Σ（``useD1RelatedPartyCheck``）；
* D1-13 检查比例：检查金额 ÷ D1-2 账面金额，保留 4 位，账面 = 0 不记（``d1InspectionRatios``）；
* D1-15 从 D1-4 取数：按债务人名匹配到的 D1-4 行期末审定（``pullFromD1_4``，即点按钮时会填进 ④ 的数）。

表里一行都没有 ⇒ 不记（宁缺勿造）；有行的全零也记。
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.checklist_value_sources import ROUND_AMOUNT, _amount_atom, _atom
from app.services.formula_hub.checklist_aggregates import _emit, _field_label, _row_id  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub import d1_extra_checks as x
from app.services.formula_hub.value_provenance import wp_value_key

Record = tuple[str, float, list[dict[str, Any]], str, str]

AGGREGATE_ROW = "_aggregate"
VOUCHING_ITEM = "D1-sampling-vouching-rows"
SPECIFIC_ITEM = "D1-sampling-specific-samples"
#: 本伴生模块新拥有的条目（并入主模块 ``prune_prefixes`` 的 D1 清单）；D1-13 / D1-15 的键落在已登记的条目下
PRUNE_ITEMS = (x.INVENTORY_ITEM, x.RP_ITEM)
RATIO_FIELDS = (("debit", "debitInspectionRatio", "本期借方"), ("credit", "creditInspectionRatio", "本期贷方"),
                ("ending", "endingInspectionRatio", "期末余额"))
_RP_TABLE = "D1-11 关联方票据检查"


def _js_round(value: float, digits: int) -> float:
    """``Math.round(x * 10^n) / 10^n``。非有限（入参或 ``x*10^n`` 溢出为 ±inf）不记。

    与 ``_records_from`` 的「宁缺勿造：NaN / ±∞ 不记」同口径。🔴 溢出可能发生在 ``value * scale`` 这一步
    （checked/book 是有限大数、乘 10^4 后超 float 上限 ⇒ inf），``math.floor(inf)`` 抛 ``OverflowError``；
    入参有限也要在乘法后再判一次（2026-12-16 D1-13 反例：subnormal 分母把商推到 1.8e304）。"""
    if not math.isfinite(value):
        return math.nan
    scale = 10 ** digits
    scaled = value * scale
    if not math.isfinite(scaled):
        return math.nan
    return math.floor(scaled + 0.5) / scale


def inventory_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    rows = x.rows_of(responses, x.INVENTORY_ITEM)
    if not rows:
        return []
    total = x.inventory_total(rows)
    return [(wp_value_key(wp_id, x.INVENTORY_ITEM, AGGREGATE_ROW, "sumAmount"), round(total, ROUND_AMOUNT),
             [_amount_atom("WP_ROW", f"{len(rows)} 行监盘金额合计", total)],
             f"D1-10 票据监盘 · {_field_label(x.INVENTORY_ITEM, 'sumAmount')}", "Σ 各行金额")]


def related_party_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    rows = x.rows_of(responses, x.RP_ITEM)
    if not rows:
        return []
    out: list[Record] = []
    for raw in rows:
        row_id = _row_id(raw)
        if not row_id:
            continue  # 无主键 ⇒ 键不唯一，不记
        r = x.related_party_row(raw)
        closing_ref = wp_value_key(wp_id, x.RP_ITEM, row_id, "closingBalance")
        out += _emit(wp_id, x.RP_ITEM, _RP_TABLE, x.m._js_str(raw.get("partyName")).strip() or row_id, row_id, [
            ("closingBalance", round(r["closingBalance"], ROUND_AMOUNT), [
                _amount_atom("WP_ROW", "期初余额（+）", r["openingBalance"]),
                _amount_atom("WP_ROW", "借方发生额（+）", r["debitOccurrence"]),
                _amount_atom("WP_ROW", "贷方发生额（−）", r["creditOccurrence"])]),
            ("bookValue", round(r["bookValue"], ROUND_AMOUNT), [
                _amount_atom("WP_ROW", "期末余额（+）", r["closingBalance"], closing_ref),
                _amount_atom("WP_ROW", "坏账准备（−）", r["badDebtProvision"])]),
        ])
    totals = x.related_party_totals(rows)
    for field in x.RP_COLUMNS:
        out.append((wp_value_key(wp_id, x.RP_ITEM, AGGREGATE_ROW, field), round(totals[field], ROUND_AMOUNT),
                    [_amount_atom("WP_ROW", f"{len(rows)} 行合计", totals[field])],
                    f"{_RP_TABLE} · 合计 · {_field_label(x.RP_ITEM, field)}", "各行合计（行内先按公式重算）"))
    return out


def inspection_ratio_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    vouching, specific = x.rows_of(responses, VOUCHING_ITEM), x.rows_of(responses, SPECIFIC_ITEM)
    if not vouching and not specific:
        return []
    checked = {"debit": x._sum(x.cross_num(r.get("amount")) for r in vouching),
               "credit": x._sum(x.cross_num(r.get("creditAmount")) for r in vouching),
               "ending": x._sum(x.cross_num(r.get("amount")) for r in specific)}
    book_of = x.category_grand_total(responses)
    books = {"debit": ("本期增加", book_of["increase"], None),
             "credit": ("本期减少", book_of["decrease"], None),
             "ending": ("期末审定", book_of["currentAudited"],
                        wp_value_key(wp_id, "D1-cat-rows", AGGREGATE_ROW, "current-aud"))}
    out: list[Record] = []
    for key, field, direction in RATIO_FIELDS:
        book_name, book, ref = books[key]
        if book == 0:
            continue  # 模板 G = IF(E=0, "", …)：账面为 0 时为空
        ratio = _js_round(checked[key] / book, 4)
        if not math.isfinite(ratio):
            continue  # 宁缺勿造：账面极小 / 检查额极大把比例推到溢出 ⇒ 不记（与 _records_from 同口径）
        out.append((wp_value_key(wp_id, VOUCHING_ITEM, AGGREGATE_ROW, field), ratio, [
            _amount_atom("WP_ROW", f"{direction}检查金额", checked[key]),
            _amount_atom("CROSS_SHEET", f"D1-2 合计{book_name}", book, ref)],
            f"D1-13 凭证检查 · {_field_label(VOUCHING_ITEM, field)}",
            f"{direction}检查金额 ÷ D1-2 合计{book_name}，保留 4 位"))
    return out


def pull_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D1-15 两张表逐行：按债务人名匹配到的 D1-4 同区行期末审定（匹配不到 / 债务人为空的行不记）。"""
    pairs = (("D1-ecl-portfolio-rows", "D1-bd-portfolio-rows", "D1-15 组合计提"),
             ("D1-ecl-individual-rows", "D1-bd-individual-rows", "D1-15 单项计提"))
    out: list[Record] = []
    for ecl_item, d14_item, table in pairs:
        d14 = x.d14_rows_for_match(responses, d14_item)
        if not d14:
            continue
        for raw in x.rows_of(responses, ecl_item):
            row_id = _row_id(raw)
            hit = x.find_d14_match(d14, raw.get("debtor")) if row_id else None
            if hit is None:
                continue
            label, d14_row, value = hit
            ref = wp_value_key(wp_id, d14_item, d14_row, "current-aud") if d14_row else None
            out += _emit(wp_id, ecl_item, table, x.m._js_str(raw.get("debtor")).strip() or row_id, row_id, [
                ("pulledFromD14", round(value, ROUND_AMOUNT),
                 [_atom("CROSS_SHEET", f"D1-4 「{label}」期末审定", round(value, ROUND_AMOUNT), ref)])])
    return out


def d1_detail_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    return (inventory_records(wp_id, responses) + related_party_records(wp_id, responses)
            + inspection_ratio_records(wp_id, responses) + pull_records(wp_id, responses))
