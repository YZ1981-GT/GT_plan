"""G2 应收利息：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G2 应收利息。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g2_sheet_code`（前端 ``composables/g2SheetLabels.ts`` 的 ``extractG2SheetCode`` 逐行移植）。

判定顺序与前端一致：底稿目录 → 附注上市 → 附注国企 → 其余附注按有无「国企」分 → 编码 ``G2A`` / ``G2-n``
（``i`` 标志）。⚠ 页签清单默认名「坏账准备测算（预期信用损失）G2-ECL」前端正则 ``G2-\d+`` 匹配不到
⇒ 解析返回空串、G2-ECL 表在实例清单被过滤（与前端判定逐字一致，不修；守卫用例钉住该行为）。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G2-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G2-note-soe|附注披露.*国企|附注.*国企")
_DIR = re.compile(r"底稿目录")
_CODE = re.compile(r"(G2A|G2-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_g2_sheet_code(sheet_name: Any) -> str:
    """G2 页签名 → 分发键。顺序与前端 ``extractG2SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "底稿目录"
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if re.search(r"附注", name):
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE.search(name)
    return m.group(1).upper() if m else ""

