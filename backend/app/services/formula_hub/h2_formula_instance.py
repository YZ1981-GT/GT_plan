"""H2 在建工程：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H2 在建工程。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h2_sheet_code`（宿主 ``GtH2ConstructionInProgress.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注上市 → 附注国企 → 附注兜底 → 程序表 ``H2A`` → 编码 ``H2-1``~``H2-17`` →
底稿目录 ``H2``。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"附注.*上市|H2-note-listed")
_SOE = re.compile(r"附注.*国企|附注.*国有|H2-note-soe")
_DIR = re.compile(r"底稿目录")
_PROC = re.compile(r"H2A")
_CODE = re.compile(r"(H2-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h2_sheet_code(sheet_name: Any) -> str:
    """H2 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if _PROC.search(name):
        return "H2A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if _DIR.search(name) or re.search(r"\bH2\b", name):
        return "H2"
    return ""


