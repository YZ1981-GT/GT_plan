"""I1 无形资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

I1 无形资产。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_i1_sheet_code`（宿主 ``GtI1IntangibleAssets.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注（上市 / 国企 / 国企·国有兜底，认 ``I1-note-listed`` / ``I1-note-soe`` 内部名）
→ 程序表 ``I1A`` → 审定表（关键词「审定表」或 ``Adjudication_I1``）→ 编码 ``I1-n`` → 底稿目录
→ 裸 ``I1``。「市场平均收益率」参考页等 OO fallback 不在宿主判定内（I3 才有）。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_i1_sheet_code(sheet_name: Any) -> str:
    """I1 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"附注.*上市|I1-note-listed", name):
        return "附注上市"
    if re.search(r"附注.*国企|附注.*国有|I1-note-soe", name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if re.search(r"I1A", name):
        return "I1A"
    if re.search(r"审定表|Adjudication_I1", name):
        return "I1-1"
    m = re.search(r"(I1-[0-9]+)", name)
    if m:
        return m.group(1)
    if re.search(r"底稿目录|Tab_Index", name):
        return "I1"
    if re.search(r"\bI1\b", name) and "I1-" not in name and not re.search(r"I1A", name):
        return "I1"
    return ""