"""F2 存货「检查表值来源」（2026-12-12，F2 公式管理收口）。

与 D 循环不同，F2 没有审定表行同步（审定表由前端读时现算），所以本模块只做一件事：
把检查表**派生值**（页面 computed、库里不存）按前端权威实现重算后入值来源库，让公式管理
「数据链路 / 值来源」能回答「F2-47 应计提跌价是怎么算出来的」。

三张表（逐行，口径逐函数对照前端，不是另起算法）：

* F2-47 跌价准备测试（``F2-47-rows`` = ``{products:[…]}``，旧版为裸数组）——
  ``useF2ImpairmentTestFormulas.enrichImpairmentProduct``：
  有效售价 = 合同价>0 ? 合同价 : 市场价；毛收入 = 有效售价 × 数量；
  销售费用 / 相关税费 = 手填>0 ? 手填 : (费率>0 且 售价>0 且 数量>0 ? 毛收入 × 费率÷100 : 0)；
  NRV = 毛收入 − 至完工成本 − 销售费用 − 相关税费；应计提跌价 = MAX(0, 账面成本 − NRV)；
  审定金额 = 账面成本 − 应计提；应补提 = MAX(0, 应计提 − 账面已计提)；应转回 = MAX(0, 账面已计提 − 应计提)；
* F2-48 长库龄 / 呆滞存货（``F2-48-rows``）—— ``enrichObsoleteItem``：结存金额 = 数量 × 单价；
* F2-3~F2-8 存货明细（``F2-N-rows``）—— ``useF2DetailSheet.enrichRow``：
  期末金额 = 期初 + 增加 − 减少；期末数量同式（三项数量全 0 视为该表无数量列，不记）；
  期末单价 = 数量≠0 ? 期末金额 ÷ 期末数量 : 0（模板 ``IF(数量=0,0,金额/数量)``）。

口径铁律同 :mod:`checklist_value_sources`：宁缺勿造（空白行 / 非有限数不记）、合计行跳过、
金额 round 2 位、比率不涉及。行结构演进导致 compute 抛错 ⇒ 跳过该行。
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：必须先加载主模块再加载伴生模块（checklist_aggregates ⇄ checklist_value_sources 互相依赖，
#    主模块在「中部」才 import 伴生模块；先 import 伴生模块会撞上 partially initialized），不要重排这三行
from app.services.formula_hub.checklist_value_sources import ROUND_AMOUNT, _amount_atom  # isort: skip
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _emit,
    _is_summary_row,
    _row_id,
    _row_label,
)
from app.services.formula_push.js_compat import parse_num

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

IMPAIRMENT_ITEM = "F2-47-rows"
OBSOLETE_ITEM = "F2-48-rows"
#: 走通用明细表（F2DetailSheet.vue / useF2DetailSheet）的 sheet，行 JSON 键 = ``{sheet}-rows``
DETAIL_SHEETS: tuple[str, ...] = ("F2-3", "F2-4", "F2-5", "F2-6", "F2-7", "F2-8")


def detail_item(sheet: str) -> str:
    return f"{sheet}-rows"


def prune_items() -> list[str]:
    """本记录器拥有的检查表条目（``checklist_value_sources.prune_prefixes`` 用）。"""
    return [IMPAIRMENT_ITEM, OBSOLETE_ITEM, *(detail_item(s) for s in DETAIL_SHEETS)]


# ── 行读取（兼容裸数组与 {products:[…]} 两种形状）───────────────────────────────


def _rows(responses: Mapping[str, Any], item: str, nested: str | None = None) -> list[Mapping[str, Any]]:
    raw = responses.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return []
    if nested:
        # 只认 {nested:[…]} 新形状。旧版裸数组的字段名是旧 schema（前端 migrateImpairmentSheet 会迁移并重写），
        # 按新字段名硬算会得到错值 ⇒ 宁缺勿造，等页面迁移后再记
        parsed = parsed.get(nested) if isinstance(parsed, Mapping) else None
    if not isinstance(parsed, list):
        return []
    return [r for r in parsed if isinstance(r, Mapping)]


def _num(row: Mapping[str, Any], key: str) -> float:
    return parse_num(row.get(key))


def _r(value: float) -> float:
    return round(value, ROUND_AMOUNT)


# ── F2-47 跌价准备测试 ─────────────────────────────────────────────────────────


def _is_blank_product(row: Mapping[str, Any]) -> bool:
    """尚未录入的空白样本行（``isBlankProduct`` 的数值子集：这些字段全 0 ⇒ 没有可算的东西）。"""
    return not any(_num(row, k) for k in (
        "qty", "bookCost", "pricePreContract", "priceContract", "completionCost",
        "sellingExpense", "relatedTax", "bookedProvision"))


def _resolve_cost(row: Mapping[str, Any], manual_key: str, rate_key: str, unit_price: float) -> float:
    """``resolveSellingExpense`` / ``resolveRelatedTax``：手填>0 取手填，否则按费率 × 毛收入。"""
    manual = _num(row, manual_key)
    if manual > 0:
        return manual
    rate, qty = _num(row, rate_key), _num(row, "qty")
    if rate > 0 and unit_price > 0 and qty > 0:
        return unit_price * qty * (rate / 100)
    return 0.0


def compute_f2_impairment(row: Mapping[str, Any]) -> Computed:
    qty, book_cost = _num(row, "qty"), _num(row, "bookCost")
    contract, market = _num(row, "priceContract"), _num(row, "pricePreContract")
    unit_price = contract if contract > 0 else market
    gross = unit_price * qty
    selling = _resolve_cost(row, "sellingExpense", "sellingExpenseRate", unit_price)
    tax = _resolve_cost(row, "relatedTax", "taxRate", unit_price)
    completion = _num(row, "completionCost")
    nrv = gross - completion - selling - tax
    required = max(0.0, book_cost - nrv)
    audited = book_cost - required
    booked = _num(row, "bookedProvision")
    additional = max(0.0, required - booked)
    reversal = max(0.0, booked - required)
    return [
        ("effectiveUnitPrice", _r(unit_price), [
            _amount_atom("WP_ROW", "合同价 priceContract", contract),
            _amount_atom("WP_ROW", "市场价 pricePreContract", market),
        ]),
        ("nrv", _r(nrv), [
            _amount_atom("WP_ROW", "毛收入 = 有效售价 × 数量", gross),
            _amount_atom("WP_ROW", "至完工成本 completionCost", completion),
            _amount_atom("WP_ROW", "销售费用", selling),
            _amount_atom("WP_ROW", "相关税费", tax),
        ]),
        ("requiredProvision", _r(required), [
            _amount_atom("WP_ROW", "账面成本 bookCost", book_cost),
            _amount_atom("WP_ROW", "可变现净值 nrv", nrv),
        ]),
        ("auditedAmount", _r(audited), [
            _amount_atom("WP_ROW", "账面成本 bookCost", book_cost),
            _amount_atom("WP_ROW", "应计提跌价 requiredProvision", required),
        ]),
        ("additionalProvision", _r(additional), [
            _amount_atom("WP_ROW", "应计提跌价 requiredProvision", required),
            _amount_atom("WP_ROW", "账面已计提 bookedProvision", booked),
        ]),
        ("reversal", _r(reversal), [
            _amount_atom("WP_ROW", "账面已计提 bookedProvision", booked),
            _amount_atom("WP_ROW", "应计提跌价 requiredProvision", required),
        ]),
    ]


# ── F2-48 长库龄 / 呆滞存货 ────────────────────────────────────────────────────


def compute_f2_obsolete(row: Mapping[str, Any]) -> Computed:
    qty, price = _num(row, "qty"), _num(row, "unitPrice")
    return [("endingAmount", _r(qty * price), [
        _amount_atom("WP_ROW", "结存数量 qty", qty),
        _amount_atom("WP_ROW", "结存单价 unitPrice", price),
    ])]


# ── F2-3~8 存货明细 ────────────────────────────────────────────────────────────


def _is_blank_detail(row: Mapping[str, Any]) -> bool:
    return not any(_num(row, k) for k in (
        "openingAmt", "increaseAmt", "decreaseAmt", "openingQty", "increaseQty", "decreaseQty"))


def compute_f2_detail(row: Mapping[str, Any]) -> Computed:
    opening, increase, decrease = _num(row, "openingAmt"), _num(row, "increaseAmt"), _num(row, "decreaseAmt")
    closing_amt = opening + increase - decrease
    out: Computed = [("closingAmt", _r(closing_amt), [
        _amount_atom("WP_ROW", "期初金额 openingAmt", opening),
        _amount_atom("WP_ROW", "本期增加 increaseAmt", increase),
        _amount_atom("WP_ROW", "本期减少 decreaseAmt", decrease),
    ])]
    o_q, i_q, d_q = _num(row, "openingQty"), _num(row, "increaseQty"), _num(row, "decreaseQty")
    if o_q or i_q or d_q:  # 三项数量全 0 ⇒ 无数量列的表，数量与单价都不适用
        closing_qty = o_q + i_q - d_q
        out.append(("closingQty", _r(closing_qty), [
            _amount_atom("WP_ROW", "期初数量 openingQty", o_q),
            _amount_atom("WP_ROW", "本期增加数量 increaseQty", i_q),
            _amount_atom("WP_ROW", "本期减少数量 decreaseQty", d_q),
        ]))
        unit_price = 0.0 if closing_qty == 0 else closing_amt / closing_qty  # 模板 IF(数量=0,0,金额/数量)
        out.append(("unitPrice", _r(unit_price), [
            _amount_atom("WP_ROW", "期末金额 closingAmt", closing_amt),
            _amount_atom("WP_ROW", "期末数量 closingQty", closing_qty),
        ]))
    return out


# ── 对外入口 ───────────────────────────────────────────────────────────────────


def _emit_rows(wp_id: Any, rows: list[Mapping[str, Any]], item: str, label: str, label_field: str,
               compute, skip=None) -> list[Record]:
    out: list[Record] = []
    for row in rows:
        if _is_summary_row(row) or (skip and skip(row)):
            continue
        row_id = _row_id(row)
        if not row_id:
            continue  # 无主键 ⇒ 键不唯一，不记
        try:
            computed = compute(row)
        except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
            logger.debug("F2 检查表行重算失败 %s/%s: %s", item, row_id, exc)
            continue
        out.extend(_emit(wp_id, item, label, _row_label(row, label_field, row_id), row_id, computed))
    return out


def records_f2(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 F2 底稿检查表的来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    out += _emit_rows(wp_id, _rows(responses, IMPAIRMENT_ITEM, "products"), IMPAIRMENT_ITEM,
                      "F2-47 跌价准备测试", "itemName", compute_f2_impairment, skip=_is_blank_product)
    out += _emit_rows(wp_id, _rows(responses, OBSOLETE_ITEM), OBSOLETE_ITEM,
                      "F2-48 长库龄/呆滞存货", "itemName", compute_f2_obsolete,
                      skip=lambda r: not (_num(r, "qty") or _num(r, "unitPrice")))
    for sheet in DETAIL_SHEETS:
        out += _emit_rows(wp_id, _rows(responses, detail_item(sheet)), detail_item(sheet),
                          f"{sheet} 存货明细", "itemName", compute_f2_detail, skip=_is_blank_detail)
    return out


#: 注册表统一入口名（:mod:`f_cycle_registry`）；``records_f2`` 保留作为历史名
records = records_f2
