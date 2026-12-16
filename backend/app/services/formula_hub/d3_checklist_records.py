"""D3 预收账款检查表派生值来源记录（spec d3-value-coverage-and-crosscheck 任务 2，批 B / C / D）。

D3-3 调整分录借贷平衡 / D3-4 分析表分拆合计与差异 / D3-6 关联方行级期末余额 / D3-7 凭证检查汇总
在前端都是读时现算（``useD3Adjustment.checkBalance`` / ``useD3Analysis`` sections /
``useD3RelatedParty`` 行内公式 / ``useD3VoucherCheck`` 纯函数），后端此前没有来源记录 ⇒ 公式中心
这些条目只能显示「由页面现算」。本模块按与前端**同口径**重算并组来源记录（口径铁律同
:mod:`checklist_value_sources`：宁缺勿造 / 合计行跳过 / 金额 round 2 位、比率 round 4 位）。

挂接：:func:`records` 由 :func:`checklist_value_sources.records` 的 D3 分支分派（懒加载，避免循环
import）；:func:`prune_items` 由 :func:`checklist_value_sources.prune_prefixes` 的 D3 分支分派。
落库复用 ``checklist_value_sources.save_and_prune``（identity ``wp_checklist:D3``），挂钩见
``linkage_d3.link_d3``。

口径要点（与前端权威实现逐函数对照，2026-12-16 现读）：
* D3-3 ``isBalanced`` = **精确相等**（``useD3Adjustment`` ``debitTotal === creditTotal``，
  与 D4-4 的 |差额|<0.005、D7-3 的 ≤0.01 都不同）⇒ 本层同口径精确比较；有行就四条都写（同 D4-4）；
* D3-4 分拆合计 = Σ 各行 ``amount``（页面 ``calcSubtotal`` 逐项相加）；差异 = 试算表总计 − 分拆合计，
  试算表侧没有值来源记录（``linkage_d3`` 没传进来）⇒ 差异不记（宁缺勿造，不按页面 0 初值造差异）；
* D3-6 行级期末 = 期初 + 贷方 − 借方（贷方科目口径，``calcRelatedPartyEndBalance``；0 也写，
  页面每行都显示）；
* D3-7 异常率 = 已标记异常行数 ÷ 两区块行数 × 100（``computeAnomalyRate``：isAbnormal 非空即异常，
  与 D7-7 / D2-7 的布尔判定不同——这里是自由文本下拉）；汇总 = 总笔数 / 跨期疑点笔数 / 按类型分组
  （``summarizeAnomalies``，分组计数是文本键 ⇒ 不落值来源，只记两个数值）；覆盖率反馈 = 已检查笔数 /
  目标样本量 / 完成率 / 已检查金额（``computeCoverageFeedback``，目标样本量取 ``D3-vc-params``；
  未设目标时笔数覆盖率按页面口径：有检查行→100、否则 0）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.checklist_value_sources import ROUND_AMOUNT, ROUND_RATE, Record
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key


def _helpers():
    """checklist_aggregates 的行读取 / 组记录助手（它与 checklist_value_sources 互相 import，
    本模块被 checklist_value_sources.records 懒加载分派，顶层互引会成环——同 F 循环注册表写法）。"""
    from app.services.formula_hub import checklist_aggregates as ca

    return ca._amount_atom, ca._atom, ca._field_label, ca._is_summary_row, ca._row_id, ca._row_label, ca._rows_of, ca._scalar_mapping, ca._scalar_of


# 具名绑定（模块 import 时求值一次：checklist_value_sources.records 已加载，此时无环；
# 顶层反向 import 才会成环，与 F 循环注册表同理）
_amount_atom, _atom, _field_label, _is_summary_row, \
    _row_id, _row_label, _rows_of, _scalar_mapping, _scalar_of = _helpers()

CROSS_PERIOD_ANOMALY = "跨期疑点"

#: 本记录器写入的条目（prune 前缀表与守卫共用；``records`` 只产这些条目下的键）
ITEMS = ("D3-aje-rows", "D3-ana-debit-rows", "D3-ana-credit-rows",
         "D3-rp-rows", "D3-vc-current-rows", "D3-vc-post-rows")


def prune_items() -> tuple[str, ...]:
    return ITEMS


# ── D3-3 调整分录借贷平衡 ─────────────────────────────────────────────────────


def _aggregate_d3_adjustment_balance(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D3-3：借方合计 / 贷方合计 / 差额 / 是否平衡。

    权威实现 ``useD3Adjustment``：``isBalanced`` = ``debitTotal === creditTotal``（**精确相等**，
    与 D4-4 的 |差额|<0.005、D7-3 的 ≤0.01 都不同）⇒ 本层同口径。有行就四条都写（同 D4-4 范式）。
    """
    item = "D3-aje-rows"
    rows = _rows_of(responses, item)
    if not rows:
        return []
    debit_total = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit_total = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = debit_total - credit_total
    balanced = 1.0 if debit_total == credit_total else 0.0
    head = "D3-3 调整分录"
    return [
        (wp_value_key(wp_id, item, "_aggregate", "debitTotal"), round(debit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方金额合计", debit_total)],
         f"{head} · {_field_label(item, 'debitTotal')}", "Σ 借方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "creditTotal"), round(credit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "贷方金额合计", credit_total)],
         f"{head} · {_field_label(item, 'creditTotal')}", "Σ 贷方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "balanceDiff"), round(diff, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total), _amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"{head} · {_field_label(item, 'balanceDiff')}", "借方合计 − 贷方合计"),
        (wp_value_key(wp_id, item, "_aggregate", "isBalanced"), balanced,
         [_amount_atom("WP_ROW", "借贷差额", diff)],
         f"{head} · {_field_label(item, 'isBalanced')}(1=平衡)", "借方合计 = 贷方合计（精确相等）"),
    ]


# ── D3-4 分析表分拆合计 / 差异 ────────────────────────────────────────────────


def _aggregate_d3_analysis_splits(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D3-4：借方 / 贷方分拆合计（Σ 各行金额）与差异（试算表总计 − 分拆合计）。

    权威实现 ``useD3Analysis`` sections：``debitTotal.amount = calcSubtotal(debitRows.map(r => r.amount))``、
    ``debitDiff.amount = tbDebitTotal − debitTotal``。试算表侧两格条目（``D3-ana-tb-*-total``）由
    ``d3_analysis_totals`` 统一刷新写进 checklist_responses（remark = 数字串）⇒ 这里直接读；
    该格没写过（未刷新过四表 / 四表没有该科目）⇒ 分拆合计照记、该侧差异不记（宁缺勿造，不按页面
    0 初值造差异）。分拆行全空 ⇒ 合计与差异都不记。
    """
    out: list[Record] = []
    for item, tb_item, head, label in (
            ("D3-ana-debit-rows", "D3-ana-tb-debit-total", "D3-4 分析表 · 借方发生额分析", "借方"),
            ("D3-ana-credit-rows", "D3-ana-tb-credit-total", "D3-4 分析表 · 贷方发生额分析", "贷方")):
        rows = [r for r in _rows_of(responses, item) if not _is_summary_row(r)]
        if not rows:
            continue
        total = sum(parse_num(r.get("amount")) for r in rows)
        out.append((wp_value_key(wp_id, item, "_aggregate", "splitTotal"), round(total, ROUND_AMOUNT),
                    [_amount_atom("WP_ROW", f"{label}方分拆行金额合计", total)],
                    f"{head} · {_field_label(item, 'splitTotal')}", f"Σ {label}方发生额分拆行金额"))
        tb_total = _scalar_of(responses.get(tb_item))
        tb_value = parse_num(tb_total) if tb_total not in (None, "") else None
        if tb_total not in (None, ""):
            diff = tb_value - total
            out.append((wp_value_key(wp_id, item, "_aggregate", "splitDiff"), round(diff, ROUND_AMOUNT),
                        [_amount_atom("WP_ROW", "试算表总计", tb_value),
                         _amount_atom("WP_ROW", f"{label}方分拆合计", total),
                         _atom("CROSS_SHEET", f"{label}方试算表总计", tb_value, wp_value_key(wp_id, tb_item, "total", "amount"))],
                        f"{head} · {_field_label(item, 'splitDiff')}", "试算表发生额总计 − 分拆合计"))
    return out


# ── D3-6 关联方行级期末余额 ───────────────────────────────────────────────────


def _compute_d3_related_party_end_balance(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D3-6 行级：``endBalance = 期初 + 贷方 − 借方``（贷方科目口径 ``calcRelatedPartyEndBalance``）。

    0 也写（页面每行都显示期末余额列）。行主键 / 合计行跳过由通用逐行分派处理。
    """
    prior = parse_num(row.get("priorBalance"))
    credit = parse_num(row.get("credit"))
    debit = parse_num(row.get("debit"))
    return [("endBalance", round(prior + credit - debit, ROUND_AMOUNT),
             [_amount_atom("WP_ROW", "期初余额", prior),
              _amount_atom("WP_ROW", "贷方发生额", credit),
              _amount_atom("WP_ROW", "借方发生额", debit)])]


# ── D3-7 凭证检查汇总 ─────────────────────────────────────────────────────────


def _vc_rows(responses: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """两区块合并（页面 ``[...currentChangeRows, ...postPeriodRows]``）；跳过合计行。

    聚合键一律挂 ``D3-vc-current-rows``（D2-7 / D7-7 同款：合并口径记在第一个条目下，
    ``D3-vc-post-rows`` 只作数据来源与 prune 前缀，不产键）。
    """
    out = []
    for item in ("D3-vc-current-rows", "D3-vc-post-rows"):
        out += [r for r in _rows_of(responses, item) if not _is_summary_row(r)]
    return out


def _is_marked_abnormal(row: Mapping[str, Any]) -> bool:
    """``computeAnomalyRate`` 口径：``isAbnormal`` 非空字符串即「已标记异常」（自由文本下拉，
    与 D7-7 / D2-7 的布尔 / "true" 判定不同）。"""
    value = row.get("isAbnormal")
    return isinstance(value, str) and value.strip() != ""


def _aggregate_d3_voucher_summary(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D3-7：异常率 / 异常总笔数 / 跨期疑点笔数 / 已检查笔数 / 完成率 / 覆盖率 / 已检查金额。

    权威实现 ``useD3VoucherCheck``：``computeAnomalyRate`` / ``summarizeAnomalies`` /
    ``computeCoverageFeedback``（两区块合并行 + ``D3-vc-params.targetSampleSize``）。
    按类型分组计数（``byType``）是文本键 ⇒ 不落值来源（宁缺勿造），只记数值字段。
    无行 ⇒ 不记（不造 0 率空壳；有行无目标样本量时覆盖率按页面口径记 100 / 0）。
    """
    rows = _vc_rows(responses)
    if not rows:
        return []
    checked_count = len(rows)
    abnormal = [r for r in rows if _is_marked_abnormal(r)]
    anomaly_count = len(abnormal)
    cross_period = sum(1 for r in abnormal if str(r.get("isAbnormal")).strip() == CROSS_PERIOD_ANOMALY)
    completed = sum(1 for r in rows
                    if isinstance(r.get("checkItems"), list) and r["checkItems"]
                    and all(bool(c) for c in r["checkItems"]))
    checked_amount = sum(parse_num(r.get("debitAmount")) + parse_num(r.get("creditAmount")) for r in rows)
    target = parse_num(_scalar_mapping(responses, "D3-vc-params").get("targetSampleSize"))
    if target <= 0:
        target = 0.0
    # ratio 口径与 D1-pledge / D1-13 先例一致（共享库现值 0.0741 / 0.2778）：存小数，unit=ratio 前端 ×100 显示
    count_coverage = min(1.0, checked_count / target) if target > 0 else (1.0 if checked_count else 0.0)
    completion_rate = completed / checked_count if checked_count else 0.0
    anomaly_rate = anomaly_count / checked_count
    item = "D3-vc-current-rows"
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "anomalyRate"),
         round(anomaly_rate, ROUND_RATE),
         [_amount_atom("WP_ROW", "已标记异常笔数", anomaly_count),
          _amount_atom("WP_ROW", "已检查笔数", checked_count)],
         f"D3-7 凭证检查 · {_field_label(item, 'anomalyRate')}", "已标记异常笔数 ÷ 已检查笔数"),
        (wp_value_key(wp_id, item, "_aggregate", "anomalyTotal"), float(anomaly_count),
         [_amount_atom("WP_ROW", "已标记异常笔数", anomaly_count)],
         f"D3-7 凭证检查 · {_field_label(item, 'anomalyTotal')}", "两区块「异常标记」非空的行数"),
        (wp_value_key(wp_id, item, "_aggregate", "crossPeriodCount"), float(cross_period),
         [_amount_atom("WP_ROW", f"异常标记 = {CROSS_PERIOD_ANOMALY} 的行数", cross_period)],
         f"D3-7 凭证检查 · {_field_label(item, 'crossPeriodCount')}", f"异常标记为「{CROSS_PERIOD_ANOMALY}」的行数"),
        (wp_value_key(wp_id, item, "_aggregate", "checkedCount"), float(checked_count),
         [_amount_atom("WP_ROW", "两区块行数", checked_count)],
         f"D3-7 凭证检查 · {_field_label(item, 'checkedCount')}", "两区块行数（本期增减变动 + 期后结转）"),
        (wp_value_key(wp_id, item, "_aggregate", "completedCount"), float(completed),
         [_amount_atom("WP_ROW", "核对项全部勾选的行数", completed)],
         f"D3-7 凭证检查 · {_field_label(item, 'completedCount')}", "5 个核对项全部勾选的行数"),
        (wp_value_key(wp_id, item, "_aggregate", "completionRate"),
         round(completion_rate, ROUND_RATE),
         [_amount_atom("WP_ROW", "已完成核对笔数", completed),
          _amount_atom("WP_ROW", "已检查笔数", checked_count)],
         f"D3-7 凭证检查 · {_field_label(item, 'completionRate')}", "已完成核对笔数 ÷ 已检查笔数"),
        (wp_value_key(wp_id, item, "_aggregate", "countCoverageRate"),
         round(count_coverage, ROUND_RATE),
         [_amount_atom("WP_ROW", "已检查笔数", checked_count),
          _amount_atom("WP_ROW", "目标样本量", target) if target > 0
          else _amount_atom("HINT", "未设目标样本量：有检查行按 100% 计", 1)],
         f"D3-7 凭证检查 · {_field_label(item, 'countCoverageRate')}",
         "已检查笔数 ÷ 目标样本量（最高 100%；未设目标按页面口径）"),
        (wp_value_key(wp_id, item, "_aggregate", "checkedAmount"),
         round(checked_amount, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方金额合计 + 贷方金额合计", checked_amount)],
         f"D3-7 凭证检查 · {_field_label(item, 'checkedAmount')}", "两区块各行借方 + 贷方金额之和"),
    ]
    return out


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D3 检查表层全部派生记录（聚合 + 行级）；没有对应数据 ⇒ []。"""
    from app.services.formula_hub.checklist_value_sources import ChecklistSpec

    out: list[Record] = []
    out.extend(_aggregate_d3_adjustment_balance(wp_id, responses))
    out.extend(_aggregate_d3_analysis_splits(wp_id, responses))
    out.extend(_aggregate_d3_voucher_summary(wp_id, responses))
    # D3-6 行级（逐行；compute 抛错跳行同通用分派）
    spec = ChecklistSpec("D3", "D3-rp-rows", "D3-6 关联方检查", "partyName",
                         _compute_d3_related_party_end_balance)
    row_id_cache: dict[str, str] = {}
    for row in _rows_of(responses, spec.item):
        if _is_summary_row(row):
            continue
        row_id = _row_id(row)
        if not row_id:
            continue
        try:
            computed = spec.compute(row)
        except Exception:  # noqa: BLE001 —— 脏数据跳行，不让单行问题影响整表
            continue
        label = _row_label(row, spec.row_label_field, row_id)
        for field, value, inputs in computed:
            ref = [dict(i) for i in inputs]
            for i, inp in enumerate(ref):
                if inp.get("source_ref") is None:
                    ref[i]["source_ref"] = wp_value_key(wp_id, spec.item, row_id, field)
            out.append((wp_value_key(wp_id, spec.item, row_id, field), float(value), ref,
                        f"{spec.label} · {label} · {_field_label(spec.item, field)}",
                        "检查表逐行重算（与页面同口径）"))
    return out