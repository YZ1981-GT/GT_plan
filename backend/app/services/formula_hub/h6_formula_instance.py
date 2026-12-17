"""H6 固定资产清理：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H6 固定资产清理。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h6_sheet_code`（宿主 ``GtH6AssetDisposalClearing.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注上市 → 附注国企 → 附注兜底 → 程序表 ``H6A`` → 编码 ``H6-1``~``H6-4`` →
底稿目录 ``H6``。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"附注.*上市")
_SOE = re.compile(r"附注.*国企|附注.*国有")
_DIR = re.compile(r"底稿目录")
_PROC = re.compile(r"H6A")
_CODE = re.compile(r"(H6-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h6_sheet_code(sheet_name: Any) -> str:
    """H6 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if _PROC.search(name):
        return "H6A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if _DIR.search(name) or re.search(r"\bH6\b", name):
        return "H6"
    return ""


