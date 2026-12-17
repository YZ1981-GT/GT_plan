"""H4 工程物资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H4 工程物资。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h4_sheet_code`（宿主 ``GtH4EngineeringMaterials.vue`` 的 ``currentSheet`` 内联判定逐行移植；
宿主比其他 H 系多认 ``H4-6A`` / ``H4-6B`` 监盘变体键，但这两键不挂公式、不在页签清单里）。

判定顺序与宿主一致：附注上市 → 附注国企 → 附注兜底 → 程序表 ``H4A`` → 编码 ``H4-数字[字母]`` →
底稿目录 ``H4``。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"附注.*上市")
_SOE = re.compile(r"附注.*国企|附注.*国有")
_DIR = re.compile(r"底稿目录")
_PROC = re.compile(r"H4A")
_CODE = re.compile(r"(H4-[0-9]+[A-Z]?)", re.IGNORECASE | re.ASCII)


def resolve_h4_sheet_code(sheet_name: Any) -> str:
    """H4 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if _PROC.search(name):
        return "H4A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if _DIR.search(name) or re.search(r"\bH4\b", name):
        return "H4"
    return ""


