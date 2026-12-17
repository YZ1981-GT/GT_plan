"""G8 其他权益工具投资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G8 其他权益工具投资。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g8_sheet_code`（前端 ``composables/g8SheetLabels.ts`` 的 ``extractG8SheetCode`` 逐行移植）。

判定顺序与前端一致：空名 → 参考中证协 → **国企判定前置**（「国企」「国有企业」都认）→ 上市 → 底稿目录 →
其余附注一律上市 → 编码 ``G8A`` / ``G8-n``（无 ``i`` 标志）。
"""
from __future__ import annotations

import re
from typing import Any

_REF = re.compile(r"参考中证协|非上市公司股权估值|参考.*估值指引")
_SOE = re.compile(r"G8-note-soe|附注.*(国企|国有)")
_LISTED = re.compile(r"G8-note-listed|附注披露.*上市|附注.*上市")
_DIR = re.compile(r"G8-directory|底稿目录")
_CODE = re.compile(r"(G8A|G8-[0-9]+)")


def resolve_g8_sheet_code(sheet_name: Any) -> str:
    """G8 页签名 → 分发键。顺序与前端 ``extractG8SheetCode`` 逐行一致（国企判定前置、空名先返回）。"""
    if not sheet_name:
        return ""
    name = str(sheet_name)
    if _REF.search(name):
        return "参考中证协"
    if _SOE.search(name):
        return "附注国企"
    if _LISTED.search(name):
        return "附注上市"
    if _DIR.search(name):
        return "底稿目录"
    if re.search(r"附注", name):
        return "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""

