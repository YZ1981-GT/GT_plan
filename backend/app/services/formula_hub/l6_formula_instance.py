"""L6 专项应付款：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

L6 专项应付款。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_l6_sheet_code`（宿主 ``GtL6SpecialPayables.vue`` 内联 ``currentSheet`` 逐行移植（判定顺序：编码正则 → 附注关键词 → 原名透传）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_l6_sheet_code(sheet_name: Any) -> str:
    """L6 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name) or "L6"
    m = re.search(r"L6(?:-\d+)?[A-Z]?$|L6$", name)
    if m:
        return m.group(0)
    if "上市" in name:
        return "附注上市"
    if "国企" or "国有" in name in name:
        return "附注国企"
    return name
