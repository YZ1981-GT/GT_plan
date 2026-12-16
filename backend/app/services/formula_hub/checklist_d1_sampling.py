"""D1-13 抽凭例外率聚合（:mod:`checklist_value_sources` 的伴生模块，行数门禁拆分 2026-12-16）。

原在主模块 :func:`_aggregate_d1_sampling`，函数体逐字未动；D1-13 勾稽（``d1_disclosure_extract.
_sampling_check``）与本聚合口径同源。反向依赖主模块的助手 ⇒ 与 ``d3_checklist_records`` 同款懒加载。
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


def _helpers():
    from app.services.formula_hub import checklist_value_sources as m

    return (m.Record, m.ROUND_AMOUNT, m.ROUND_RATE, m._amount_atom, m._atom, m._rows_of, m._field_label,
            m.parse_num, m.wp_value_key)


Record, ROUND_AMOUNT, ROUND_RATE, _amount_atom, _atom, _rows_of, _field_label, parse_num, wp_value_key = _helpers()


def _aggregate_d1_sampling(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D1-13 抽凭例外率（三类各一条聚合记录）。

    权威实现 ``useD1SamplingVouching`` 的 ``checkedAmountTotal`` / ``exceptionSummary`` +
    ``d1InspectionFormulas.computeExceptionRate``：核查金额合计 = 三项 check 至少一项非空且非「不适用」
    的行 Σ``amount``；例外率 = 例外金额 / 合计（合计 0 → 前端返 0，本层宁缺勿造 ⇒ 不记）。
    容差读 ``D1-sampling-tolerable-rate``（默认 0.05）作 CROSS_SHEET 原子（超标判定口径）。
    """
    item = "D1-sampling-vouching-rows"
    rows = _rows_of(responses, item)
    if not rows:
        return []
    check_fields = ("existenceCheck", "accuracyCheck", "appropriatenessCheck")
    checked_total = 0.0
    checked_count = 0
    exceptions = {"existence": 0.0, "accuracy": 0.0, "appropriateness": 0.0}
    for row in rows:
        checks = [row.get(f) for f in check_fields]
        if not any(isinstance(c, str) and c.strip() and c.strip() != "不适用" for c in checks):
            continue
        amount = parse_num(row.get("amount"))
        checked_total += amount
        checked_count += 1
        if row.get("existenceCheck") == "未核实":
            exceptions["existence"] += amount
        if row.get("accuracyCheck") == "金额不一致":
            exceptions["accuracy"] += amount
        if row.get("appropriatenessCheck") == "不恰当":
            exceptions["appropriateness"] += amount
    # 已核对笔数 / 金额（checkedCount / checkedAmountTotal，同一筛选）：有行就记，0 也记
    checked: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "checkedCount"), float(checked_count),
         [_atom("WP_ROW", "三项核对任一已填且不是「不适用」的行数", checked_count)],
         f"D1-13 抽凭核对 · {_field_label(item, 'checkedCount')}", "按行计数"),
        (wp_value_key(wp_id, item, "_aggregate", "checkedAmountTotal"), round(checked_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "已核对行金额合计", checked_total)],
         f"D1-13 抽凭核对 · {_field_label(item, 'checkedAmountTotal')}", "已核对行 Σ 金额"),
    ]
    if checked_total == 0:
        return checked

    tolerable_raw = responses.get("D1-sampling-tolerable-rate")
    tolerable = 0.05
    if isinstance(tolerable_raw, Mapping):
        remark = tolerable_raw.get("remark")
        if isinstance(remark, str) and remark.strip():
            parsed = parse_num(remark)
            if math.isfinite(parsed) and parsed != 0:
                tolerable = parsed

    labels = {"existence": "存在性例外", "accuracy": "准确性例外", "appropriateness": "记录恰当性例外"}
    fields = {"existence": "existenceExceptionRate", "accuracy": "accuracyExceptionRate",
              "appropriateness": "appropriatenessExceptionRate"}
    out: list[Record] = []
    for kind, exc_amount in exceptions.items():
        rate = exc_amount / checked_total  # computeExceptionRate 同口径（分母已判非 0）
        key = wp_value_key(wp_id, item, "_aggregate", fields[kind])
        inputs = [
            _amount_atom("WP_ROW", f"{labels[kind]}金额合计", exc_amount),
            _amount_atom("WP_ROW", "核查金额合计", checked_total),
            _atom("CROSS_SHEET", "可容忍误差率", tolerable,
                  wp_value_key(wp_id, "D1-sampling-tolerable-rate")),
        ]
        out.append((key, round(rate, ROUND_RATE), inputs,
                    f"D1-13 抽凭例外 · {labels[kind]} · {_field_label(item, fields[kind])}",
                    f"例外金额 ÷ 核查金额合计（容差 {tolerable}）"))
    return out + checked

