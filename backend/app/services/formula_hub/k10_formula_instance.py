"""K10 其他收益：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 6）。

K10 其他收益。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_k10_sheet_code`（宿主 ``GtK10OtherIncome.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：底稿目录 → 附注上市 → 附注国企 → 程序表 ``K10A`` →
编码 ``K10-1``~``K10-6`` → 底稿目录 ``K10``（无后缀）。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_LISTED = re.compile(r"附注.*上市")
_SOE = re.compile(r"附注.*国")
_PROC = re.compile(r"K10A")
# JS 正则 \d 只认 ASCII ⇒ [0-9]；\b 边界语义一致
_CODE = re.compile(r"(K10-[0-9]+)")


def resolve_k10_sheet_code(sheet_name: Any) -> str:
    """K10 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "K10"
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if _PROC.search(name):
        return "K10A"
    m = _CODE.search(name)
    if m:
        return m.group(1)
    if re.search(r"\bK10\b", name):
        return "K10"
    return ""
