"""L2 应付利息：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

L2 应付利息。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_l2_sheet_code`（宿主 ``GtL2InterestPayable.vue`` 内联 ``currentSheet`` 逐行移植（判定顺序：底稿目录 → 编码正则 → 附注关键词 → 原名透传）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_l2_sheet_code(sheet_name: Any) -> str:
    """L2 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name) or "L2"
    if "底稿目录" in name:
        return "L2"
    m = re.search(r"L2(?:-\d+)?[A-Z]?$|L2$", name)
    if m:
        return m.group(0)
    if "上市" in name:
        return "附注上市"
    if "国企" in name:
        return "附注国企"
    return name
