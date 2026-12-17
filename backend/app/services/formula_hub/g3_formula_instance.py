"""G3 应收股利：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G3 应收股利。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g3_sheet_code`（宿主 ``GtG3DividendReceivable.vue`` 内联 ``currentSheet`` 的逐行移植；
G3 没有路由函数）。判定顺序与宿主一致：底稿目录 → 完整Excel → 附注上市 → 附注国企 → 其余附注按有无
「国企」分 → 编码 ``G3A`` / ``G3-n``（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G3-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G3-note-soe|附注披露.*国企|附注.*国企")
_DIR = re.compile(r"底稿目录")
_WHOLE = re.compile(r"完整Excel|完整\s*Excel", re.IGNORECASE)
_CODE = re.compile(r"(G3A|G3-[0-9]+)")


def resolve_g3_sheet_code(sheet_name: Any) -> str:
    """G3 页签名 → 分发键。顺序与宿主 ``GtG3DividendReceivable`` 的 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _WHOLE.search(name):
        return "完整Excel"
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

