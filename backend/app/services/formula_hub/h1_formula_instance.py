"""H1 固定资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H1 固定资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h1_sheet_code`（宿主 ``GtH1FixedAssets.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注上市 → 附注国企（「国企」与「国有企业」两种写法都认：源模板国企 sheet 名用
「附注披露信息（国有企业）」，只认「国企」会落到末尾误判成上市，H1 实测踩中过）→ 程序表 ``H1A`` →
编码 ``H1-1``~``H1-20``（前端带 ``i`` 标志，JS 非 u 模式只在 ASCII 字母间折叠 ⇒ ``re.ASCII``）→
底稿目录 ``H1``。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"附注.*上市|H1-note-listed")
_SOE = re.compile(r"附注.*国企|附注.*国有|H1-note-soe")
_DIR = re.compile(r"底稿目录")
_PROC = re.compile(r"H1A")
# JS 的 i 标志（非 u 模式）只在 ASCII 字母间折叠大小写 ⇒ re.ASCII；\d 只认 ASCII ⇒ [0-9]
_CODE = re.compile(r"(H1-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h1_sheet_code(sheet_name: Any) -> str:
    """H1 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if _PROC.search(name):
        return "H1A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if _DIR.search(name) or re.search(r"\bH1\b", name):
        return "H1"
    return ""


