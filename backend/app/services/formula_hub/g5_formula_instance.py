"""G5 长期应收款：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G5 长期应收款。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g5_sheet_code`（前端 ``composables/g5SheetLabels.ts`` 的 ``extractG5SheetCode`` 逐行移植）。

判定顺序与前端一致：**国企判定前置**（「国企」「国有企业」都认，24 份源模板用后者），再上市 → 其余附注
一律上市（前端 ``if (/附注/) return 附注上市``，照搬）→ 编码 ``G5A`` / ``G5-1..12`` / ``G5-[1-9]``
（``i`` 标志；正则交替序照抄，10~12 优先于个位）。
"""
from __future__ import annotations

import re
from typing import Any

_SOE = re.compile(r"G5-note-soe|附注.*(国企|国有)")
_LISTED = re.compile(r"G5-note-listed|附注披露.*上市|附注.*上市")
_DIR = re.compile(r"底稿目录")
_CODE = re.compile(r"(G5A|G5-1[0-2]|G5-[1-9])", re.IGNORECASE | re.ASCII)


def resolve_g5_sheet_code(sheet_name: Any) -> str:
    """G5 页签名 → 分发键。顺序与前端 ``extractG5SheetCode`` 逐行一致（国企判定前置）。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _SOE.search(name):
        return "附注国企"
    if _LISTED.search(name):
        return "附注上市"
    if re.search(r"附注", name):
        return "附注上市"
    m = _CODE.search(name)
    return m.group(1).upper() if m else ""

