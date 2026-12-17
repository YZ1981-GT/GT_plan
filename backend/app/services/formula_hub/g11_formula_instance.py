"""G11 投资收益：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G11 投资收益。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g11_sheet_code`（宿主 ``GtG11InvestmentIncome.vue`` 内联 ``currentSheet`` 逐行移植）。

判定顺序与宿主一致：底稿目录 → 「附注披露」（宿主只认「国企」不认「国有」，照搬）→ 编码 ``G11A`` / ``G11-n``
（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_NOTE = re.compile(r"附注披露")
_CODE = re.compile(r"(G11A|G11-[0-9]+)")


def resolve_g11_sheet_code(sheet_name: Any) -> str:
    """G11 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _NOTE.search(name):
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

