"""N4 税金及附加：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

N4 税金及附加。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_n4_sheet_code`（宿主 ``GtN4TaxesAndSurcharges.vue`` 的 ``currentSheet`` 委托 ``n4SheetRouting.ts`` 的
``normalizeN4SheetName``，判定语义逐行移植共享路由 ``composables/shared/cycleSheetRouting.ts``：
披露判定前置 → 底稿目录 → 编码正则 → 原名透传；宿主分发键是 ``index`` / ``procedure`` / ``disclosure-*``
内部键时由守卫侧做映射比对）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_n4_sheet_code(sheet_name: Any, wp_code: Any = None) -> str:
    """N4 页签名 → 分发键。与宿主 ``normalizeN4SheetName``（共享路由 ``cycleSheetRouting``）同判定。"""
    name = "" if sheet_name is None else str(sheet_name)
    if not name:
        name = "" if wp_code is None else str(wp_code)
    # 披露判定前置于编码正则（共享路由语义：披露 tab 名尾部可带编码）
    if "附注" in name:
        if "上市" in name:
            return "附注(上市)"
        if any(t in name for t in ("国企", "国有", "國企")):
            return "附注(国企)"
    if "底稿目录" in name:
        return "底稿目录"
    m = re.search(r"(N4A|O2A|N4-[1-3]|N4)", name)
    return m.group(1) if m else name
