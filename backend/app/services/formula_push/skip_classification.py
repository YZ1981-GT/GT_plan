"""公式推送 skip 原因分层（2026-12-21 公式管理 D~N 体检 #5）。

统一刷新摘要里 ``skipped`` 是一坨总数（和平物流实测 97 条），看起来像故障，其实
多数是「设计性跳过」（国企模板不写上市版披露表）、少数是「数据缺口」（无上年
试算表 / 四表无辅助维度）或「配置缺口」（模板无章节 / 标题不匹配 / 表名不匹配）。
本模块把 skip 原因归到三档，供 refresh 摘要附 ``skip_categories`` 展示，避免用户
把正常跳过当缺陷排障。
"""
from __future__ import annotations

import re

#: 三档：
#: - design   设计性跳过（模板/规则约定不写，不是问题）
#: - data     数据缺口（本年无该科目/上年数据/辅助维度）
#: - config   配置缺口（模板/规则对不上，值得排查）
CATEGORY_LABELS: dict[str, str] = {
    "design": "设计性跳过",
    "data": "数据缺口",
    "config": "配置缺口",
}

_DESIGN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"国企模板|上市版披露表|不写上市"),
    re.compile(r"附注模板类型.*没有对应"),
    re.compile(r"没有「.*」行（.*按实际内容出行"),
    re.compile(r"没有「[^」]*」行（公式推送不新建行"),
    re.compile(r"没有可归集"),
    re.compile(r"不按 0 重算"),
    re.compile(r"披露表保持手工填写"),
    re.compile(r"分册\s*\S+\s*在本项目不存在"),
)
_DATA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"没有 \d{4} 年试算表|没有上年项目|上期"),
    re.compile(r"无此科目|没有该科目"),
    re.compile(r"尚未建立|还没有行|没有.*明细"),
    re.compile(r"未取到该行数值"),
    re.compile(r"明细中没有该行"),
)
_CONFIG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"是「[^」]*」章节，不是「"),
    re.compile(r"不是「[^」]*」章节|章节标题"),
    re.compile(r"里没有「[^」]*」表"),
    re.compile(r"尚未生成「[^」]*」"),
    re.compile(r"无法定位|缺少.*表定义"),
    re.compile(r"表缺少「[^」]*」列|找不到唯一"),
)


def classify_skip_reason(reason: str | None) -> str:
    """把一条 skip 原因归到 design / data / config 三档之一。

    判定顺序：config → data → design；都不命中归 ``other``（保守，不硬塞）。
    """
    text = str(reason or "")
    if not text:
        return "other"
    for pat in _CONFIG_PATTERNS:
        if pat.search(text):
            return "config"
    for pat in _DATA_PATTERNS:
        if pat.search(text):
            return "data"
    for pat in _DESIGN_PATTERNS:
        if pat.search(text):
            return "design"
    return "other"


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
