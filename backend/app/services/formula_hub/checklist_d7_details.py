"""D7 检查表派生值入值来源的伴生模块（spec d-cycle-formula-second-tier-closure 任务 3，2026-12-17）。

``checklist_value_sources.py`` 逼近 800 行门 ⇒ D7 检查表层的聚合记录放本模块，:func:`records` 由
``checklist_value_sources.records()`` 的 D7 分支懒加载调用（伴生模块反向依赖主模块、同
``checklist_d5_details`` / ``checklist_d6_details`` 样板）。

产出（与前端同口径，宁缺勿造——无行 / 段配置读不到 ⇒ 不记）：

* D7-4 借 / 贷方发生额分拆行合计 ``_aggregate:rowSum`` = Σ ``amount``（页面 ``useD7Analysis``
  ``calcSubtotal(rows.map(r => r.amount))``，勾稽 ``d7.debit/credit_split_diff`` 的同源分量）。
  无行不记（total 由公式管理刷新写入、rows 由页面落库，两侧独立）。
* D7-5 期末余额合计 / 至审计日结转合计 ``_aggregate:endBalance`` / ``auditDateTransfer`` = Σ 各行
  （页面 ``useD7LongTerm.totalRow`` 的 ``calcSubtotal`` 同式；条目 ``d7-5.subtotal`` 取期末余额合计）。
* D7-5 ↔ D7-2 超 1 年合计 ``_aggregate:overOneYear`` = Σ 明细行「账龄超 1 年段」期末审定
  （页面 ``useD7LongTerm.d72LongTermTotal``：段按项目账龄配置取 dayFrom ≥ 366 的 key，不硬编码；
  段配置读不到 ⇒ 不记。条目 ``d7-5.d72-long-term-total`` 的对照值）。
* D7-5 处置结论分组计数 ``_aggregate:disposal:<结论>``（页面 ``disposalSummary`` 同式：结论非空的行
  按结论文本计数；结论是自由文本 ⇒ 计数键带结论后缀、不进固定字段名表；一行都不带结论 ⇒ 不产出）。
  条目 ``d7-5.disposal-summary`` 保留页面现算展示（绑定形状无法固定登记，见 ``d7_value_bindings``
  REALTIME 理由）；:func:`disposal_summary_row` 只定「代表值怎么选」的口径，供将来接绑定时共用。
* D7-4 前 10 名集中度 ``D7-4-concentration:_aggregate:value`` = Σ 期末审定前 10 明细行 ÷ 全部明细行
  期末审定合计（页面 ``useD7Analysis.top10Concentration`` 同式：降序取前 10、并列取原序在前——
  ``Array.prototype.sort`` 稳定排序；分母 0 / 无明细 ⇒ 不记）。条目 ``d7-4.top10-concentration``
  绑到本键（``unit="ratio"``）；``d7-4.high-concentration`` 是「集中度 > 50%」的文字判定
  ⇒ 不建独立键，理由引用集中度值（宁缺勿造）。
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
    _rows_of,
)
from app.services.formula_hub.formula_meta import meta_name
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key

DEBIT_SPLIT_ITEM = "D7-4-debit-rows"
CREDIT_SPLIT_ITEM = "D7-4-credit-rows"
LONG_TERM_ITEM = "D7-5-rows"
DETAIL_ITEM = "D7-2-rows"
CONCENTRATION_ITEM = "D7-4-concentration"
SUBJECT = "D7"
#: 账龄超 1 年的段判定阈值（天）：dayFrom ≥ 366（前端 ``useD7LongTerm.OVER_ONE_YEAR_DAY_FROM`` 同值）
_OVER_ONE_YEAR_DAY_FROM = 366
#: 前 10 名集中度取前几名（页面 ``topNByField(detailRows, 'endAudited', 10)`` 同值）
_TOP_N = 10


def _split_sum_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-4 借 / 贷方分拆行合计（页面 ``calcSubtotal(rows.map(r => r.amount))`` 同式）。"""
    out: list[Record] = []
    for item, side in ((DEBIT_SPLIT_ITEM, "借方"), (CREDIT_SPLIT_ITEM, "贷方")):
        rows = _rows_of(responses, item)
        if not rows:
            continue  # 无行不记（宁缺勿造，不造 0 合计空壳）
        total = round(sum(parse_num(r.get("amount")) for r in rows), ROUND_AMOUNT)
        out.append((wp_value_key(wp_id, item, "_aggregate", "rowSum"), total,
                    [_amount_atom("WP_ROW", f"{side}发生额分拆行合计", total)],
                    f"D7-4 借贷分拆 · {side}发生额分拆行合计", "Σ 各行金额"))
    return out


def _long_term_total_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-5 期末余额合计 / 至审计日结转合计（页面 ``totalRow`` 同式）。"""
    rows = _rows_of(responses, LONG_TERM_ITEM)
    if not rows:
        return []
    end_balance = round(sum(parse_num(r.get("endBalance")) for r in rows), ROUND_AMOUNT)
    transfer = round(sum(parse_num(r.get("auditDateTransfer")) for r in rows), ROUND_AMOUNT)
    return [
        (wp_value_key(wp_id, LONG_TERM_ITEM, "_aggregate", "endBalance"), end_balance,
         [_amount_atom("WP_ROW", "期末余额合计", end_balance)],
         "D7-5 长期未结转余额 · 期末余额合计", "Σ 各行期末余额"),
        (wp_value_key(wp_id, LONG_TERM_ITEM, "_aggregate", "auditDateTransfer"), transfer,
         [_amount_atom("WP_ROW", "至审计日结转合计", transfer)],
         "D7-5 长期未结转余额 · 至审计日结转合计", "Σ 各行至审计日结转金额"),
    ]


def _over_one_year_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-5 ↔ D7-2 超 1 年合计（页面 ``d72LongTermTotal``：Σ 明细行 dayFrom ≥ 366 段的期末审定）。

    段配置读不到（``aging_config_service`` 异常）⇒ 不记；明细有行但一段都不超 1 年 ⇒ 合计 0 照记
    （与页面 ``d72LongTermTotal`` 同式：页面只读明细行、不读段配置，明细在就有确定的合计）；
    明细没有行 ⇒ 不产出（宁缺勿造，不造 0 合计空壳）。
    """
    try:
        from app.services import aging_config_service as acs

        segments = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D7"]]
        over_keys = {s.key for s in segments if s.dayFrom >= _OVER_ONE_YEAR_DAY_FROM}
    except Exception:  # 段配置异常不炸来源记录（fail-open，宁缺勿造）
        return []
    detail_rows = _rows_of(responses, DETAIL_ITEM)
    if not over_keys or not detail_rows:
        return []
    total = 0.0
    for row in detail_rows:
        audited = row.get("agingAudited")
        if not isinstance(audited, Mapping):
            continue
        total += sum(parse_num(audited.get(k)) for k in over_keys)
    total = round(total, ROUND_AMOUNT)
    return [(wp_value_key(wp_id, LONG_TERM_ITEM, "_aggregate", "overOneYear"), total,
             [_amount_atom("CROSS_SHEET", "D7-2 明细超 1 年段期末审定合计", total)],
             "D7-5 长期未结转余额 · D7-2 超 1 年合计",
             "D7-2 明细各行账龄超过 1 年段的期末审定之和（段按项目账龄配置判定）")]


def _disposal_count_map(rows: list[Mapping[str, Any]]) -> dict[str, int]:
    """按处置结论分组计数（页面 ``disposalSummary`` 同式：结论非空的行按结论字符串计数）。"""
    counts: dict[str, int] = {}
    for row in rows:
        conclusion = str(row.get("disposalConclusion") or "").strip()
        if conclusion:
            counts[conclusion] = counts.get(conclusion, 0) + 1
    return counts


def _disposal_counts(records_out: list[Record], wp_id: Any, rows: list[Mapping[str, Any]]) -> None:
    """D7-5 处置结论分组计数入来源记录（``_disposal_count_map`` 的落库形态）。

    计数键挂在条目下（``D7-5-rows:_aggregate:disposal:<结论>``）——结论是自由文本（下拉可自定义），
    不进 ``value_source_field_names`` 固定表；标签取元数据 name「处置结论统计」+ 结论原文，纯中文可追溯。
    结论为空的行不计数（同前端 ``if (row.disposalConclusion)``）；一行都不带结论 ⇒ 不产出（宁缺勿造）。
    """
    for conclusion, count in _disposal_count_map(rows).items():
        records_out.append((wp_value_key(wp_id, LONG_TERM_ITEM, "_aggregate", f"disposal:{conclusion}"),
                            float(count),
                            [_amount_atom("WP_ROW", "带该处置结论的行数", float(count))],
                            f"{meta_name(SUBJECT, 'd7-5.disposal-summary')} · {conclusion}",
                            "按处置结论分组计数（结论为该文本的行数）"))


def _top10_concentration_record(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-4 前 10 名集中度（页面 ``top10Concentration`` 同式）。

    Σ 期末审定前 10 明细行 ÷ 全部明细行期末审定合计；降序取前 10、并列取原序在前（页面
    ``Array.prototype.sort`` 稳定排序）。明细没有行 / 分母 0 ⇒ 不记（宁缺勿造，同前端「分母 0 显示 0」
    不同——前端显示 0 是因为没数可算，来源记录不造 0）。
    """
    rows = _rows_of(responses, DETAIL_ITEM)
    if not rows:
        return []
    end_audited = [parse_num(r.get("endAudited")) for r in rows]
    total = sum(end_audited)
    if total == 0:
        return []
    top_sum = sum(sorted(end_audited, reverse=True)[:_TOP_N])
    ratio = round(top_sum / total, 4)  # 小数比率（unit="ratio"，前端显示 ×100），同 D4 比率落库口径
    return [(wp_value_key(wp_id, CONCENTRATION_ITEM, "_aggregate", "value"), ratio,
             [_amount_atom("WP_ROW", "前 10 名期末审定合计", round(top_sum, ROUND_AMOUNT)),
              _amount_atom("WP_ROW", "明细期末审定合计", round(total, ROUND_AMOUNT))],
             "D7-4 交易对手分析 · 前 10 名集中度",
             "期末审定金额前 10 的明细行合计 ÷ 全部明细行期末审定合计")]


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7 检查表层聚合记录；没有对应数据 ⇒ []。"""
    out = (_split_sum_records(wp_id, responses) + _long_term_total_records(wp_id, responses)
           + _over_one_year_records(wp_id, responses) + _top10_concentration_record(wp_id, responses))
    _disposal_counts(out, wp_id, _rows_of(responses, LONG_TERM_ITEM))
    return out


def disposal_summary_row(responses: Mapping[str, Mapping[str, Any]]) -> str | None:
    """处置结论分组计数的「代表键」（字段段）：行数最多、并列取结论文本序首个；没有产出 ⇒ ``None``。

    条目 ``d7-5.disposal-summary`` 的绑定形状：``item=D7-5-rows`` / ``row=_aggregate`` / ``field=本值``
    （全部结论的计数键都进了值来源库，绑定只登记这一个代表值——宁缺勿造：单值绑定不造聚合列表）。
    """
    counts = _disposal_count_map(_rows_of(responses, LONG_TERM_ITEM))
    if not counts:
        return None
    return min(counts, key=lambda c: (-counts[c], c))