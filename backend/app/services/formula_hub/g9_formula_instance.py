"""G9 其他非流动金融资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G9 其他非流动金融资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g9_sheet_code`（前端 ``composables/g9SheetLabels.ts`` 的 ``extractG9SheetCode`` 逐行移植）。

判定顺序与前端一致：底稿目录 → 「附注披露」（按「国企 / 国有」分）→ 编码 ``G9A`` / ``G9-n``（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_NOTE = re.compile(r"附注披露")
_CODE = re.compile(r"(G9A|G9-[0-9]+)")


def resolve_g9_sheet_code(sheet_name: Any) -> str:
    """G9 页签名 → 分发键。顺序与前端 ``extractG9SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _NOTE.search(name):
        return "附注国企" if re.search(r"国企|国有", name) else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

