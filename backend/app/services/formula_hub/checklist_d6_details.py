"""D6 检查表派生值入值来源的伴生模块（spec d6-value-coverage-and-crosscheck R2/R3，2026-12-17）。

``checklist_value_sources.py`` 行数门 800 顶格 ⇒ D6 的写入方全部放本模块，:func:`records` 由
``checklist_value_sources.records()`` 的 D6 分支懒加载调用（伴生模块反向依赖主模块、同
``d3_checklist_records`` / ``d4_row_values`` 样板）；:func:`prune_items` 供 ``prune_prefixes``。

产出（与前端同口径，宁缺勿造——缺字段 / 除零 ⇒ 该 field 不记）：

* D6-8 单项计提（``D6-8-single-rows``）与账龄组合（``D6-8-groups`` 嵌套 rows，排除 ``archived`` 行）
  逐行 ``expectedProvision`` = 审定余额 × 损失率、``difference`` = 应计提 − 账面余额，
  权威实现 ``useD6FormulaEngine.calcExpectedProvision`` / ``calcEclDifference``；
  行键用 ``rowId``（组合行 ``segmentKey`` 在存量数据可为空串、不可依赖；组合名进 label 不进键，
  避免中文键漂移）；
* D6-8 聚合 ``_aggregate:expected-provision-total``：单项应计提合计 / 组合应计提合计（页面
  ``grandTotal`` 挂点 ``d6-8.ecl-reference-values`` 的两段）；
* D6-9 转回 / 核销聚合 ``_aggregate:total``（页面 ``reversalTotal`` / ``writeoffTotal``）；
* D6-6 抽样进度 ``_aggregate:progress`` = 已抽取样本数 ÷ 目标样本量（页面进度条封顶 100%，
  本层不封顶、如实记录；分母或分子 ≤ 0 不记）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.checklist_value_sources import (
    ROUND_AMOUNT,
    ChecklistSpec,
    Record,
    _amount_atom,
)  # isort: skip —— 先主模块后伴生（checklist_aggregates 反向依赖主模块）
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _field_label,
    _is_summary_row,
    _row_id,
    _row_label,
    _row_records,
    _rows_of,
    _scalar_mapping,
)
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key

SINGLE_ITEM = "D6-8-single-rows"
GROUPS_ITEM = "D6-8-groups"


def _compute_d6_ecl(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D6-8 一行（单项 / 组合账龄段）：``expectedProvision`` / ``difference``。

    权威实现 ``useD6FormulaEngine.calcExpectedProvision``（余额 × 损失率）/ ``calcEclDifference``
    （应计提 − 账面余额）。余额或损失率为 0 时两值都是 0，仍记（「算了、结果是 0」而非算不出来，
    同 D1-9 / D2-9 口径）。
    """
    balance = parse_num(row.get("auditedBalance"))
    loss_rate = parse_num(row.get("lossRate"))
    book = parse_num(row.get("bookBalance"))
    provision = balance * loss_rate
    difference = provision - book
    return [
        ("expectedProvision", round(provision, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "审定账面余额", balance),
            _amount_atom("WP_ROW", "预期信用损失率", loss_rate),
        ]),
        ("difference", round(difference, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "应计提", provision),
            _amount_atom("WP_ROW", "期末坏账准备账面余额", book),
        ]),
    ]


#: 聚合键的中文标签用「应计提合计」等中文名（守卫钉标签里不露英文字段名）
_AGG_FIELD_LABELS = {"expectedProvision": "应计提"}


def _group_rows(group: Mapping[str, Any]) -> list[dict[str, Any]]:
    """组合内账龄段行（排除 ``archived``，同 ``d6_disclosure_extract.build_groups_end`` 口径）。"""
    return [r for r in group.get("rows") or [] if isinstance(r, dict) and not r.get("archived")]


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D6 检查表层全部来源记录（ECL 行级 + 聚合）；没有对应数据 ⇒ []。"""
    out: list[Record] = []
    # ── D6-8 单项计提行级 + 合计 ──
    single_rows = [r for r in _rows_of(responses, SINGLE_ITEM) if not _is_summary_row(r)]
    single_expected = 0.0
    has_single = False
    spec_single = ChecklistSpec("D6", SINGLE_ITEM, "D6-8 ECL 单项计提", "debtorName", _compute_d6_ecl)
    for row in single_rows:
        row_id = _row_id(row)
        if not row_id:
            continue  # 无主键 ⇒ 键不唯一，不记
        has_single = True
        # 合计取 spec 同式现算（auditedBalance × lossRate）：行上持久化的 expectedProvision 只在页面
        # 保存时落库，直接求和会与逐行值漂移（宁缺勿造：与行级记录必须同源）
        single_expected += parse_num(row.get("auditedBalance")) * parse_num(row.get("lossRate"))
        out.extend(_row_records(wp_id, spec_single, row, row_id, _row_label(row, "debtorName", row_id)))
    if has_single:
        out.append((wp_value_key(wp_id, SINGLE_ITEM, "_aggregate", "expected-provision-total"),
                    round(single_expected, ROUND_AMOUNT),
                    [_amount_atom("WP_ROW", "单项计提应计提合计", single_expected)],
                    f"D6-8 单项计提 · 应计提 · 合计",
                    "Σ 各行应计提（审定账面余额 × 预期信用损失率）"))
    # ── D6-8 账龄组合行级（嵌套展开）+ 合计 ──
    group_expected = 0.0
    has_groups = False
    spec_group = ChecklistSpec("D6", GROUPS_ITEM, "D6-8 ECL 账龄组合", "agingBand", _compute_d6_ecl)
    for index, group in enumerate(_rows_of(responses, GROUPS_ITEM)):
        gname = str(group.get("groupName") or "").strip() or f"组合{index + 1}"
        for row in _group_rows(group):
            row_id = _row_id(row)
            if not row_id:
                continue
            has_groups = True
            # 同单项：合计取 spec 同式现算，不读行上可能未落库的 expectedProvision
            group_expected += parse_num(row.get("auditedBalance")) * parse_num(row.get("lossRate"))
            label = str(row.get("agingBand") or "").strip() or gname
            out.extend(_row_records(wp_id, spec_group, row, row_id, f"{gname} · {label}"))
    if has_groups:
        out.append((wp_value_key(wp_id, GROUPS_ITEM, "_aggregate", "expected-provision-total"),
                    round(group_expected, ROUND_AMOUNT),
                    [_amount_atom("WP_ROW", "账龄组合应计提合计", group_expected)],
                    f"D6-8 账龄组合 · 应计提 · 合计",
                    "Σ 各组合各行应计提（审定账面余额 × 预期信用损失率）"))
    # ── D6-9 转回 / 核销合计（页面 reversalTotal / writeoffTotal） ──
    for item, field, label in (("D6-9-reversal-rows", "reversalAmount", "转回"),
                               ("D6-9-writeoff-rows", "writeoffAmount", "核销")):
        rows = _rows_of(responses, item)
        if not rows:
            continue
        total = round(sum(parse_num(r.get(field)) for r in rows), ROUND_AMOUNT)
        out.append((wp_value_key(wp_id, item, "_aggregate", "total"), total,
                    [_amount_atom("WP_ROW", f"{label}金额合计", total)],
                    f"D6-9 {label}检查 · {label}合计", f"Σ 各行{label}金额"))
    # ── D6-6 抽样进度 ──
    out.extend(_sampling_progress(wp_id, responses))
    return out


def _sampling_progress(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D6-6 抽样进度聚合；没有已抽行 / 目标样本量 ≤ 0 / 参数读不出 ⇒ 不记。"""
    sampled = len(_rows_of(responses, "D6-6-block1-rows")) + len(_rows_of(responses, "D6-6-block2-rows"))
    if sampled <= 0:
        return []
    params = _scalar_mapping(responses, "D6-6-sampling-params")
    target = parse_num(params.get("targetSampleSize"))
    if target <= 0:
        return []
    progress = sampled / target
    return [(wp_value_key(wp_id, "D6-6-sampling-params", "_aggregate", "progress"),
             round(progress, 4),
             [_amount_atom("WP_ROW", "已抽取样本数", sampled),
              _amount_atom("WP_ROW", "目标样本量", target)],
             "D6-6 抽样参数 · 抽样进度", "已抽取样本数 ÷ 目标样本量（页面进度条封顶 100%）")]


def prune_items() -> list[str]:
    """本模块拥有的条目（挂 ``prune_prefixes`` D6 分支）。"""
    return [SINGLE_ITEM, GROUPS_ITEM, "D6-9-reversal-rows", "D6-9-writeoff-rows", "D6-6-sampling-params"]