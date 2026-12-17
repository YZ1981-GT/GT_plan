"""G12 套期：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G12 套期。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g12_sheet_code`（宿主 ``GtG12NetHedgeGains.vue`` 内联 ``currentSheet`` 逐行移植）。

判定顺序与宿主一致：底稿目录 → 「附注披露」（「国企」「国有企业」都认，宿主注释钉住）→ 编码 ``G12A`` /
``G12-n``（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_NOTE = re.compile(r"附注披露")
_SOE_ALT = re.compile(r"国企|国有")
_CODE = re.compile(r"(G12A|G12-[0-9]+)")


def resolve_g12_sheet_code(sheet_name: Any) -> str:
    """G12 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _NOTE.search(name):
        return "附注国企" if _SOE_ALT.search(name) else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

