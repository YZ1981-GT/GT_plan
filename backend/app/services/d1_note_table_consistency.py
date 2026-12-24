"""D1 应收票据附注主表与计提方法分类表的只读勾稽。"""
from __future__ import annotations

import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.services.note_content_utils import effective_table_data
from app.services.note_sub_table_projector import EXPORT_DISABLED_SUB_TABLES_KEY, projected_value_keys

_TABLES = {
    "soe": ("八、4", "应收票据分类", "按坏账准备计提方法分类披露应收票据（期末数）",
            "按坏账准备计提方法分类披露应收票据（续：期初数）"),
    "listed": ("五、4", "应收票据", "按坏账计提方法分类（期末余额）",
               "按坏账计提方法分类（续：上年年末余额）"),
}
_METRICS = (("balance", "账面余额"), ("provision", "坏账准备"), ("book_value", "账面价值"))


def d1_note_section(template_type: str) -> str:
    return _TABLES[template_type][0]


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().replace(",", "")
    try:
        result = Decimal(str(value))
        if result.is_finite():
            cents = result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return cents if cents else cents.copy_abs()
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


def _table_map(table_data: Any) -> dict[str, list[dict[str, Any]]]:
    view = effective_table_data(table_data)
    if not isinstance(view, dict):
        return {}
    tables = view.get("_tables", view.get("tables", [view]))
    mapped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if isinstance(tables, list):
        for table in tables:
            if isinstance(table, dict):
                key = table.get("_source_sub_table_key") or table.get("name")
                if isinstance(key, str):
                    mapped[key].append(table)
    return mapped


def _read_table(tables: dict[str, list[dict[str, Any]]], name: str) -> tuple[dict, dict, str | None]:
    matches = tables.get(name, [])
    if not matches:
        return {}, {}, "缺表"
    if len(matches) != 1:
        return {}, {}, "存在多张同名表"
    table = matches[0]
    if not table.get("export_enabled", True):
        return table, {}, None
    rows = table.get("rows")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    totals = [r for r in rows if r.get("is_total") is True]
    if not totals:
        # 历史载荷可能只存标签；投影也会给未标记行补 is_total=false。
        totals = [r for r in rows if "".join(str(r.get("label", "")).split()) == "合计"]
    if not totals:
        return table, {}, "缺少合计行"
    if len(totals) != 1:
        return table, {}, "存在多行合计"
    return table, totals[0], None


def _amount(table: dict, row: dict, key: str) -> tuple[Decimal | None, str | None]:
    if key in row:
        value = row[key]
    else:
        indexes = [i for i, col in enumerate(projected_value_keys(table)) if col == key]
        if len(indexes) > 1:
            return None, "金额列重复"
        values = row.get("values")
        value = values[indexes[0]] if indexes and isinstance(values, list) and indexes[0] < len(values) else None
    amount = _decimal(value)
    return (amount, None) if amount is not None else (None, "缺少有效合计金额")


def _excluded(table_data: Any) -> set[str]:
    disabled = table_data.get(EXPORT_DISABLED_SUB_TABLES_KEY) if isinstance(table_data, dict) else None
    return {n for n in disabled if isinstance(n, str)} if isinstance(disabled, list) else set()


def check_d1_note_table_consistency(table_data: Any, template_type: str, section_code: str | None) -> list[dict[str, Any]]:
    """主表 vs 分类表（期末 / 期初）+ :func:`check_d1_note_related_tables` 的子表勾稽。

    只比较纳入导出的表，按原始元金额量化到分；空值不当成零。
    """
    variant = _TABLES.get(template_type)
    if variant is None or section_code != variant[0]:
        return []
    return _main_vs_category(table_data, template_type, section_code) + check_d1_note_related_tables(
        table_data, template_type, section_code)


def _main_vs_category(table_data: Any, template_type: str, section_code: str) -> list[dict[str, Any]]:
    _, main_name, ending_name, opening_name = _TABLES[template_type]
    tables = _table_map(table_data)
    excluded = _excluded(table_data)
    if main_name in excluded:
        return []
    main, main_total, main_error = _read_table(tables, main_name)
    findings: list[dict[str, Any]] = []
    for period, prefix, name in (("期末", "end", ending_name), ("期初", "prior", opening_name)):
        if name in excluded:
            continue
        category, category_total, category_error = _read_table(tables, name)
        if not main.get("export_enabled", True) or not category.get("export_enabled", True):
            continue
        for metric, label in _METRICS:
            left, left_error = (None, main_error) if main_error else _amount(main, main_total, f"{prefix}_{metric}")
            right, right_error = (None, category_error) if category_error else _amount(category, category_total, metric)
            diff = left - right if left is not None and right is not None else None
            if diff == 0:
                continue
            reason = "；".join(f"{side}：{error}" for side, error in ((main_name, left_error), (name, right_error)) if error)
            findings.append({
                "note_section": section_code, "period": period, "main_table": main_name,
                "category_table": name, "metric": label,
                "main_amount": str(left) if left is not None else None,
                "category_amount": str(right) if right is not None else None,
                "difference": str(diff) if diff is not None else None,
                "status": "difference" if diff is not None else "unknown",
                **({"reason": reason} if reason else {}),
            })
    return findings


# ── 子表勾稽（附注模板 guidance 的 F4-4 / F4-5 / F4-6 / F4-6a / F4-24；表名、列键同 d1NoteSectionMap.ts） ──────
#: (表名, 行, 列键)：行为 None 取合计行；为 (标签, 起点标签) 取同名行，起点非 None 时只看起点行之后
#: （上市分类表「按组合计提坏账准备 / 其中：」下的票种行）
_Side = tuple[str, Any, str]
_INDIVIDUAL, _PORTFOLIO = "按单项计提坏账准备", "按组合计提坏账准备"
_WRITEOFF_ROW = "实际核销的应收票据"
_WRITEOFF_REASON = "重要核销合计超过本期实际核销金额"


def _related_specs(template_type: str) -> list[tuple[str, str, str, _Side, _Side, str]]:
    """(comparison, 期间, 指标, 左侧, 右侧, 关系)；关系 eq = 应相等，le = 左侧不应超过右侧。"""
    _, main, class_end, class_prior = _TABLES[template_type]
    specs: list[tuple[str, str, str, _Side, _Side, str]] = []
    metrics = (("账面余额", "balance"), ("坏账准备", "provision"))
    if template_type == "soe":
        for metric, key in metrics:
            specs.append(("individual_vs_class", "期末", metric, ("按单项计提坏账准备的应收票据", None, key),
                          (class_end, (_INDIVIDUAL, None), key), "eq"))
            specs.append(("portfolio_vs_class", "期末", metric, ("按组合计提坏账准备的应收票据", None, key),
                          (class_end, (_PORTFOLIO, None), key), "eq"))
        movement = "本期计提、收回或转回的应收票据坏账准备情况"
        for period, prefix in (("期末", "end"), ("期初", "prior")):
            specs.append(("movement_vs_main", period, "坏账准备", (movement, None, f"{prefix}_balance"),
                          (main, None, f"{prefix}_provision"), "eq"))
        detail, total = "重要的应收票据核销情况", "本期实际核销的应收票据"
    else:
        for period, prefix, individual, class_name in (
                ("期末", "end", "按单项计提坏账准备的应收票据（期末余额）", class_end),
                ("期初", "prior", "按单项计提坏账准备的应收票据（续：上年年末余额）", class_prior)):
            for metric, key in metrics:
                specs.append(("individual_vs_class", period, metric, (individual, None, key),
                              (class_name, (_INDIVIDUAL, None), key), "eq"))
                # 上市组合表只有银承 / 商承两张：逐票种对分类表组合区的同名行（其他票种没有组合表，不比）
                for kind in ("银行承兑汇票", "商业承兑汇票"):
                    specs.append(("portfolio_vs_class", period, metric, (f"组合计提项目：{kind}", None, f"{prefix}_{key}"),
                                  (class_name, (kind, _PORTFOLIO), key), "eq"))
        movement = "本期计提、收回或转回的坏账准备情况"
        for period, prefix, label in (("期末", "end", "期末数"), ("期初", "prior", "上年年末数")):
            specs.append(("movement_vs_main", period, "坏账准备", (movement, (label, None), "amount"),
                          (main, None, f"{prefix}_provision"), "eq"))
        detail, total = "重要的应收票据核销情况（逐项披露）", "本期实际核销的应收票据情况"
    specs.append(("writeoff_detail_vs_total", "本期", "核销金额", (detail, None, "amount"),
                  (total, (_WRITEOFF_ROW, None), "amount"), "le"))
    return specs


def _norm_label(value: Any) -> str:
    text = "".join(str(value or "").split())
    text = re.sub(r"【[^】]*】", "", text)
    return text.rstrip("：:")


def _pick_row(table: dict, row: Any) -> tuple[dict | None, str | None]:
    raw = table.get("rows")
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    if row is None:
        totals = [r for r in rows if r.get("is_total") is True]
        if len(totals) > 1:  # 国企组合表的票种小计也标合计：取名为「合计」的那一行
            totals = [r for r in totals if _norm_label(r.get("label")) == "合计"]
        elif not totals:
            totals = [r for r in rows if _norm_label(r.get("label")) == "合计"]
        if not totals:
            return None, "缺少合计行"
        return (totals[0], None) if len(totals) == 1 else (None, "存在多行合计")
    label, after = row
    if after is not None:
        starts = [i for i, r in enumerate(rows) if _norm_label(r.get("label")) == after]
        if len(starts) != 1:
            return None, f"缺少「{after}」行" if not starts else f"存在多行「{after}」"
        rows = rows[starts[0] + 1:]
    matches = [r for r in rows if _norm_label(r.get("label")) == label]
    if len(matches) != 1:
        return None, f"缺少「{label}」行" if not matches else f"存在多行「{label}」"
    return matches[0], None


def _side_label(side: _Side) -> str:
    name, row, _ = side
    return name if row is None else f"{name}「{row[0]}」行"


_UNFILLED_REASON = "明细未填写（没有录入金额的明细行，合计为 0）"


def _unfilled(table: dict, key: str) -> bool:
    """明细表除合计 / 小计行外没有任何一行在该列录了金额（录 0 也算录了）。"""
    raw = table.get("rows")
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    details = [r for r in rows if r.get("is_total") is not True and _norm_label(r.get("label")) != "合计"]
    return all(_amount(table, r, key)[0] is None for r in details)


def check_d1_note_related_tables(table_data: Any, template_type: str, section_code: str | None) -> list[dict[str, Any]]:
    """单项 / 组合明细 vs 分类表、坏账准备变动表 vs 主表准备、重要核销 ≤ 本期实际核销（按分比较）。

    任一侧表不在附注里、被排除导出或不导出 ⇒ 该项不适用、不产出；表在但缺合计 / 缺对应行 / 缺金额 / 同名表重复 ⇒
    unknown；只读，不补零、不改入参。
    """
    variant = _TABLES.get(template_type)
    if variant is None or section_code != variant[0]:
        return []
    tables, excluded = _table_map(table_data), _excluded(table_data)
    findings: list[dict[str, Any]] = []
    for comparison, period, metric, left_side, right_side, relation in _related_specs(template_type):
        values: list[Decimal | None] = []
        errors: list[str] = []
        applicable = True
        for side in (left_side, right_side):
            name, row_spec, key = side
            matches = tables.get(name, [])
            if name in excluded or not matches or not matches[0].get("export_enabled", True):
                applicable = False
                break
            if len(matches) != 1:
                values.append(None)
                errors.append(f"{name}：存在多张同名表")
                continue
            row, error = _pick_row(matches[0], row_spec)
            amount, error = (None, error) if error else _amount(matches[0], row, key)
            # C2：明细表取合计行时，合计 0 而明细一行没录 ⇒ 是没填，不是已记录的 0（不以零补缺，R2.2）
            if side is left_side and row_spec is None and amount == 0 and _unfilled(matches[0], key):
                amount, error = None, _UNFILLED_REASON
            values.append(amount)
            if error:
                errors.append(f"{name}：{error}")
        if not applicable:
            continue
        left, right = values
        diff = left - right if left is not None and right is not None else None
        if diff is not None and (diff == 0 if relation == "eq" else diff <= 0):
            continue
        reason = "；".join(errors) or (_WRITEOFF_REASON if relation == "le" else "")
        findings.append({
            "note_section": section_code, "period": period, "comparison": comparison,
            "main_table": _side_label(left_side), "category_table": _side_label(right_side), "metric": metric,
            "main_amount": str(left) if left is not None else None,
            "category_amount": str(right) if right is not None else None,
            "difference": str(diff) if diff is not None else None,
            "status": "difference" if diff is not None else "unknown",
            **({"reason": reason} if reason else {}),
        })
    return findings


SOURCE_TB = "试算表 1121−1231-01"
SOURCE_D1_1 = "D1-1 审定表"
SOURCE_BS = "资产负债表 应收票据"
ZERO_CONFIRMED_CONFLICT_REASON = ("D1-1 审定表已勾选「本期确认无业务（金额为 0）」，但审定表有金额；"
                                  "核对时按审定表金额比较，请确认后取消勾选或更正审定表。")
ATTRIBUTION_REASON = ("主表与 D1-1 审定表一致，分类表与试算表一致；差额来自两组取数口径不同，"
                      "请回查 D1-4 单项/组合按票据种类的分配。")


def _source_amount(sources: dict[str, Any], key: str, period: str) -> tuple[Decimal | None, str | None]:
    values = sources.get(key)
    amount = _decimal(values.get(period)) if isinstance(values, dict) else None
    return (amount, None) if amount is not None else (None, sources.get(f"{key}_reason") or "缺少数据")


def with_cross_source_checks(
    findings: list[dict[str, Any]], table_data: Any, template_type: str, section_code: str | None,
    sources: dict[str, Any],
) -> list[dict[str, Any]]:
    """同期对照：试算表净额 vs 分类表账面价值合计、D1-1 净值小计审定 vs 主表账面价值、资产负债表应收票据 vs
    试算表净额（期末 / 期初）。

    ``sources`` = ``{"tb": {"期末": 金额, "期初": 金额}, "tb_reason": 缺失原因, "d1_1": {...}, "d1_1_reason": ...,
    "bs": {...}, "bs_reason": ...}``，缺失的期或整组为 None（不当零）；没有 ``bs`` 键 = 调用方没读报表，不比这一组。
    两侧按分相等不产出；缺一侧产出 unknown。前两组同期都相等时给同期主表−分类表的账面价值差额加归因说明。
    返回旧 finding（不改入参）+ 新 finding。
    """
    variant = _TABLES.get(template_type)
    if variant is None or section_code != variant[0]:
        return list(findings)
    _, main_name, ending_name, opening_name = variant
    tables = _table_map(table_data)
    disabled = table_data.get(EXPORT_DISABLED_SUB_TABLES_KEY) if isinstance(table_data, dict) else None
    excluded = {n for n in disabled if isinstance(n, str)} if isinstance(disabled, list) else set()
    main, main_total, main_error = _read_table(tables, main_name)
    main_on = main_name not in excluded and main.get("export_enabled", True)
    result = [dict(f) for f in findings]
    for period, prefix, name in (("期末", "end", ending_name), ("期初", "prior", opening_name)):
        category, category_total, category_error = _read_table(tables, name)
        category_on = name not in excluded and category.get("export_enabled", True)
        equal: set[str] = set()
        for comparison, on, label, key, table_name, table, total, error, column in (
            ("tb_vs_category", category_on, SOURCE_TB, "tb", name, category, category_total, category_error, "book_value"),
            ("d1_1_vs_main", main_on, SOURCE_D1_1, "d1_1", main_name, main, main_total, main_error,
             f"{prefix}_book_value"),
        ):
            if not on:
                continue
            left, left_error = _source_amount(sources, key, period)
            right, right_error = (None, error) if error else _amount(table, total, column)
            diff = left - right if left is not None and right is not None else None
            if diff == 0:
                equal.add(comparison)
                continue
            reason = "；".join(f"{side}：{err}" for side, err in ((label, left_error), (table_name, right_error)) if err)
            result.append({
                "note_section": section_code, "period": period, "comparison": comparison,
                "main_table": label, "category_table": table_name, "metric": "账面价值",
                "main_amount": str(left) if left is not None else None,
                "category_amount": str(right) if right is not None else None,
                "difference": str(diff) if diff is not None else None,
                "status": "difference" if diff is not None else "unknown",
                **({"reason": reason} if reason else {}),
            })
        if "bs" in sources:  # 来源里没有这一组（调用方未读报表）⇒ 不比
            left, left_error = _source_amount(sources, "bs", period)
            right, right_error = _source_amount(sources, "tb", period)
            diff = left - right if left is not None and right is not None else None
            if diff != 0:
                reason = "；".join(f"{side}：{err}" for side, err in ((SOURCE_BS, left_error), (SOURCE_TB, right_error))
                                  if err)
                result.append({
                    "note_section": section_code, "period": period, "comparison": "bs_vs_tb",
                    "main_table": SOURCE_BS, "category_table": SOURCE_TB, "metric": "账面价值",
                    "main_amount": str(left) if left is not None else None,
                    "category_amount": str(right) if right is not None else None,
                    "difference": str(diff) if diff is not None else None,
                    "status": "difference" if diff is not None else "unknown",
                    **({"reason": reason} if reason else {}),
                })
        if equal == {"tb_vs_category", "d1_1_vs_main"}:
            for finding in result:
                if (not finding.get("comparison") and finding.get("period") == period
                        and finding.get("metric") == "账面价值" and finding.get("status") == "difference"
                        and not finding.get("reason")):
                    finding["reason"] = ATTRIBUTION_REASON
    if sources.get("d1_1_zero_conflict"):  # D-2：勾了「本期确认无业务」但审定表有金额，提示不清除
        result.append({
            "note_section": section_code, "period": "期初及期末", "comparison": "d1_1_zero_confirmed",
            "main_table": SOURCE_D1_1, "category_table": main_name, "metric": "确认无业务",
            "main_amount": None, "category_amount": None, "difference": None, "status": "unknown",
            "reason": ZERO_CONFIRMED_CONFLICT_REASON,
        })
    return result


__all__ = ["check_d1_note_related_tables", "check_d1_note_table_consistency", "d1_note_section",
           "with_cross_source_checks"]
