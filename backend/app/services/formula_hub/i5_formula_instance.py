"""I5 其他非流动资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

I5 其他非流动资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_i5_sheet_code`（宿主 ``GtI5OtherNoncurrentAssets.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：底稿目录 → 附注（上市 / 国企，只认「国」字）→ 程序表 ``I5A`` →
编码 ``I5-n`` → 裸 ``I5``。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_i5_sheet_code(sheet_name: Any) -> str:
    """I5 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"底稿目录", name):
        return "I5"
    if re.search(r"附注.*上市", name):
        return "附注上市"
    if re.search(r"附注.*国", name):
        return "附注国企"
    if re.search(r"I5A", name):
        return "I5A"
    m = re.search(r"(I5-[0-9]+)", name)
    if m:
        return m.group(1)
    if re.search(r"底稿目录", name) or (re.search(r"\bI5\b", name) and "I5-" not in name and not re.search(r"I5A", name)):
        return "I5"
    return ""