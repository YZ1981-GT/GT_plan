"""G1 交易性金融资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G1 交易性金融资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g1_sheet_code`（前端 ``composables/g1SheetLabels.ts`` 的 ``extractG1SheetCode`` 逐行移植）。

判定顺序与前端一致：底稿目录 → 附注上市 → 附注国企 → 其余附注按有无「国企」分 → 「调整分录」→ G1-3 →
编码 ``G1A`` / ``G1-n``（前端带 ``i`` 标志，JS 非 u 模式只在 ASCII 字母间折叠 ⇒ ``re.ASCII``）。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G1-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G1-note-soe|附注披露.*国企|附注.*国企")
_DIR = re.compile(r"底稿目录")
_ADJUST = re.compile(r"调整分录")
# JS 的 i 标志（非 u 模式）只在 ASCII 字母间折叠大小写 ⇒ re.ASCII；\d 只认 ASCII ⇒ [0-9]
_CODE = re.compile(r"(G1A|G1-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_g1_sheet_code(sheet_name: Any) -> str:
    """G1 页签名 → 分发键。顺序与前端 ``extractG1SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if "国企" in name else "附注上市"
    if _ADJUST.search(name):
        return "G1-3"
    m = _CODE.search(name)
    return m.group(1).upper() if m else ""

