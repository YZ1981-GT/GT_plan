"""I3 商誉：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

I3 商誉。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_i3_sheet_code`（宿主 ``GtI3Goodwill.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：附注（上市 / 国企·国有 / 兜底）→ 程序表 ``I3A`` → 「市场平均收益率」参考页
→ 编码 ``I3-n`` → 底稿目录。「参考数据」是 OO fallback 只读参考页，不挂公式。认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_i3_sheet_code(sheet_name: Any) -> str:
    """I3 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"附注.*上市", name):
        return "附注上市"
    if re.search(r"附注.*国企|国有企业", name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if ("国企" in name or "国有" in name) else "附注上市"
    if re.search(r"I3A", name):
        return "I3A"
    if re.search(r"市场平均收益率", name):
        return "参考数据"
    m = re.search(r"(I3-[0-9]+)", name)
    if m:
        return m.group(1)
    if re.search(r"底稿目录", name) or (re.search(r"\bI3\b", name) and "I3-" not in name and not re.search(r"I3A", name)):
        return "I3"
    return ""