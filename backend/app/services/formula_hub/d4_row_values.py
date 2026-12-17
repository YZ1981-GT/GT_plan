"""D4 营业收入的检查表层逐行 / 聚合值来源（spec d4-value-coverage-and-gate-closure 任务 2，伴生模块）。

``checklist_value_sources.py`` 行数门 800 顶格 ⇒ D4 批 A/B/C 的写入方全部放本模块，
:func:`records` 由 ``checklist_value_sources.records()`` 的 D4 分支懒加载调用（伴生模块反向依赖主模块、
同 ``d3_checklist_records`` / ``f_cycle_registry`` 样板），:func:`prune_items` 供 ``prune_prefixes``。

权威实现与口径（全部实读前端源码核对，2026-12-16）：

批 A 明细 / 审定链（``checklist_aggregates._d4_revenue_audited`` 同式）：

* ``d4-2.audited-with-adj`` / ``d4-3.audited-with-adj``：逐行审定（D4-2 = Σ``months`` + ``auditAdjustment``；
  D4-3 = ``currentAudited`` 优先，否则未审+调整，同 ``_d4_revenue_audited`` 单行口径）；
* ``d4-2.change-rate``：审定变动率（前端 ``auditedChangeRate``，``calcChangeRate``：(本期−上期)/上期；
  本期=0∧上期=0 → 空；上期=0 → N/A ⇒ 都**不记**，宁缺勿造）；
* ``d4-2`` 本期未审合计（``_aggregate`` 行 ``periodUnadjusted``，Σ各行 1~12 月不含审计调整）：
  D4-14 覆盖率 CROSS_SHEET 原子的追溯目标（此前无写入方、追溯落空，2026-12-17 补记）；
* ``d4-3.proportion``：行审定 ÷ 段合计（前端 ``calcProportion`` 为 ×100 口径；合计 0 ⇒ 不记——页面各占比同为 0
  无信息量）。

🔴 **比率落库口径（2026-12-17 统一）**：凡绑定 ``unit="ratio"`` 的字段一律落**小数比率**
（``_pct_rate``：页面 ×100 百分比 ÷100，同 D3 先例）——前端 ``fmtRecorded`` 对 ratio 显示 ×100，
落 ×100 数值会双乘（50 显示 5000%）。已是小数口径的毛利率族（``marginMonths`` / ``marginTotal`` /
``marginPrior`` / ``grossMargin`` / ``grossMarginRate``）不变。

批 B 分析表（落库 JSON 复算）：

* ``d4-7.margin-months``：``D4-7-monthly`` 的 ``revenue[12]`` / ``cost[12]`` → 逐月 ``(收入−成本)/收入``
  （收入 0 ⇒ 记 0，页面 ``margin`` 同式）；另出全年 ``marginTotal`` / 上期 ``marginPrior``
  （``priorRevenue`` / ``priorCost`` 同式）；
* ``d4-8.gross-margin``：``D4-8-products`` 数组逐产品全年 (Σ收入−Σ成本)/Σ收入（收入 0 ⇒ 0；
  页面合计行 ``curMargin`` 同式）；
* ``d4-9.customer-proportion``：``D4-9-data`` ``current.rows[].amount ÷ totalAmount``（0 ⇒ 记 0，页面同式）；
* ``d4-10.amount-ratio``：``D4-10-data`` ``rows[].amount ÷ totalAmount``（0 ⇒ 0）；
* ``d4-33.gross-margin-rate``：``D4-33-data`` ``bizTypes[]`` 逐类型 (收入−成本)/收入（0 ⇒ 0）。

批 C 检查表：

* ``d4-12.coverage-rate``：Σ``contractAmount`` ÷ :func:`~checklist_aggregates._d4_revenue_audited`
  （收入 ≤0 ⇒ **记 0**，页面口径「收入为 0 时记 0」≠ 不记；封顶 100）；
* ``d4-15.consistency-rate``：``D4-15-items`` ``isConsistent === true`` 计数 ÷ 总数 ×100
  （总数 0 ⇒ 记 0，页面 ``consistencyRate`` 同式；null=未核对不计数）；
* ``d4-16.change-amount``：``D4-16-rows`` ``portsDiff`` / ``taxDiff`` 求和（两字段已随行落库）；
* ``d4-17/18.is-cross-period-*``：逐行直读已落库 ``isCutoff``（true ⇒ 1、false ⇒ 0、null ⇒ 不记；
  design §6.2 判定不重算——截止日在宿主本地，重算会拿默认值猜）；
* ``d4-21.price-diff-rate``：``D4-21-rows`` 逐行现算 (G−H)/H、(G−J)/J（I/K 是模板 FORMULA_MASK 派生列、
  前端 persist 剔除不落库 ⇒ 后端同式现算，同 ``calcPriceDiffRate`` 口径；单价列全空不记）；
* ``d4-21.related-proportion``：Σ``salesAmount`` ÷ 标量键 ``D4-21-revenue-audited``；**缺键不记**（宁缺勿造）；
* ``d4-23.revenue-invoice-diff``：``D4-23-rows`` 逐行 ``diff``（= (主营+其他) − (增值+普票)，落库值）+
  全年合计行 ``_aggregate`` 的 revenue/invoice/diff + ``diffCount``（diff ≠ 0 月份数）；
* ``d4-29.related-count``：``D4-29-customers`` ``fields.isRelated === '是'`` 计数；
* ``d4-29.completion-rate``：Σ已填字段数 ÷ (客户数 × ``CUSTOMER_FIELDS`` 数 28) ×100（页面同式）；
* ``d4-30.interview-count``：``D4-30-customers`` ``customers`` 数组长度；
* ``d4-32.anomaly-count``：``D4-32-groups`` 各组 ``rows[].hasAnomaly === '是'`` 合计；
* ``d4-34.change-amount``：``D4-34-data`` ``rentals[]`` / ``consults[]`` 的 expected/actual 汇总变动
  （前端在行内现算 expected−actual；本表无合计行权威实现，按两桶分别出 expected/actual 与差额）；
* ``d4-35.anomaly-rate``：``D4-35-data`` ``rows[].isAnomalous`` true 计数 ÷ 行数 ×100（行数 0 ⇒ 不记）；
* ``d4-35.coverage-rate``：Σ``checkedAmount`` ÷ ``periodAmount`` ×100（分母 ≤0 ⇒ 不记；
  ``calcCoverageRate`` 页面为 0 时记 0，但本表行级为空无从聚合时不产、与 D4-14 同「无行不记」）。

附注 2 条（分项缺失不记，宁缺勿造）：``note.revenue-disclosure``（``D4-disc-*-tb-balances`` 缓存的
``revenue_6001 + revenue_6051``）、``note.cost-from-tb``（``cost_6401 + cost_6402``）。缓存是快照，
值来源说明写「截至刷新时点」。

🔴 ``CUSTOMER_FIELDS`` 前端现数 **28** 个（useD4CustomerDetail.ts，basic 11 + shareholder 5 + management 4
+ risk 8；文件 docstring「31个」是过期注释）。漂移守卫在 ``test_d4_row_values.py`` 现扫前端源码数 key。
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.services.formula_hub.checklist_value_sources import (
    ROUND_AMOUNT,
    ROUND_RATE,
    Record,
    _amount_atom,
    _atom,
)
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key

__all__ = ["CUSTOMER_FIELDS_COUNT", "PRUNE_ITEMS", "records", "prune_items"]

# 🔴 导入顺序即依赖顺序（同 d4_extra_checks 先例）：checklist_aggregates ↔ checklist_value_sources
# 互相导入，先经 checklist_value_sources 完成初始化后才能 import checklist_aggregates；
# 函数内懒加载（_d4_revenue_audited / _emit 等在 _batch_* 里经模块属性访问）避免模块级环。
#: D4-29 完成率分母的字段数（前端 ``CUSTOMER_FIELDS.length``；守卫现扫前端源码钉住 28）
CUSTOMER_FIELDS_COUNT = 28
#: 前端字段定义源文件（守卫用它现扫 key 数）
FRONTEND_FIELD_SOURCE = ("audit-platform/frontend/src/components/workpaper/composables/"
                         "useD4CustomerDetail.ts")

# ── 条目键（写入方字面量同 d4_value_bindings 的 Binding 登记） ────────────────
ITEM_D4_2 = "D4-2-rows"
ITEM_D4_3 = "D4-3-rows"
ITEM_D4_7 = "D4-7-monthly"
ITEM_D4_8 = "D4-8-products"
ITEM_D4_9 = "D4-9-data"
ITEM_D4_10 = "D4-10-data"
ITEM_D4_12 = "D4-12-contracts-v2"
ITEM_D4_15 = "D4-15-items"
ITEM_D4_16 = "D4-16-rows"
ITEM_D4_17 = "D4-17-rows"
ITEM_D4_18 = "D4-18-rows"
ITEM_D4_21 = "D4-21-rows"
ITEM_D4_21_REV = "D4-21-revenue-audited"
ITEM_D4_23 = "D4-23-rows"
ITEM_D4_29 = "D4-29-customers"
ITEM_D4_30 = "D4-30-customers"
ITEM_D4_32 = "D4-32-groups"
ITEM_D4_33 = "D4-33-data"
ITEM_D4_34 = "D4-34-data"
ITEM_D4_35 = "D4-35-data"
#: 附注披露表的试算表缓存（同 d4_extra_checks._DISC_CACHE_ITEMS）
_DISC_CACHE_ITEMS = ("D4-disc-listed-tb-balances", "D4-disc-soe-tb-balances")

#: prune 前缀（含聚合型；``checklist_value_sources.prune_prefixes`` D4 分支追加）
PRUNE_ITEMS: tuple[str, ...] = (
    ITEM_D4_7, ITEM_D4_8, ITEM_D4_9, ITEM_D4_10, ITEM_D4_12, ITEM_D4_15, ITEM_D4_16,
    ITEM_D4_21, ITEM_D4_21_REV, ITEM_D4_23, ITEM_D4_29, ITEM_D4_30, ITEM_D4_32,
    ITEM_D4_33, ITEM_D4_34, ITEM_D4_35,
    "D4-disc-listed-tb-balances", "D4-disc-soe-tb-balances",
)


def _parse_rows(responses: Mapping[str, Any], item: str) -> list[dict[str, Any]]:
    """条目 → 行数组（裸数组 JSON 或 ``{rows: [...]}`` 对象两种形状都认）。"""
    from app.services.formula_hub.checklist_aggregates import _rows_of, _scalar_mapping

    rows = _rows_of(responses, item)
    if rows:
        return rows
    data = _scalar_mapping(responses, item)
    inner = data.get("rows")
    return [r for r in inner if isinstance(r, Mapping)] if isinstance(inner, list) else []


def _ratio(num: float, den: float) -> float:
    return num / den if den else 0.0


def _rate(value: float) -> float:
    return round(value, ROUND_RATE)


def _pct_rate(percent: float) -> float:
    """页面 ×100 百分比数值 → 平台比率口径（库里存小数，``unit="ratio"`` 显示时 ×100，同 D3 先例）。"""
    return round(percent / 100.0, ROUND_RATE)


def _amount(value: float) -> float:
    return round(value, ROUND_AMOUNT)


# ── 批 A：明细 / 审定链 ───────────────────────────────────────────────────────


def _batch_a(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    from app.services.formula_hub.checklist_aggregates import (
        _emit, _is_summary_row, _row_id, _row_label, _rows_of)

    """D4-2 / D4-3 逐行审定与变动率、占比（口径见模块 docstring）。"""
    out: list[Record] = []
    # D4-2 逐行：审定 = Σmonths + auditAdjustment；上期审定 = priorUnadjusted + priorAdjustment
    rows2 = [r for r in _rows_of(responses, ITEM_D4_2) if not _is_summary_row(r)]
    total2 = 0.0
    for row in rows2:
        rid = _row_id(row)
        if not rid:
            continue
        months = row.get("months")
        period_total = sum(parse_num(m) for m in months) if isinstance(months, list) else 0.0
        adj = parse_num(row.get("auditAdjustment"))
        audited = period_total + adj
        total2 += audited
        prior_unadj = parse_num(row.get("priorUnadjusted"))
        prior_adj = parse_num(row.get("priorAdjustment"))
        prior_audited = prior_unadj + prior_adj
        label = _row_label(row, "product", rid)
        head = f"D4-2 {label}"
        computed = [
            ("auditedWithAdj", _amount(audited), [
                _amount_atom("WP_ROW", "本期未审合计(Σ1~12月)", period_total),
                _amount_atom("WP_ROW", "本期审计调整", adj),
            ]),
            ("priorAudited", _amount(prior_audited), [
                _amount_atom("WP_ROW", "上期未审数", prior_unadj),
                _amount_atom("WP_ROW", "上期审计调整", prior_adj),
            ]),
        ]
        # 变动率：本期=0∧上期=0 → 页面空串；上期=0 → N/A；都无信息量不记（宁缺勿造）
        # 落库口径 = 小数比率（unit="ratio" 显示 ×100，同 D3 先例）
        if not (audited == 0 and prior_audited == 0) and prior_audited != 0:
            computed.append(("auditedChangeRate", _pct_rate((audited - prior_audited) / prior_audited * 100), [
                _amount_atom("WP_ROW", "本期审定", audited),
                _amount_atom("WP_ROW", "上期审定", prior_audited),
            ]))
        out.extend(_emit(wp_id, ITEM_D4_2, "D4-2 主营业务收入明细", label, rid, computed))
    # D4-2 本期未审合计（Σ 1~12 月，不含审计调整）：D4-14 覆盖率 CROSS_SHEET 原子的追溯目标
    # （checklist_aggregates._aggregate_d4_walkthrough 引用 D4-2-rows:_aggregate:periodUnadjusted，
    # 此前无写入方 ⇒ 值来源面板「继续追溯」落空）
    unadj2 = 0.0
    for row in rows2:
        months = row.get("months")
        unadj2 += sum(parse_num(m) for m in months) if isinstance(months, list) else 0.0
    if rows2:
        out.extend(_emit(wp_id, ITEM_D4_2, "D4-2 主营业务收入明细", "本期未审合计", "_aggregate", [
            ("periodUnadjusted", _amount(unadj2), [
                _atom("WP_ROW", "Σ 各行 1~12 月未审数（不含审计调整）", unadj2),
            ]),
        ]))
    # D4-3 逐行：currentAudited 优先（同 _d4_revenue_audited 单行口径）
    rows3 = [r for r in _rows_of(responses, ITEM_D4_3) if not _is_summary_row(r)]
    audited_values: list[float] = []
    for row in rows3:
        rid = _row_id(row)
        if not rid:
            continue
        raw_aud = row.get("currentAudited")
        audited = (parse_num(raw_aud) if raw_aud is not None and raw_aud != ""
                   else parse_num(row.get("currentUnadjusted")) + parse_num(row.get("currentAdjustment")))
        audited_values.append(audited)
        label = _row_label(row, "itemName", rid)
        head = f"D4-3 {label}"
        # 上期审定 = priorUnadjusted + priorAdjustment（页面 StoredOtherRow 只存两段，priorAudited 是
        # auto 列不落库 ⇒ 同式重算；与 D4-2 行同口径）
        prior_audited = parse_num(row.get("priorUnadjusted")) + parse_num(row.get("priorAdjustment"))
        computed = [("auditedWithAdj", _amount(audited), [
            _amount_atom("WP_ROW", "行审定（审定数优先，否则未审+调整）", audited),
        ]), ("priorAudited", _amount(prior_audited), [
            _amount_atom("WP_ROW", "上期未审数", parse_num(row.get("priorUnadjusted"))),
            _amount_atom("WP_ROW", "上期审计调整", parse_num(row.get("priorAdjustment"))),
        ])]
        if not (audited == 0 and prior_audited == 0) and prior_audited != 0:
            computed.append(("auditedChangeRate", _pct_rate((audited - prior_audited) / prior_audited * 100), [
                _amount_atom("WP_ROW", "本期审定", audited),
                _amount_atom("WP_ROW", "上期审定", prior_audited),
            ]))
        out.extend(_emit(wp_id, ITEM_D4_3, "D4-3 其他业务收入明细", label, rid, computed))
    total3 = sum(audited_values)
    # D4-3 逐行占比（分母 = 段审定合计；0 ⇒ 不记，页面各占比同为 0 无信息量）
    # 落库口径 = 小数比率（unit="ratio" 显示 ×100）
    if total3 != 0:
        for audited, row in zip(audited_values, [r for r in rows3 if _row_id(r)]):
            rid = _row_id(row)
            label = _row_label(row, "itemName", rid)
            out.extend(_emit(wp_id, ITEM_D4_3, "D4-3 其他业务收入明细", label, rid, [
                ("proportion", _pct_rate(audited / total3 * 100), [
                    _amount_atom("WP_ROW", "行审定", audited),
                    _amount_atom("WP_ROW", "其他业务合计", total3),
                ]),
            ]))
    return out


# ── 批 B：分析表（落库 JSON 复算） ────────────────────────────────────────────


def _batch_b(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    from app.services.formula_hub.checklist_aggregates import (
        _emit, _row_id, _row_label, _rows_of, _scalar_mapping)

    """D4-7 / 8 / 9 / 10 / 33 分析表派生值。"""
    out: list[Record] = []
    # D4-7 月度毛利：{revenue[12], cost[12], priorRevenue, priorCost}
    monthly = _scalar_mapping(responses, ITEM_D4_7)
    revenue = monthly.get("revenue")
    cost = monthly.get("cost")
    if isinstance(revenue, list) and isinstance(cost, list):
        rev = [parse_num(v) for v in revenue]
        cst = [parse_num(v) for v in cost]
        n = min(len(rev), len(cst))
        for i in range(n):
            # 逐月独立行（row=_agg{i}）：同 field 挤一行会键覆盖只留最后一月
            out.extend(_emit(wp_id, ITEM_D4_7, "D4-7 月度毛利分析", f"{i + 1}月", f"_agg{i}", [
                ("marginMonths", _rate(_ratio(rev[i] - cst[i], rev[i])), [
                    _amount_atom("WP_ROW", f"{i + 1}月收入", rev[i]),
                    _amount_atom("WP_ROW", f"{i + 1}月成本", cst[i]),
                ]),
            ]))
        rev_total = sum(rev)
        cst_total = sum(cst)
        prior_rev = parse_num(monthly.get("priorRevenue"))
        prior_cost = parse_num(monthly.get("priorCost"))
        out.extend(_emit(wp_id, ITEM_D4_7, "D4-7 月度毛利分析", "全年", "_aggregate", [
            ("marginTotal", _rate(_ratio(rev_total - cst_total, rev_total)), [
                _amount_atom("WP_ROW", "全年收入", rev_total),
                _amount_atom("WP_ROW", "全年成本", cst_total),
            ]),
            ("marginPrior", _rate(_ratio(prior_rev - prior_cost, prior_rev)), [
                _amount_atom("WP_ROW", "上期收入", prior_rev),
                _amount_atom("WP_ROW", "上期成本", prior_cost),
            ]),
        ]))
    # D4-8 产品毛利：数组 [{name, months[{revAmt, costAmt}], priorMonths[...]}]
    products = _parse_rows(responses, ITEM_D4_8)
    for row in products:
        rid = _row_id(row)
        if not rid:
            continue
        months = row.get("months")
        prior = row.get("priorMonths")
        rev = sum(parse_num((m or {}).get("revAmt")) for m in months) if isinstance(months, list) else 0.0
        cst = sum(parse_num((m or {}).get("costAmt")) for m in months) if isinstance(months, list) else 0.0
        prior_rev = sum(parse_num((m or {}).get("revAmt")) for m in prior) if isinstance(prior, list) else 0.0
        prior_cst = sum(parse_num((m or {}).get("costAmt")) for m in prior) if isinstance(prior, list) else 0.0
        label = str(row.get("name") or "").strip() or rid
        out.extend(_emit(wp_id, ITEM_D4_8, "D4-8 产品毛利分析", label, rid, [
            ("grossMargin", _rate(_ratio(rev - cst, rev)), [
                _amount_atom("WP_ROW", "全年收入", rev),
                _amount_atom("WP_ROW", "全年成本", cst),
            ]),
            ("priorGrossMargin", _rate(_ratio(prior_rev - prior_cst, prior_rev)), [
                _amount_atom("WP_ROW", "上期收入", prior_rev),
                _amount_atom("WP_ROW", "上期成本", prior_cst),
            ]),
        ]))
    # D4-9 客户占比 / D4-10 金额占比：{current: {rows, totalAmount}} 或 {rows, totalAmount}
    for item, row_label_field, head in ((ITEM_D4_9, "customerName", "D4-9 客户结构"), (ITEM_D4_10, "customerName", "D4-10 客户价格")):
        data = _scalar_mapping(responses, item)
        current = data.get("current") if isinstance(data.get("current"), Mapping) else data
        if not isinstance(current, Mapping):
            continue
        rows = [r for r in current.get("rows", []) if isinstance(r, Mapping)] if isinstance(current.get("rows"), list) else []
        if not rows:
            continue
        total = parse_num(current.get("totalAmount"))
        for i, row in enumerate(rows):
            amount = parse_num(row.get("amount"))
            rid = str(row.get("rowId") or row.get("id") or "").strip() or f"_agg{i}"
            out.extend(_emit(wp_id, item, head, "客户占比", rid, [
                # 页面 calcProportion 是 ×100 百分比口径；落库转小数比率（unit="ratio" 显示 ×100）
                ("customerProportion", _pct_rate(_ratio(amount, total) * 100), [
                    _amount_atom("WP_ROW", "行销售金额", amount),
                    _amount_atom("WP_ROW", "本期销售总额", total),
                ]),
            ]))
    # D4-33 其他业务毛利：{bizTypes: [{id, name}], months: {bizId: [{revenue, cost}×12]}, priorYear: {bizId: {revenue, cost}}}
    data33 = _scalar_mapping(responses, ITEM_D4_33)
    biz_types = data33.get("bizTypes")
    months_map = data33.get("months")
    prior_year = data33.get("priorYear")
    if isinstance(biz_types, list):
        for i, bt in enumerate(biz_types):
            if not isinstance(bt, Mapping):
                continue
            biz_id = str(bt.get("id") or "").strip()
            name = str(bt.get("name") or "").strip() or f"业务类型{i + 1}"
            month_rows = months_map.get(biz_id) if (isinstance(months_map, Mapping) and biz_id) else None
            rev = sum(parse_num((m or {}).get("revenue")) for m in month_rows) if isinstance(month_rows, list) else 0.0
            cst = sum(parse_num((m or {}).get("cost")) for m in month_rows) if isinstance(month_rows, list) else 0.0
            out.extend(_emit(wp_id, ITEM_D4_33, "D4-33 其他业务毛利", name, "_aggregate", [
                ("grossMarginRate", _rate(_ratio(rev - cst, rev)), [
                    _amount_atom("WP_ROW", f"{name} 全年收入", rev),
                    _amount_atom("WP_ROW", f"{name} 全年成本", cst),
                ]),
            ]))
            prior = prior_year.get(biz_id) if (isinstance(prior_year, Mapping) and biz_id) else None
            if isinstance(prior, Mapping):
                prev = parse_num(prior.get("revenue"))
                pcst = parse_num(prior.get("cost"))
                out.extend(_emit(wp_id, ITEM_D4_33, "D4-33 其他业务毛利", f"{name} 上年", "_prior", [
                    ("priorGrossMarginRate", _rate(_ratio(prev - pcst, prev)), [
                        _amount_atom("WP_ROW", f"{name} 上年收入", prev),
                        _amount_atom("WP_ROW", f"{name} 上年成本", pcst),
                    ]),
                ]))
    return out


# ── 批 C：检查表 ─────────────────────────────────────────────────────────────


def _batch_c(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    from app.services.formula_hub.checklist_aggregates import (
        _d4_revenue_audited, _emit, _is_summary_row, _row_id, _row_label,
        _rows_of, _scalar_mapping, _scalar_of)

    """D4-12 / 15 / 16 / 17 / 18 / 21 / 23 / 29 / 30 / 32 / 34 / 35 检查表派生值。"""
    out: list[Record] = []
    # D4-12 覆盖率：ΣcontractAmount ÷ 收入审定合计；分母 ≤0 ⇒ 记 0（页面口径「收入为 0 时记 0」，≠ 不记）
    contracts = [r for r in _rows_of(responses, ITEM_D4_12) if not _is_summary_row(r)]
    if contracts:
        total_contract = sum(parse_num(r.get("contractAmount")) for r in contracts)
        revenue = _d4_revenue_audited(responses)
        coverage = min(total_contract / revenue * 100.0, 100.0) if revenue > 0 else 0.0
        atoms = [_amount_atom("WP_ROW", "已检查合同金额合计", total_contract)]
        if revenue > 0:
            atoms.append(_amount_atom("WP_ROW", "营业收入审定合计", revenue))
        else:
            atoms.append(_atom("HINT", "营业收入审定合计 ≤ 0，按页面口径记 0", "分母≤0"))
        out.extend(_emit(wp_id, ITEM_D4_12, "D4-12 合同检查", "覆盖率", "_aggregate", [
            ("coverageRate", _pct_rate(coverage), atoms)]))
    # D4-15 一致率：isConsistent===true 计数 ÷ 总数 ×100（总数 0 ⇒ 记 0，页面同式；null=未核对不计数）
    items15 = _rows_of(responses, ITEM_D4_15)
    if items15:
        consistent = sum(1 for r in items15 if r.get("isConsistent") is True)
        rate = consistent / len(items15) * 100.0 if items15 else 0.0
        out.extend(_emit(wp_id, ITEM_D4_15, "D4-15 完整性检查", "一致率", "_aggregate", [
            ("consistencyRate", _pct_rate(rate), [
                _atom("WP_ROW", "一致事项数", consistent),
                _atom("WP_ROW", "检查事项总数", len(items15)),
            ])]))
    # D4-16 出口收入变动：portsDiff / taxDiff 求和（已随行落库）
    rows16 = _rows_of(responses, ITEM_D4_16)
    if rows16:
        ports = sum(parse_num(r.get("portsDiff")) for r in rows16)
        tax = sum(parse_num(r.get("taxDiff")) for r in rows16)
        out.extend(_emit(wp_id, ITEM_D4_16, "D4-16 出口收入核对", "差异合计", "_aggregate", [
            ("portsDiffTotal", _amount(ports), [_amount_atom("WP_ROW", "口岸差异合计", ports)]),
            ("taxDiffTotal", _amount(tax), [_amount_atom("WP_ROW", "免抵退税差异合计", tax)]),
        ]))
    # D4-17 / D4-18 跨期布尔：直读落库 isCutoff（true ⇒ 1 / false ⇒ 0 / null ⇒ 不记；不重算）
    for item, meta_id, name in ((ITEM_D4_17, "d4-17.is-cross-period-forward", "D4-17 收入截止测试（账到单据）"),
                                (ITEM_D4_18, "d4-18.is-cross-period-backward", "D4-18 收入截止测试（单据到账）")):
        for row in _rows_of(responses, item):
            rid = _row_id(row)
            if not rid or _is_summary_row(row) or row.get("isCutoff") is None:
                continue
            flag = 1.0 if row.get("isCutoff") else 0.0
            label = _row_label(row, "voucherNo", rid)
            out.extend(_emit(wp_id, item, name, label, rid, [
                ("isCutoff", flag, [_atom("WP_ROW", "跨期判定（页面按截止日现算落库）", "无跨期问题" if flag else "跨期")]),
            ]))
    # D4-21 价格差异率逐行：I/K 列是模板 FORMULA_MASK 派生列、前端 persistRows 显式剔除不落库
    # ⇒ 后端按同式现算 (G−H)/H 与 (G−J)/J，与前端 calcPriceDiffRate 同口径、落库小数比率；
    # 单价列缺失或分母 ≤0 时与页面一致记 0，单价列全空 ⇒ 不记（宁缺勿造）
    rows21 = [r for r in _rows_of(responses, ITEM_D4_21) if not _is_summary_row(r)]
    related_total = 0.0
    for row in rows21:
        rid = _row_id(row)
        if not rid:
            continue
        label = _row_label(row, "customerName", rid)
        related_total += parse_num(row.get("salesAmount"))
        avg = parse_num(row.get("avgPrice"))
        nonrelated = parse_num(row.get("nonrelatedAvgPrice"))
        fair = parse_num(row.get("fairPrice"))
        computed = []
        if avg or nonrelated:
            price_rate = ((avg - nonrelated) / nonrelated) * 100 if nonrelated else 0.0
            computed.append(("priceDiffRate", _pct_rate(price_rate), [
                _amount_atom("WP_ROW", "关联方平均单价", avg),
                _amount_atom("WP_ROW", "非关联方平均单价", nonrelated),
            ]))
        if avg or fair:
            fair_rate = ((avg - fair) / fair) * 100 if fair else 0.0
            computed.append(("fairDiffRate", _pct_rate(fair_rate), [
                _amount_atom("WP_ROW", "关联方平均单价", avg),
                _amount_atom("WP_ROW", "可比公允价格", fair),
            ]))
        if computed:
            out.extend(_emit(wp_id, ITEM_D4_21, "D4-21 关联方价格分析", label, rid, computed))
    # d4-21.related-proportion：ΣsalesAmount ÷ D4-21-revenue-audited（标量键）；缺键不记（宁缺勿造）
    rev_audited_text = _scalar_of(responses.get(ITEM_D4_21_REV))
    rev_audited = parse_num(rev_audited_text) if rev_audited_text not in (None, "") else 0.0
    if rows21 and rev_audited:
        out.extend(_emit(wp_id, ITEM_D4_21, "D4-21 关联方价格分析", "关联销售占比", "_aggregate", [
            ("relatedProportion", _pct_rate(_ratio(related_total, rev_audited) * 100), [
                _amount_atom("WP_ROW", "关联方销售额合计", related_total),
                _amount_atom("WP_ROW", "营业收入审定数", rev_audited),
            ])]))
    # D4-23 发票对比：逐行 diff + 全年合计 + diffCount（diff 已随行落库）
    rows23 = _rows_of(responses, ITEM_D4_23)
    if rows23:
        for row in rows23:
            rid = _row_id(row)
            if not rid:
                continue
            label = _row_label(row, "month", rid)
            out.extend(_emit(wp_id, ITEM_D4_23, "D4-23 收入与发票对比", label, rid, [
                ("diff", _amount(parse_num(row.get("diff"))), [
                    _amount_atom("WP_ROW", "营业收入合计", parse_num(row.get("revenueTotal"))),
                    _amount_atom("WP_ROW", "开票金额合计", parse_num(row.get("invoiceTotal"))),
                ]),
            ]))
        rev_total = sum(parse_num(r.get("revenueTotal")) for r in rows23)
        inv_total = sum(parse_num(r.get("invoiceTotal")) for r in rows23)
        diff_count = sum(1 for r in rows23 if parse_num(r.get("diff")) != 0)
        out.extend(_emit(wp_id, ITEM_D4_23, "D4-23 收入与发票对比", "全年合计", "_aggregate", [
            ("revenueTotal", _amount(rev_total), [_amount_atom("WP_ROW", "收入合计", rev_total)]),
            ("invoiceTotal", _amount(inv_total), [_amount_atom("WP_ROW", "开票合计", inv_total)]),
            ("diff", _amount(rev_total - inv_total), [
                _amount_atom("WP_ROW", "收入合计", rev_total),
                _amount_atom("WP_ROW", "开票合计", inv_total),
            ]),
            ("diffCount", float(diff_count), [_atom("WP_ROW", "差异不为 0 的月份数", diff_count)]),
        ]))
    # D4-29 关联方计数 + 完成率（分母 = 客户数 × 28 字段）
    customers29 = _parse_rows(responses, ITEM_D4_29)
    if customers29:
        related_count = sum(1 for c in customers29
                            if isinstance(c.get("fields"), Mapping) and c["fields"].get("isRelated") == "是")
        filled = 0
        for c in customers29:
            fields = c.get("fields")
            if isinstance(fields, Mapping):
                filled += sum(1 for v in fields.values() if isinstance(v, str) and v.strip())
        total_fields = len(customers29) * CUSTOMER_FIELDS_COUNT
        out.extend(_emit(wp_id, ITEM_D4_29, "D4-29 客户信息检查", "客户检查汇总", "_aggregate", [
            ("relatedCount", float(related_count), [_atom("WP_ROW", "「是否为关联方」为是的客户数", related_count)]),
            ("completionRate", _pct_rate(filled / total_fields * 100 if total_fields else 0), [
                _atom("WP_ROW", "已填字段数", filled),
                _atom("WP_ROW", "字段总数（客户数 × 28）", total_fields),
            ]),
        ]))
    # D4-30 访谈张数 = customers 数组长度
    data30 = _scalar_mapping(responses, ITEM_D4_30)
    customers30 = data30.get("customers")
    if isinstance(customers30, list):
        out.extend(_emit(wp_id, ITEM_D4_30, "D4-30 访谈记录", "访谈张数", "_aggregate", [
            ("interviewCount", float(len(customers30)), [
                _atom("WP_ROW", "已录入访谈记录的客户数", len(customers30)),
            ]),
        ]))
    # D4-32 异常行数 = 各组 rows[].hasAnomaly === '是' 合计
    groups32 = _parse_rows(responses, ITEM_D4_32)
    if groups32:
        anomaly = 0
        for g in groups32:
            rows = g.get("rows")
            if isinstance(rows, list):
                anomaly += sum(1 for r in rows if isinstance(r, Mapping) and r.get("hasAnomaly") == "是")
        out.extend(_emit(wp_id, ITEM_D4_32, "D4-32 资金流水检查", "异常行数", "_aggregate", [
            ("anomalyCount", float(anomaly), [_atom("WP_ROW", "「是否发现异常交易」为是的行数", anomaly)]),
        ]))
    # D4-34 合同变动：rentals[] / consults[] 的 expectedRevenue / actualRevenue / diff 汇总
    data34 = _scalar_mapping(responses, ITEM_D4_34)
    computed34 = []
    for bucket, cname in (("rentals", "租赁"), ("consults", "咨询")):
        rows = data34.get(bucket)
        if not isinstance(rows, list) or not rows:
            continue
        expected = sum(parse_num((r or {}).get("expectedRevenue")) for r in rows if isinstance(r, Mapping))
        actual = sum(parse_num((r or {}).get("actualRevenue")) for r in rows if isinstance(r, Mapping))
        computed34.append((f"{bucket}Expected", _amount(expected), [_amount_atom("WP_ROW", f"{cname}应计收入合计", expected)]))
        computed34.append((f"{bucket}Actual", _amount(actual), [_amount_atom("WP_ROW", f"{cname}实计收入合计", actual)]))
        computed34.append((f"{bucket}Diff", _amount(actual - expected), [
            _amount_atom("WP_ROW", f"{cname}实计收入", actual),
            _amount_atom("WP_ROW", f"{cname}应计收入", expected),
        ]))
    if computed34:
        out.extend(_emit(wp_id, ITEM_D4_34, "D4-34 其他收入合同检查", "合同变动汇总", "_aggregate", computed34))
    # D4-35 异常率 / 覆盖率（行字段 amount / isAnomalous==='是'，前端 totalChecked/anomalyCount 同式）
    data35 = _scalar_mapping(responses, ITEM_D4_35)
    rows35 = data35.get("rows")
    if isinstance(rows35, list) and rows35:
        anomaly35 = sum(1 for r in rows35 if isinstance(r, Mapping) and r.get("isAnomalous") == "是")
        computed35 = [("anomalyRate", _pct_rate(anomaly35 / len(rows35) * 100.0), [
            _atom("WP_ROW", "异常笔数", anomaly35),
            _atom("WP_ROW", "已检查笔数", len(rows35)),
        ])]
        period = parse_num(data35.get("periodAmount"))
        checked = sum(parse_num((r or {}).get("amount")) for r in rows35 if isinstance(r, Mapping))
        if period > 0:
            computed35.append(("coverageRate", _pct_rate(min(checked / period * 100.0, 100.0)), [
                _amount_atom("WP_ROW", "检查金额合计", checked),
                _amount_atom("WP_ROW", "本期发生额", period),
            ]))
        out.extend(_emit(wp_id, ITEM_D4_35, "D4-35 其他收入检查", "检查汇总", "_aggregate", computed35))
    return out


# ── 附注 2 条 ────────────────────────────────────────────────────────────────


def _json_obj_of(responses: Mapping[str, Any], item: str) -> dict[str, Any]:
    raw = responses.get(item)
    if isinstance(raw, Mapping):
        remark = raw.get("remark")
    else:
        remark = raw
    if not isinstance(remark, str) or not remark.strip():
        return {}
    try:
        parsed = json.loads(remark)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _batch_note(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    from app.services.formula_hub.checklist_aggregates import _emit

    """附注披露收入 / 成本（试算表缓存快照；分项缺失不记，宁缺勿造）。

    两张披露表（上市 / 国企）同一份缓存、任一可用即用；两条元数据 id
    （``note.revenue-disclosure`` / ``note.cost-from-tb``）共用缓存条目的键，
    记录层按字段各出一行（绑定层各取各 field）。
    """
    out: list[Record] = []
    for cache in _DISC_CACHE_ITEMS:
        obj = _json_obj_of(responses, cache)
        if "revenue_6001" not in obj or "revenue_6051" not in obj:
            continue
        rev = parse_num(obj.get("revenue_6001")) + parse_num(obj.get("revenue_6051"))
        out.extend(_emit(wp_id, cache, "附注披露（试算表缓存，截至刷新时点）", "收入披露", "_aggregate", [
            ("revenueDisclosure", _amount(rev), [
                _amount_atom("CROSS_SHEET", "主营业务收入(6001)", parse_num(obj.get("revenue_6001"))),
                _amount_atom("CROSS_SHEET", "其他业务收入(6051)", parse_num(obj.get("revenue_6051"))),
            ]),
        ]))
        if "cost_6401" in obj and "cost_6402" in obj:
            cost = parse_num(obj.get("cost_6401")) + parse_num(obj.get("cost_6402"))
            out.extend(_emit(wp_id, cache, "附注披露（试算表缓存，截至刷新时点）", "成本披露", "_aggregate", [
                ("costFromTb", _amount(cost), [
                    _amount_atom("CROSS_SHEET", "主营业务成本(6401)", parse_num(obj.get("cost_6401"))),
                    _amount_atom("CROSS_SHEET", "其他业务成本(6402)", parse_num(obj.get("cost_6402"))),
                ]),
            ]))
        break  # 两表同一份数据，取到一份即可
    return out


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D4 批 A/B/C + 附注的全部来源记录（``checklist_value_sources.records`` D4 分支懒加载调用）。"""
    out: list[Record] = []
    out.extend(_batch_a(wp_id, responses))
    out.extend(_batch_b(wp_id, responses))
    out.extend(_batch_c(wp_id, responses))
    out.extend(_batch_note(wp_id, responses))
    return out


def prune_items() -> list[str]:
    """本模块拥有的键前缀（``prune_prefixes`` D4 分支追加）。"""
    return list(PRUNE_ITEMS)
