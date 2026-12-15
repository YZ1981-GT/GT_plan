"""合并附注汇总三档规则 — 确认回报中文摘要（spec consol-note-agg-rules-three-tiers 任务 5 / R7.3）。

纯函数：把 ``apply_detail_refresh`` 返回的 ``agg_summary``（浮动行区统计）转成一句
中文口径摘要，供 confirm 端点逐表回报、外壳展示。无 DB 依赖。
"""
from __future__ import annotations

from typing import Any

__all__ = ["agg_report_line", "_GROUP_DETAIL_LIMIT"]

# 明细段最多列出的条目数（组 / 企业），超过截断为「…等 N 家」（任务 8 中文回报口径）
_GROUP_DETAIL_LIMIT = 8


def _detail_segment(entries: list[dict[str, Any]], limit: int = _GROUP_DETAIL_LIMIT) -> str:
    """明细段：「：甲公司 2 行、乙公司 3 行」；超 limit 条截断为「…等 N 条」。"""
    parts: list[str] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        label = str(e.get("name") or e.get("label") or "").strip() or "（未填单位/类型）"
        rows = e.get("rows")
        parts.append(f"{label} {rows} 行" if isinstance(rows, int) else label)
        if len(parts) >= limit:
            break
    if not parts:
        return ""
    text = "、".join(parts)
    if len(entries) > limit:
        text += f"…等 {len(entries)} 条"
    return f"：{text}"


def agg_report_line(title: str, summary: dict[str, Any] | None) -> str:
    """一张表的汇总口径中文摘要，形如：

    - 「货币资金：范围 3 家企业，浮动行平汇 12 行：甲公司 2 行、乙公司 10 行」；
    - 「货币资金：范围 2 家企业，按「单位名称」归并 5 组（浮动行平汇 12 行）：甲公司 2 行、乙公司 3 行…」；
    - 固定行表 / 未启用三档（无 ``agg_summary``）：「货币资金：范围 3 家企业（固定行求和）」；
    - 跳过：「货币资金：范围内没有企业的浮动行来源，本次未写浮动行区」。

    ``summary`` 缺 ``scope_entity_count``（旧调用方 / 顶层直调）时只报口径不报家数。
    ``groups`` / ``entity_row_counts``（任务 8 溯源明细）存在时追加明细段；超过 8 条截断。
    """
    name = str(title or "").strip() or "该表"
    summary = summary or {}
    count = summary.get("scope_entity_count")
    base = f"范围 {count} 家企业" if isinstance(count, int) and count >= 0 else ""
    reason = summary.get("skipped_reason")
    if reason:
        return f"{name}：{reason}" if not base else f"{name}：{base}，{reason}"
    mode = summary.get("mode")
    if mode == "by_column":
        col = str(summary.get("merge_column") or "").strip()
        col_text = f"按「{col}」" if col else ""
        tail = f"{col_text}归并 {summary.get('merged_groups', 0)} 组（浮动行平汇 {summary.get('flatten_rows', 0)} 行）"
        detail = _detail_segment(summary.get("groups") or [])
        if warning := summary.get("subject_warning"):
            detail += f"；{warning}"
        return f"{name}：{tail}{detail}" if not base else f"{name}：{base}，{tail}{detail}"
    if mode == "flatten":
        tail = f"浮动行平汇 {summary.get('flatten_rows', 0)} 行"
        detail = _detail_segment(summary.get("entity_row_counts") or [])
        return f"{name}：{tail}{detail}" if not base else f"{name}：{base}，{tail}{detail}"
    # 无 agg_summary（未启用三档汇总）⇒ 固定行求和口径（R6.2 现状语义）
    tail = "固定行求和"
    return f"{name}：{tail}" if not base else f"{name}：{base}（{tail}）"