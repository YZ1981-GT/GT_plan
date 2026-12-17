"""M6 利润分配—未分配利润：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 7）。

M6 利润分配—未分配利润。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_m6_sheet_code`（宿主 ``GtM6RetainedEarnings.vue`` 内联 ``currentSheet`` 逐行移植：编码 → 程序表 → 附注 → 底稿目录 → 原名透传；
宿主分发键是 ``index`` / ``procedure`` / ``disclosure-*`` 内部键，守卫侧做映射比对）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_m6_sheet_code(sheet_name: Any) -> str:
    """M6 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if "Q6A" in name and "修订前" in name:
        return "skip-q6a"
    m = re.search(r"M6-[1-4]", name)
    if m:
        return m.group(0)
    if re.search(r"M6A", name) or "实质性程序表" in name:
        return "procedure"
    if "上市公司" in name:
        return "disclosure-listed"
    if "国有企业" in name:
        return "disclosure-soe"
    if "底稿目录" in name or name == "M6" or name == "":
        return "index"
    return name
