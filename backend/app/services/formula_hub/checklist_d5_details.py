"""D5 检查表派生值入值来源的伴生模块（spec d-cycle-formula-second-tier-closure 任务 2A，2026-12-17）。

``checklist_value_sources.py`` 逼近 800 行门 ⇒ D5 检查表层的聚合记录放本模块，:func:`records` 由
``checklist_value_sources.records()`` 的 D5 分支懒加载调用（伴生模块反向依赖主模块、同
``checklist_d6_details`` / ``d3_checklist_records`` 样板）；:func:`prune_items` 供 ``prune_prefixes``。

产出（与前端同口径，宁缺勿造——缺字段 / 除零 / 无行 ⇒ 不记）：

* D5-4 公允价值合计 ``_aggregate:fairValue`` = Σ 各行 ``fairValue``（页面 ``useD5FairValue.totalRow``
  ``calcSubtotal(rows.map(r => r.fairValue))``，元数据 ``d5-4.fair-value-total``）。行上的 ``fairValue``
  是前端 ``recalcFairValueRow`` 写回的持久化列（normalizeRow 保留、persistRows 整行落库）⇒ 直接求和，
  不重算也不读审定表模型的公允价值合计（那是「小计 − OCI 变动」另一口径，条目 ``d5-1.fair-value-total``
  已由 ``d5_linkage_parts`` 记录）。没有行 ⇒ 不记（不造 0 合计空壳）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.checklist_value_sources import (  # isort: skip —— 先主模块后伴生
    ROUND_AMOUNT,
    Record,
    _amount_atom,
)
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _is_summary_row,
    _rows_of,
)
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key

FAIR_VALUE_ITEM = "D5-4-rows"


def _aggregate_d5_fair_value_total(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D5-4 公允价值合计（页面合计行「公允价值合计」与 ``useD5CrossSheet.fairValueTotal.current`` 同式）。"""
    rows = [r for r in _rows_of(responses, FAIR_VALUE_ITEM) if not _is_summary_row(r)]
    if not rows:
        return []
    total = round(sum(parse_num(r.get("fairValue")) for r in rows), ROUND_AMOUNT)
    return [(wp_value_key(wp_id, FAIR_VALUE_ITEM, "_aggregate", "fairValue"), total,
             [_amount_atom("WP_ROW", "公允价值合计", total)],
             "D5-4 公允价值测算 · 公允价值合计", "Σ 各行公允价值")]


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D5 检查表层聚合记录；没有对应数据 ⇒ []。"""
    return _aggregate_d5_fair_value_total(wp_id, responses)


def prune_items() -> list[str]:
    """本模块拥有的条目（挂 ``prune_prefixes`` D5 分支）。D5-4-rows 逐行键已由 SPECS 通用分派覆盖。"""
    return []