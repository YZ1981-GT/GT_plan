"""合并附注汇总三档规则 — 平汇 / 归并 行构造（spec consol-note-agg-rules-three-tiers 任务 2）。

两个纯函数（无 DB 依赖）：

- ``flatten_floating_rows``：平汇态——范围内各企业浮动行按传入顺序（企业树先序）依次
  铺开，金额照抄不求和；每行带溯源键 ``_agg_provenance = {entity, source_label,
  merged_from: []}``（design §4，溯源独立于 ``_detail_provenance``，不污染固定行消费方）；
- ``merge_floating_rows``：归并态——平汇结果按 ``merge_column`` 值分组（``merge_group_key``
  归一化、组序 = 首次出现序、稳定），每组输出一行：归并列位置 = 组值、金额列 = 组内
  Decimal 求和（合计重算，不采信来源合计行）、其余非金额列留空；单行组也输出一行（R8.1）；
  归并列空文本归入「（未填单位/类型）」组（design §7）；``merged_from`` 记组内全部来源行。

行形状与 ``build_note_rows`` 输出一致：``list[str]``，第 0 列行名、其余列金额文本
（``fmt_amount`` 两位小数，与 ``_to_decimal`` / ``consol_note_table_totals`` 同口径）。
来源行是 ``{label, values}`` 形状（``consol_note_detail_apply_service._extract_amounts``
同口径取值）；金额列集合由调用方给定（表头判定，默认全部列当金额）。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable

from app.services.consol_note_agg_rules import EMPTY_GROUP_LABEL, merge_group_key
from app.services.consol_note_table_totals import fmt_amount, to_decimal


def _row_values(row: Any) -> dict[int, Any]:
    """来源行 → {列号: 原始值}；列号口径与 ``_extract_amounts`` 一致（values[k] = 第 k+1 列）。"""
    if isinstance(row, dict):
        vals = row.get("values")
        if isinstance(vals, dict):
            return {int(k): v for k, v in vals.items() if str(k).lstrip("-").isdigit()}
        if isinstance(vals, (list, tuple)):
            return {k + 1: v for k, v in enumerate(vals)}
        return {}
    if isinstance(row, (list, tuple)):
        return {j: v for j, v in enumerate(row) if j >= 1}
    return {}


def _row_label(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("label") or "").strip()
    if isinstance(row, (list, tuple)):
        return str(row[0] or "").strip()
    return ""


def _cell_text(row: Any, col: int) -> str:
    """来源行第 col 列的文本值（平汇照抄非金额列用；col 是行内列号，第 0 列 = 行名）。"""
    if isinstance(row, dict):
        vals = row.get("values")
        if isinstance(vals, dict):
            v = vals.get(str(col), vals.get(col))
        elif isinstance(vals, (list, tuple)):
            idx = col - 1  # values[k] = 第 k+1 列（与 _extract_amounts 同口径）
            v = vals[idx] if 0 <= idx < len(vals) else None
        else:
            v = None
    elif isinstance(row, (list, tuple)):
        v = row[col] if col < len(row) else None
    else:
        v = None
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        from app.services.consol_note_table_totals import fmt_amount, to_decimal
        dec = to_decimal(v)
        return fmt_amount(dec) if dec is not None else str(v)
    return str(v).strip()


def flatten_floating_rows(
    entity_rows: Iterable[tuple[str, Iterable[Any]]],
    *,
    width: int,
    amount_cols: Iterable[int] | None = None,
) -> list[dict[str, Any]]:
    """平汇：各企业浮动行依次铺开成 ``{"cells": [...], "_agg_provenance": {...}}``。

    - ``entity_rows``：``(node_key, 来源行列表)``，顺序即铺开顺序（调用方按企业树先序传）；
    - ``amount_cols``：金额列号集合（行内列号，第 0 列是行名）；``None`` = 除第 0 列外全当金额；
    - 金额照抄：金额列里 ``to_decimal`` 读得出的值按 ``fmt_amount`` 原样写出，读不出的
      （空 / 占位符 / 文本）写空串；非金额列（表头判定的比例 / 说明列）文本原样照抄；
    - 行名 = 来源行名（第 0 列）；同名行不去重、不求和（平汇语义）。
    """
    amt_cols: set[int] | None = None if amount_cols is None else {int(c) for c in amount_cols}
    out: list[dict[str, Any]] = []
    for entity, rows in entity_rows:
        for sr in rows or []:
            label = _row_label(sr)
            values = _row_values(sr)
            cells: list[str] = [""] * max(width, 1)
            cells[0] = label
            for col in range(1, len(cells)):
                raw = values.get(col)
                if amt_cols is None or col in amt_cols:
                    value = to_decimal(raw)
                    cells[col] = fmt_amount(value) if value is not None else (
                        "" if raw is None else str(raw).strip())
                else:
                    # 非金额列（归并键候选的单位 / 类型 / 说明列）：读取层 values 里可能没有文本，
                    # 从来源行原始文本取（_cell_text 兼容 dict / list 形状）
                    cells[col] = _cell_text(sr, col)
            out.append({
                "cells": cells,
                "_agg_provenance": {"entity": entity, "source_label": label, "merged_from": []},
            })
    return out


def merge_floating_rows(
    flattened: Iterable[dict[str, Any]],
    *,
    merge_column_index: int,
    width: int,
    amount_cols: Iterable[int] | None = None,
) -> list[dict[str, Any]]:
    """归并：平汇行按 ``merge_column_index`` 列值分组，每组一行（金额求和、其余列留空）。

    - 组序 = 组值在平汇序列中首次出现的顺序（稳定）；
    - 归并列在第 0 列时组值放行名位；否则组值写在该列位置、行名也放组值（合并语义下
      「组值就是这行的身份」，与平汇行的溯源靠 ``merged_from`` 保留）；
    - 空组值（``merge_group_key`` 归一化后为空）归入 :data:`EMPTY_GROUP_LABEL` 组，
      行名与归并列都写「（未填单位/类型）」，不丢弃（R8.1 / design §7）；
    - 金额列 = 组内 Decimal 求和（全空组 ⇒ 空串，不写 0）；
    - ``_agg_provenance.merged_from`` = 组内全部 ``{entity, source_label}``。
    """
    amt_cols: set[int] | None = None if amount_cols is None else {int(c) for c in amount_cols}
    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in flattened:
        cells: list[str] = list(item.get("cells") or [])
        raw_key = cells[merge_column_index] if merge_column_index < len(cells) else ""
        key = merge_group_key(raw_key)
        if key not in groups:
            groups[key] = {"label": str(raw_key).strip() if key else EMPTY_GROUP_LABEL,
                           "sums": {}, "merged_from": [], "cols": set()}
            order.append(key)
        g = groups[key]
        g["merged_from"].extend(
            (item.get("_agg_provenance") or {}).get("merged_from")
            or [{"entity": (item.get("_agg_provenance") or {}).get("entity"),
                 "source_label": (item.get("_agg_provenance") or {}).get("source_label", "")}]
        )
        for col in range(1, len(cells)):
            if amt_cols is not None and col not in amt_cols:
                continue
            g["cols"].add(col)
            value = to_decimal(cells[col])
            if value is not None:
                g["sums"][col] = g["sums"].get(col, Decimal("0")) + value

    out: list[dict[str, Any]] = []
    for key in order:
        g = groups[key]
        cells = [""] * max(width, 1)
        cells[0] = g["label"]
        if merge_column_index < len(cells):
            cells[merge_column_index] = g["label"]
        for col, total in g["sums"].items():
            if col < len(cells):
                cells[col] = fmt_amount(total)
        out.append({
            "cells": cells,
            "_agg_provenance": {"entity": None, "source_label": g["label"],
                                "merged_from": list(g["merged_from"])},
        })
    return out


def agg_insert_index(rows: list[Any]) -> int:
    """浮动行区插入位置：最后一个合计 / 小计行之前（「合计放最后」布局口径，design §4）。

    行合计 / 小计判定与 ``note_total_terms.row_kind`` 同口径（行名以「合计 / 总计」结尾
    或「小计」结尾）；没有合计 / 小计行 ⇒ 表尾。
    """
    insert = len(rows)
    for i in range(len(rows) - 1, -1, -1):
        row = rows[i]
        label = row[0] if isinstance(row, (list, tuple)) else (
            row.get("label") if isinstance(row, dict) else "")
        key = str(label or "").replace(" ", "").rstrip(":：")
        if key.endswith("小计") or key in ("合计", "总计"):
            insert = i
            break
    return insert