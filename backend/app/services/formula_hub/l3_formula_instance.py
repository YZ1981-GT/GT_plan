"""L3 长期借款：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

L3 长期借款。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_l3_sheet_code`（宿主 ``GtL3LongTermLoans.vue`` 内联 ``currentSheet`` 逐行移植（判定顺序：底稿目录 → 编码正则 → 附注关键词 → 原名透传）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_l3_sheet_code(sheet_name: Any) -> str:
    """L3 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name) or "L3"
    if "底稿目录" in name:
        return "L3"
    m = re.search(r"L3(?:-\d+)?[A-Z]?$|L3$", name)
    if m:
        return m.group(0)
    if "上市" in name:
        return "附注上市"
    if "国企" in name:
        return "附注国企"
    return name
