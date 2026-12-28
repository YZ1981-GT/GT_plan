"""公式推送 skip 原因分层（2026-12-21 公式管理 D~N 体检 #5）。

统一刷新摘要里 ``skipped`` 是一坨总数（和平物流实测 97 条），看起来像故障，其实
多数是「设计性跳过」（国企模板不写上市版披露表、零值不补空行）、少数是「数据缺口」
（无上年试算表 / 无此科目 / 明细未建立）、「配置缺口」（模板无章节 / 标题不匹配 /
表名不匹配），以及并发冲突（``conflict``）与写入归属拒写（``blocked``）。

分类口径只在这里维护：公式推送运行明细（``PushItem.as_dict`` 的 ``category``）、
统一刷新摘要的 ``skip_categories`` / ``review_reasons``、附注离屏刷新摘要都走
:func:`classify_push_item` / :func:`classify_skip_reason`，同一批次逐条原因与回执计数
可以互相核对。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

#: 类别 → 中文标签。前端 ``SKIP_CATEGORY_LABELS`` 保持同一口径。
CATEGORY_LABELS: dict[str, str] = {
    "design": "设计性跳过",
    "data": "数据缺口",
    "config": "配置缺口",
    "conflict": "并发冲突",
    "blocked": "归属拒写",
    "other": "其他",
}

#: 与 ``RunResult.skipped_count`` 相同的动作集合（冲突、归属拒写也计入 skipped_count）。
SKIP_LIKE_ACTIONS: frozenset[str] = frozenset({"skipped", "conflict", "blocked"})

# ── 并发冲突 / 拒写（保护） ───────────────────────────────────────────────
_CONFLICT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"并发修改|并发冲突"),
)
_BLOCKED_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"公式推送不改写"),  # 底稿复核通过/归档、附注已确认
    re.compile(r"整节人工覆盖|标记了整节人工覆盖"),
    re.compile(r"建骨架会遮挡原数据"),
)

# ── 模板 / 口径不适用：属于设计性跳过，不能因为原因里带「没有…明细」被当缺数 ──
_TEMPLATE_NOT_APPLICABLE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"国企模板|上市版披露表|不写上市|上市版"),
    re.compile(r"附注模板类型.*没有对应"),
    re.compile(r"分册\s*\S+\s*在本项目不存在"),
    re.compile(r"口径没有.*披露表|没有这张底稿的披露表|不适用于本项目口径|章节不适用于"),
)

# ── 真实数据缺口（可补数据 / 补导入 / 补明细）：优先于普通设计性跳过 ──────
# 组合原因（如「取数为 0 不补空行」+「没有 2024 年试算表」）仍必须归数据缺口。
_HARD_DATA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"没有\s*\d{4}\s*年试算表|没有上年项目|上期列是上年年初余额|本年试算表没有"),
    re.compile(r"损益类上期发生额取上年试算表"),
    re.compile(r"无此科目|没有该科目"),
    re.compile(r"尚未建立|还没有行|明细数据缺失|未取到该行数值|明细中没有该行"),
    re.compile(r"试算表尚未生成"),
    re.compile(r"没有\s*(?!这张底稿的披露表)[^\s，。；]*\s*底稿"),  # 本项目没有 D2 底稿
)

# ── 配置缺口（规则 / 模板对不上，值得排查） ──────────────────────────────
_CONFIG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"是「[^」]*」章节，不是「"),
    re.compile(r"不是「[^」]*」章节|章节标题"),
    re.compile(r"里没有「[^」]*」表"),
    re.compile(r"仅旧模板中存在"),
    re.compile(r"没有「[^」]*」表定义"),
    re.compile(r"尚未生成「[^」]*」"),
    re.compile(r"在定位后已不存在"),
    re.compile(r"无法定位|缺少.*表定义"),
    re.compile(r"表缺少「[^」]*」列|找不到唯一"),
    re.compile(r"取数行没有「[^」]*」的值"),
    re.compile(r"同一格不能由多条取数|都对上附注"),
)

# ── 正常设计性跳过（不是缺陷，也不需要补数据） ──────────────────────────
_DESIGN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"按实际内容出行|不补空行|取数为 0|取数为0"),
    re.compile(r"不按 0 重算|公式推送不新建行|没有可归集"),
    re.compile(r"披露表保持手工填写|人工填写|人工覆盖|已有人工填写"),
    re.compile(r"表里有 \d+ 个合计行.*不兜底|不知道科目余额该写哪一行"),
    re.compile(r"本科目取数为 0，表里已有其他明细行"),
)

# ── 一般数据缺口（兜底；模板不适用已在前一步排除） ───────────────────────
_DATA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"没有[^；，。]*明细"),
    re.compile(r"明细.*缺失"),
)


def classify_skip_reason(reason: str | None) -> str:
    """把一条 skip 原因归到 design / data / config / conflict / blocked / other。

    判定顺序：冲突/拒写信号 → 模板不适用（design）→ 配置缺口 → 硬数据缺口
    → 普通设计性跳过 → 一般数据缺口 → other（保守，不硬塞）。
    """
    text = str(reason or "").strip()
    if not text:
        return "other"
    if any(pat.search(text) for pat in _CONFLICT_PATTERNS):
        return "conflict"
    if any(pat.search(text) for pat in _BLOCKED_PATTERNS):
        return "blocked"
    if any(pat.search(text) for pat in _TEMPLATE_NOT_APPLICABLE_PATTERNS):
        return "design"
    if any(pat.search(text) for pat in _CONFIG_PATTERNS):
        return "config"
    if any(pat.search(text) for pat in _HARD_DATA_PATTERNS):
        return "data"
    if any(pat.search(text) for pat in _DESIGN_PATTERNS):
        return "design"
    if any(pat.search(text) for pat in _DATA_PATTERNS):
        return "data"
    return "other"


def classify_push_item(action: str | None, reason: str | None) -> str:
    """按动作 + 原因给单条推送结果分类（动作本身决定 conflict / blocked）。"""
    act = str(action or "").strip()
    if act == "blocked":
        return "blocked"
    if act == "conflict":
        return "conflict"
    return classify_skip_reason(reason)


def summarize_skip_items(items: Iterable[Any]) -> tuple[dict[str, int], list[dict[str, Any]], list[dict[str, Any]]]:
    """聚合一次推送的跳过分类、待检查原因和 Top 原因。

    只统计 :data:`SKIP_LIKE_ACTIONS`（skipped / conflict / blocked），合计与
    ``RunResult.skipped_count`` 一致；分类与 ``PushItem.as_dict()["category"]``
    使用同一个 :func:`classify_push_item`。
    """
    counts: Counter[str] = Counter()
    grouped: Counter[tuple[str, str]] = Counter()
    reason_totals: Counter[str] = Counter()
    for item in items:
        action = str(getattr(item, "action", "") or "")
        if action not in SKIP_LIKE_ACTIONS:
            continue
        reason = str(getattr(item, "reason", "") or "").strip()
        category = classify_push_item(action, reason)
        counts[category] += 1
        grouped[(category, reason)] += 1
        reason_totals[reason] += 1
    review_reasons = [
        {"category": category, "reason": reason, "count": count}
        for (category, reason), count in grouped.most_common()
        if category != "design"
    ]
    top_reasons = [
        {"reason": reason, "count": count}
        for reason, count in reason_totals.most_common(5)
    ]
    return dict(counts.most_common()), review_reasons, top_reasons


def summarize_skip_categories(skip_reasons: list[str]) -> dict[str, int]:
    """把一批 skip 原因归成 ``{类别: 条数}``（只含非零项，按条数降序）。"""
    counts: dict[str, int] = {}
    for reason in skip_reasons:
        cat = classify_skip_reason(reason)
        counts[cat] = counts.get(cat, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def format_skip_label(key: str) -> str:
    """类别 key → 中文标签（未知 key 原样返回）。"""
    return CATEGORY_LABELS.get(key, key)
