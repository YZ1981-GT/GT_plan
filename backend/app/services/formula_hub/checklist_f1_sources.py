"""F1 预付账款「检查表值来源」（范式同 :mod:`checklist_f2_sources` / :mod:`checklist_f3_sources`）。

三张表（逐行，口径逐函数对照前端，不是另起算法）：

* F1-2 明细表（``F1-det-rows``，``useF1Detail.recalcRowFormulas``，借方科目，3 期账龄）：
  H 期初审定 = E + F + G；O 期末余额 = **E** + M − N（🔴 以期初**未审**起算，不是期初审定 H，模板权威）；
  Q 期末未审 = O + P（P=被审计单位重分类）；X 期末审定 = Q + V + W（🔴 含 P，模板 X 列已修成 =Q+V+W）；
* F1-6 关联方（``F1-rp-rows``，``useF1RelatedParty.recalcRelatedPartyRow``）：
  期末 = 期初 + 借方 − 贷方；账面价值 = 期末 − 坏账准备；
* F1-7 长期预付（``F1-lt-rows``，``useF1LongTerm.recalcLongTermRow``）：审定余额 = 期末余额 − 坏账准备。

合计 / 核对 / 账龄占比 / 账龄校验是页面现算的元数据行（rowId 形如 ``__subtotal__``），不持久化；若偶有落库一律跳过。
口径铁律同 :mod:`checklist_value_sources`：空白行不记，金额 round 2 位（JS 同款舍入）。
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
    _row_id,
    _row_label,
)
from app.services.formula_hub.f_cycle_common import js_round2 as _r
from app.services.formula_push.js_compat import parse_num

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

DETAIL_ITEM = "F1-det-rows"
RELATED_ITEM = "F1-rp-rows"
LONGTERM_ITEM = "F1-lt-rows"


def prune_items() -> list[str]:
    return [DETAIL_ITEM, RELATED_ITEM, LONGTERM_ITEM]


def _num(row: Mapping[str, Any], *keys: str) -> float:
    """``parseNum(raw.a ?? raw.b)``：按顺序取第一个非 None 的键（前端旧字段名回退）。"""
    for key in keys:
        if row.get(key) is not None:
            return parse_num(row.get(key))
    return 0.0


# ── F1-2 明细表 ────────────────────────────────────────────────────────────────


def compute_f1_detail(row: Mapping[str, Any]) -> Computed:
    e, f, g = _num(row, "priorUnadjusted"), _num(row, "priorAdjustment"), _num(row, "priorReclass")
    m, n, p = _num(row, "debit"), _num(row, "credit"), _num(row, "entityReclass")
    v, w = _num(row, "endAje"), _num(row, "endRje")
    h = e + f + g
    o = e + m - n          # 🔴 以期初未审 E 起算
    q = o + p
    x = q + v + w          # 🔴 含被审计单位重分类 P（经 Q）
    return [
        ("priorAudited", _r(h), [
            _amount_atom("WP_ROW", "期初未审数 priorUnadjusted", e),
            _amount_atom("WP_ROW", "期初账项调整 priorAdjustment", f),
            _amount_atom("WP_ROW", "期初重分类调整 priorReclass", g),
        ]),
        ("endBalance", _r(o), [
            _amount_atom("WP_ROW", "期初未审数 priorUnadjusted", e),
            _amount_atom("WP_ROW", "借方发生 debit", m),
            _amount_atom("WP_ROW", "贷方发生 credit", n),
        ]),
        ("endUnadjusted", _r(q), [
            _amount_atom("WP_ROW", "期末余额 endBalance", o),
            _amount_atom("WP_ROW", "被审计单位重分类 entityReclass", p),
        ]),
        ("endAudited", _r(x), [
            _amount_atom("WP_ROW", "期末未审数 endUnadjusted", q),
            _amount_atom("WP_ROW", "账项调整 endAje", v),
            _amount_atom("WP_ROW", "重分类调整 endRje", w),
        ]),
    ]


def _is_blank_detail(row: Mapping[str, Any]) -> bool:
    return not (str(row.get("customerName") or "").strip() or any(_num(row, k) for k in (
        "priorUnadjusted", "priorAdjustment", "priorReclass", "debit", "credit",
        "entityReclass", "endAje", "endRje")))


# ── F1-6 关联方 ────────────────────────────────────────────────────────────────


def compute_f1_related(row: Mapping[str, Any]) -> Computed:
    prior, debit, credit = _num(row, "priorBalance"), _num(row, "debit"), _num(row, "credit")
    bad = _num(row, "badDebt", "badDebtProvision")
    end = prior + debit - credit
    return [
        ("endBalance", _r(end), [
            _amount_atom("WP_ROW", "期初余额 priorBalance", prior),
            _amount_atom("WP_ROW", "借方发生额 debit", debit),
            _amount_atom("WP_ROW", "贷方发生额 credit", credit),
        ]),
        ("bookValue", _r(end - bad), [
            _amount_atom("WP_ROW", "期末余额 endBalance", end),
            _amount_atom("WP_ROW", "坏账准备 badDebt", bad),
        ]),
    ]


def _is_blank_related(row: Mapping[str, Any]) -> bool:
    name = str(row.get("partyName") or row.get("customerName") or "").strip()
    return not (name or any(_num(row, *k) for k in (
        ("priorBalance",), ("debit",), ("credit",), ("badDebt", "badDebtProvision"))))


# ── F1-7 长期预付 ──────────────────────────────────────────────────────────────


def compute_f1_longterm(row: Mapping[str, Any]) -> Computed:
    end, bad = _num(row, "endBalance"), _num(row, "badDebtProvision")
    return [("auditedBalance", _r(end - bad), [
        _amount_atom("WP_ROW", "期末余额 endBalance", end),
        _amount_atom("WP_ROW", "坏账准备 badDebtProvision", bad),
    ])]


def _is_blank_longterm(row: Mapping[str, Any]) -> bool:
    return not (str(row.get("customerName") or "").strip()
                or _num(row, "endBalance") or _num(row, "badDebtProvision"))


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
    """组一张 F1 底稿检查表的来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    plan = (
        (DETAIL_ITEM, "F1-2 预付明细", "customerName", compute_f1_detail, _is_blank_detail),
        (RELATED_ITEM, "F1-6 关联方检查", "partyName", compute_f1_related, _is_blank_related),
        (LONGTERM_ITEM, "F1-7 长期预付", "customerName", compute_f1_longterm, _is_blank_longterm),
    )
    for item, label, label_field, compute, blank in plan:
        for row in _rows(responses, item):
            row_id = _row_id(row)
            # 页面元数据行（__subtotal__ 等）与合计行偶有落库 ⇒ 跳过；空白行不记
            if not row_id or row_id.startswith("__") or _is_summary_row(row) or blank(row):
                continue
            try:
                computed = compute(row)
            except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
                logger.debug("F1 检查表行重算失败 %s/%s: %s", item, row_id, exc)
                continue
            out.extend(_emit(wp_id, item, label, _row_label(row, label_field, row_id), row_id, computed))
    return out
