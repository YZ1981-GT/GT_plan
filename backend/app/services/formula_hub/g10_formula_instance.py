"""G10 交易性金融负债：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G10 交易性金融负债。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g10_sheet_code`（宿主 ``GtG10TradingFinancialLiabilities.vue`` 内联 ``currentSheet`` 逐行移植）。

判定顺序与宿主一致：附注上市 → 附注国企 → 底稿目录 → 其余附注按有无「国企」分 → 编码 ``G10A`` / ``G10-n``
（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G10-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G10-note-soe|附注披露.*国企|附注.*国企")
_DIR = re.compile(r"G10-directory|底稿目录")
_CODE = re.compile(r"(G10A|G10-[0-9]+)")


def resolve_g10_sheet_code(sheet_name: Any) -> str:
    """G10 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if _DIR.search(name):
        return "底稿目录"
    if re.search(r"附注", name):
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

