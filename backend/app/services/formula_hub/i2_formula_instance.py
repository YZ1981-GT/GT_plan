"""I2 开发支出：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

I2 开发支出。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_i2_sheet_code`（宿主 ``GtI2DevelopmentExpenditure.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注（上市 / 国企 / 国企·国有兜底，认 ``I2-note-listed`` / ``I2-note-soe`` 内部名）
→ 程序表 ``I2A`` → 编码 ``I2-n`` → 底稿目录。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_i2_sheet_code(sheet_name: Any) -> str:
    """I2 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"附注.*上市|I2-note-listed", name):
        return "附注上市"
    if re.search(r"附注.*国企|附注.*国有|I2-note-soe", name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if re.search(r"I2A", name):
        return "I2A"
    m = re.search(r"(I2-[0-9]+)", name)
    if m:
        return m.group(1)
    if re.search(r"底稿目录", name) or (re.search(r"\bI2\b", name) and "I2-" not in name and not re.search(r"I2A", name)):
        return "I2"
    return ""