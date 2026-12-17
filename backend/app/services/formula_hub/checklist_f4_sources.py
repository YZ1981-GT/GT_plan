"""F4 应付账款「检查表值来源」（范式同 :mod:`checklist_f1_sources` / :mod:`checklist_f2_sources`）。

对账表见 ``tmp_f_cycle_spec/W1_RECONCILE.md``（2026-12-17 现扫，逐条核过前端 STORAGE_KEY 与 persist 链）。
四张表（逐行，口径逐函数对照前端权威实现，不是另起算法）：

* F4-2 明细表（``F4-2-rows``，前端落库的是 ``computeF4DetailRow`` enrich 后整行，后端仍按
  stored 字段独立重算，读取回退链同 ``migrateF4DetailRows``）：
  期初审定 = 期初未审 + 期初AJE + 期初RJE；
  期末余额 = **期初未审** + 贷方 − 借方（🔴 贷方科目方向、以期初未审 E 起算而非期初审定 H，
  ``calcCreditBalance`` + 源表 K 列注释）；
  期末未审 = 期末余额 + 被审计单位重分类；期末审定 = 期末未审 + 期末AJE + 期末RJE。
* F4-1 审定表两分类（``F4-1-adj-nature-rows`` / ``F4-1-adj-aging-rows``，存 stored 原始行，
  行主键字段是 ``rowKey``）：只记期初审定（= 期初未审 + AJE + RJE）；
  🔴 期末三列在 F4-2 有数据时被页面明细聚合覆盖（closingFromDetail），后端不复现聚合 ⇒ 期末段
  不记值，波次 2 的 f4.cross_check 直接读两表 responses 现算（容差 0.005）。
* F4-6 关联方（``F4-6-rows``，存 enrich 快照）：期末余额 = 期初 + 本期贷方 − 本期借方
  （``calcCreditBalance``，与 F4-2 K 同式）；集中度是全表分母的行级聚合，不记。
* F4-9 供应商融资（``F4-9-rows``，存 stored 原始行）：差异 = 融资金额 − 本期采购金额
  （``calcF4FinancingDifference``，前端唯一显式 round 2 处，js_round2 同式）。

不记的表：F4-3 调整分录（无逐行派生值，勾稽直接读 responses）、F4-5 长期挂账（联动行页面显示值
被 F4-2 覆盖，复现归集成本高收益低）、F4-4/7/8（跨表现算）。
合计行不落库（F4-2 页面合计 rowId='subtotal' 从不 persist；F4-1 合计 rowKey 同），偶有落库一律跳过。
口径铁律同 :mod:`checklist_value_sources`：空白行（全部金额字段为 0）不记、金额 round 2 位（JS 同款舍入）。
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块（理由见 checklist_f2_sources 文件头），不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom  # isort: skip
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _emit,
    _is_summary_row,
    _row_label,
)
from app.services.formula_hub.f_cycle_common import js_round2 as _r
from app.services.formula_push.js_compat import parse_num

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

DETAIL_ITEM = "F4-2-rows"
NATURE_ITEM = "F4-1-adj-nature-rows"
AGING_ITEM = "F4-1-adj-aging-rows"
RELATED_ITEM = "F4-6-rows"
FINANCING_ITEM = "F4-9-rows"


def prune_items() -> list[str]:
    return [DETAIL_ITEM, NATURE_ITEM, AGING_ITEM, RELATED_ITEM, FINANCING_ITEM]


def _num(row: Mapping[str, Any], *keys: str) -> float:
    """按顺序取第一个非 None 的键（前端旧字段名回退链，migrate* 同构）。"""
    for key in keys:
        if row.get(key) is not None:
            return parse_num(row.get(key))
    return 0.0


def _row_id_any(row: Mapping[str, Any]) -> str:
    """行主键：明细/关联方/融资用 ``rowId``，审定表两分类用 ``rowKey``。"""
    for field in ("rowId", "id", "rowKey"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# ── F4-2 明细表 ────────────────────────────────────────────────────────────────


def compute_f4_detail(row: Mapping[str, Any]) -> Computed:
    opening_unadj = _num(row, "openingUnadjusted", "openingAdjusted")
    opening_aje = _num(row, "openingAje")
    opening_rje = _num(row, "openingRje")
    debit = _num(row, "currentDebit", "debit")
    credit = _num(row, "currentCredit", "credit")
    entity_reclass = _num(row, "entityReclassification")
    closing_aje = _num(row, "closingAje", "ajeAdjustment", "aje")
    closing_rje = _num(row, "closingRje", "rjeReclassification", "rje")
    opening_adjusted = opening_unadj + opening_aje + opening_rje
    closing_balance = opening_unadj + credit - debit      # 🔴 贷方科目方向、以期初未审起算
    closing_unadjusted = closing_balance + entity_reclass
    closing_adjusted = closing_unadjusted + closing_aje + closing_rje
    return [
        ("openingAudited", _r(opening_adjusted), [
            _amount_atom("WP_ROW", "期初未审数", opening_unadj),
            _amount_atom("WP_ROW", "期初账项调整", opening_aje),
            _amount_atom("WP_ROW", "期初重分类调整", opening_rje),
        ]),
        ("closingBalance", _r(closing_balance), [
            _amount_atom("WP_ROW", "期初未审数", opening_unadj),
            _amount_atom("WP_ROW", "本期贷方发生", credit),
            _amount_atom("WP_ROW", "本期借方发生", debit),
        ]),
        ("closingUnadjusted", _r(closing_unadjusted), [
            _amount_atom("WP_ROW", "期末余额", closing_balance),
            _amount_atom("WP_ROW", "被审计单位重分类", entity_reclass),
        ]),
        ("closingAudited", _r(closing_adjusted), [
            _amount_atom("WP_ROW", "期末未审数", closing_unadjusted),
            _amount_atom("WP_ROW", "账项调整", closing_aje),
            _amount_atom("WP_ROW", "重分类调整", closing_rje),
        ]),
    ]


_DETAIL_AMOUNT_KEYS = (
    ("openingUnadjusted", "openingAdjusted"), ("openingAje",), ("openingRje",),
    ("currentDebit", "debit"), ("currentCredit", "credit"), ("entityReclassification",),
    ("closingAje", "ajeAdjustment", "aje"), ("closingRje", "rjeReclassification", "rje"),
)


def _is_blank_detail(row: Mapping[str, Any]) -> bool:
    return not any(_num(row, *keys) for keys in _DETAIL_AMOUNT_KEYS)


# ── F4-1 审定表两分类 ──────────────────────────────────────────────────────────


def compute_f4_adjudication(row: Mapping[str, Any]) -> Computed:
    opening_unadj = _num(row, "openingUnadjusted")
    opening_aje = _num(row, "openingAje")
    opening_rje = _num(row, "openingRje")
    return [("openingAdjusted", _r(opening_unadj + opening_aje + opening_rje), [
        _amount_atom("WP_ROW", "期初未审数", opening_unadj),
        _amount_atom("WP_ROW", "期初账项调整", opening_aje),
        _amount_atom("WP_ROW", "期初重分类调整", opening_rje),
    ])]


_ADJ_AMOUNT_KEYS = (("openingUnadjusted",), ("openingAje",), ("openingRje",),
                    ("closingUnadjusted",), ("closingAje",), ("closingRje",))


def _is_blank_adj(row: Mapping[str, Any]) -> bool:
    return not any(_num(row, *keys) for keys in _ADJ_AMOUNT_KEYS)


# ── F4-6 关联方 ────────────────────────────────────────────────────────────────


def compute_f4_related(row: Mapping[str, Any]) -> Computed:
    opening = _num(row, "openingBalance")
    debit = _num(row, "currentDebit")
    credit = _num(row, "currentCredit")
    return [("closingBalance", _r(opening + credit - debit), [
        _amount_atom("WP_ROW", "期初余额", opening),
        _amount_atom("WP_ROW", "本期贷方发生额", credit),
        _amount_atom("WP_ROW", "本期借方发生额", debit),
    ])]


def _is_blank_related(row: Mapping[str, Any]) -> bool:
    return not any(_num(row, key) for key in ("openingBalance", "currentDebit", "currentCredit"))


# ── F4-9 供应商融资 ────────────────────────────────────────────────────────────


def compute_f4_financing(row: Mapping[str, Any]) -> Computed:
    financing = _num(row, "financingAmount", "amount")
    purchase = _num(row, "purchaseAmount")
    difference = financing - purchase
    return [("difference", _r(difference), [
        _amount_atom("WP_ROW", "融资金额", financing),
        _amount_atom("WP_ROW", "本期采购金额", purchase),
    ])]


def _is_blank_financing(row: Mapping[str, Any]) -> bool:
    return not (_num(row, "financingAmount", "amount") or _num(row, "purchaseAmount")
                or _num(row, "loanBalance"))


# ── 对外入口 ───────────────────────────────────────────────────────────────────


def _rows(responses: Mapping[str, Any], item: str) -> list[Mapping[str, Any]]:
    raw = responses.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return []
    return [r for r in parsed if isinstance(r, Mapping)] if isinstance(parsed, list) else []


def records(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 F4 底稿检查表的来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    plan = (
        (DETAIL_ITEM, "F4-2 应付明细", "creditor", compute_f4_detail, _is_blank_detail),
        (NATURE_ITEM, "F4-1 审定表（按性质）", "label", compute_f4_adjudication, _is_blank_adj),
        (AGING_ITEM, "F4-1 审定表（按账龄）", "label", compute_f4_adjudication, _is_blank_adj),
        (RELATED_ITEM, "F4-6 关联方检查", "partyName", compute_f4_related, _is_blank_related),
        (FINANCING_ITEM, "F4-9 供应商融资检查", "supplierName", compute_f4_financing, _is_blank_financing),
    )
    for item, label, label_field, compute, blank in plan:
        for row in _rows(responses, item):
            row_id = _row_id_any(row)
            # 页面元数据行（__subtotal__ 等）与合计行偶有落库 ⇒ 跳过；空白行不记
            if not row_id or row_id.startswith("__") or _is_summary_row(row) or blank(row):
                continue
            try:
                computed = compute(row)
            except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
                logger.debug("F4 检查表行重算失败 %s/%s: %s", item, row_id, exc)
                continue
            out.extend(_emit(wp_id, item, label, _row_label(row, label_field, row_id), row_id, computed))
    return out