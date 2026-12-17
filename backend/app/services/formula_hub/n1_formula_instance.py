"""N1 递延所得税资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

N1 递延所得税资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_n1_sheet_code`（宿主 ``GtN1DeferredTaxAssets.vue`` 的 ``currentSheet`` 委托 ``n1SheetRouting.ts`` 的
``normalizeN1SheetName``，判定语义逐行移植共享路由 ``composables/shared/cycleSheetRouting.ts``：
披露判定前置 → 底稿目录 → 编码正则 → 原名透传；宿主分发键是 ``index`` / ``procedure`` / ``disclosure-*``
内部键时由守卫侧做映射比对）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_n1_sheet_code(sheet_name: Any, wp_code: Any = None) -> str:
    """N1 页签名 → 分发键。与宿主 ``normalizeN1SheetName``（共享路由 ``cycleSheetRouting``）同判定。"""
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
    if name == "GT_Custom":
        return "skip"
    if name == "":
        return "index"
    m = re.search(r"(N1A|N1-[1-5]|N1)", name)
    key = m.group(1) if m else name
    if key == "N1":
        return "index"
    if key == "N1A":
        return "procedure"
    if "程序表" in name:
        return "procedure"
    return key
