"""G6 其他债权投资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G6 其他债权投资（一册三宿主：main / sppi / ecl）。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g6_sheet_code`。与 G4 同型：三宿主 ``currentSheet`` 输出小写英文分发键，这里合并移植、
归一到元数据表编码（main 认 G6A / G6-[1-4]、sppi 认 G6-[5-10]、ecl 认 G6-11~15，编码空间无重叠）。
⚠ main 的附注分支认「国企 / 国有」两种写法（宿主注释钉住）；ecl 宿主的 ``G6-1\d`` 先于 main 执行
（真实页签里只有 ecl 组含 G6-11~15，无重叠）。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G6-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G6-note-soe|附注.*国(企|有)")
_DIR = re.compile(r"G6-directory|底稿目录")
_MAIN_CODE = re.compile(r"(G6A|G6-[1-4])", re.IGNORECASE | re.ASCII)
_ECL_CODE = re.compile(r"G6-1(\d)", re.IGNORECASE)  # 清单默认名「…g6-11」是小写编码形态
_SPPI_CODE = re.compile(r"G6-(5|6|7|8|9|10)")
#: 宿主 SHEET_CODE_MAP（main）：编码 → 小写英文分发键
_KEY_TO_CODE = {
    "procedure": "G6A", "adjudication": "G6-1", "detail": "G6-2", "badDebtDetail": "G6-3", "adjustment": "G6-4",
    "disclosureListed": "附注上市", "disclosureSOE": "附注国企", "directory": "底稿目录",
}


def resolve_g6_sheet_code(sheet_name: Any) -> str:
    """G6 页签名 → 元数据表编码。三宿主判定合并移植（编码空间无重叠），顺序与各自宿主一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    m = _ECL_CODE.search(name)
    if m:
        return f"G6-1{m.group(1)}"
    m = _SPPI_CODE.search(name)
    if m:
        return f"G6-{m.group(1)}"
    if name in _KEY_TO_CODE:
        return _KEY_TO_CODE[name]
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if _DIR.search(name):
        return "底稿目录"
    if re.search(r"附注", name):
        return "附注国企" if re.search(r"国(企|有)", name) else "附注上市"
    m = _MAIN_CODE.search(name)
    if not m:
        return ""
    code = m.group(1).upper()
    return "G6A" if code == "G6A" else code

