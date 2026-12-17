"""J2 长期应付职工薪酬（设定受益计划）：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

J2 长期应付职工薪酬。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_j2_sheet_code`（宿主 ``j2/GtJ2DefinedBenefitPlan.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：程序表 ``J2A``（含「实质性程序表」关键词）→ 底稿目录 → 编码 + 关键词
（``J2-n`` 或 审定表 / 明细表 / 调整分录 / 计提·检查表）→ 附注（上市 / 国企·国有，宿主用原名键）→
锚定编码 ``^J2-n`` → 原名透传（宿主的 ``return sn`` 兜底：认不出的页签名原样返回）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_j2_sheet_code(sheet_name: Any) -> str:
    """J2 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"\bJ2A\b", name) or "实质性程序表" in name:
        return "J2A"
    if "底稿目录" in name:
        return "底稿目录"
    if re.search(r"(?:^|[^A-Z0-9])J2-1(?![0-9])", name) or "审定表" in name:
        return "J2-1"
    if re.search(r"(?:^|[^A-Z0-9])J2-2(?![0-9])", name) or "明细表" in name:
        return "J2-2"
    if re.search(r"(?:^|[^A-Z0-9])J2-3(?![0-9])", name) or "调整分录" in name:
        return "J2-3"
    if re.search(r"(?:^|[^A-Z0-9])J2-4(?![0-9])", name) or "计提" in name or "检查表" in name:
        return "J2-4"
    if "上市" in name:
        return "J2附注(上市)"
    if "国有" in name or "国企" in name:
        return "J2附注(国企)"
    m = re.search(r"^(J2-[0-9]+)", name)
    return m.group(1) if m else name