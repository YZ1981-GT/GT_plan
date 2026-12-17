"""H8 使用权资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H8 使用权资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h8_sheet_code`（宿主 ``GtH8RightOfUseAssets.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注上市 → 附注国企 → 附注兜底 → 程序表 ``H8A`` → 编码 ``H8-1``~``H8-14`` →
底稿目录 ``H8``。认不出返回空串。「H8↔H9联动」是宿主自带的联动核对页签（无物理 sheet），
页签名就是键本身，经兜底分支回不了键 ⇒ 与宿主一致返回空串（联动核对不在清单里单独成表，
其条目挂在 ``H8-1``）。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"附注.*上市")
_SOE = re.compile(r"附注.*国企|附注.*国有")
_DIR = re.compile(r"底稿目录")
_PROC = re.compile(r"H8A")
_CODE = re.compile(r"(H8-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h8_sheet_code(sheet_name: Any) -> str:
    """H8 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if _PROC.search(name):
        return "H8A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if _DIR.search(name) or re.search(r"\bH8\b", name):
        return "H8"
    return ""


