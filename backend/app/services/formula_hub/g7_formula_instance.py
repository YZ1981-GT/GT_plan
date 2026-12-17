"""G7 长期股权投资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G7 长期股权投资（三宿主：main / equity-method / equity-subsidiary）。无展开维度、不读 checklist、
无勾稽产出，本模块只放页签名解析 :func:`resolve_g7_sheet_code`。main 宿主 ``currentSheet`` 输出小写英文
分发键（procedure / adjudication / detail / adjustment / disclosureListed / disclosureSOE / directory），
另两个宿主 ``sheetCode`` 输出 ``G7-n`` 编码（正则 ``G7-(\d+)`` 覆盖 1~18）。公式中心按元数据表编码组织
⇒ 合并移植、归一到编码键。⚠ main 宿主**没有 G7A 分支**（G7A 页签在 main 上走 grid 兜底），移植不补；
宿主中文附注名是精确 ``includes`` 匹配（三种写法），照搬。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED_EXACT = ("附注披露信息（上市公司）", "附注披露(上市)", "附注-上市")
_SOE_EXACT = ("附注披露信息（国企）", "附注披露(国企)", "附注-国企")
_DIR = re.compile(r"底稿目录")
_CODE = re.compile(r"G7-([0-9]+)")


def resolve_g7_sheet_code(sheet_name: Any) -> str:
    """G7 页签名 → 元数据表编码。三宿主判定合并移植，顺序与各自宿主一致。

    main 宿主没有 G7A / G7-n 之外的编码分支细节：中文附注名精确匹配 → 目录 → ``/G7A/i`` → ``G7-[1-3]``；
    equity-method / equity-subsidiary 宿主 ``G7-(\d+)`` 覆盖 1~18（含 main 的 1~3，语义相同）。
    """
    name = "" if sheet_name is None else str(sheet_name)
    if name in _LISTED_EXACT:
        return "附注上市"
    if name in _SOE_EXACT:
        return "附注国企"
    if _DIR.search(name):
        return "底稿目录"
    if re.search(r"G7A", name, re.IGNORECASE):
        return "G7A"
    m = _CODE.search(name)
    return f"G7-{m.group(1)}" if m else ""

