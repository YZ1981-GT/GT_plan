"""H10 资产处置收益：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H10 资产处置收益。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h10_sheet_code`（与前端 ``h10SheetLabels.ts`` 的 ``extractH10SheetCode`` 逐行一致，
宿主 ``GtH10AssetDisposalIncome.vue`` 的 ``currentSheet`` 用的就是它）。

判定顺序与前端一致：底稿目录 → 附注披露（含「国有」或「国企」分附注国企，否则附注上市）→
编码 ``H10A`` / ``H10-1``~``H10-4``（JS ``\\d`` 只认 ASCII ⇒ ``[0-9]``）。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_NOTE = re.compile(r"附注披露")
# JS 的 \d 只认 ASCII ⇒ [0-9]
_CODE = re.compile(r"(H10A|H10-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h10_sheet_code(sheet_name: Any) -> str:
    """H10 页签名 → 分发键。顺序与 ``extractH10SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _NOTE.search(name):
        return "附注国企" if ("国有" in name or "国企" in name) else "附注上市"
    m = _CODE.search(name)
    return m.group(1).upper() if m else ""


