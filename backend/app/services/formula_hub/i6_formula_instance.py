"""I6 研发费用：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

I6 研发费用。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_i6_sheet_code`（宿主 ``GtI6ResearchDevelopmentExpense.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：底稿目录 → 附注（上市 / 国企；宿主按披露页签可见性回退底稿目录，
公式中心场景下可见性恒为真，只移植键判定）→ 程序表 ``I6A`` → 编码 ``I6-n`` → 裸 ``I6``。
认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_i6_sheet_code(sheet_name: Any) -> str:
    """I6 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致（披露可见性回退不移植，见模块注释）。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"底稿目录", name):
        return "I6"
    if re.search(r"附注.*上市", name):
        return "附注上市"
    if re.search(r"附注.*国", name):
        return "附注国企"
    if re.search(r"I6A", name):
        return "I6A"
    m = re.search(r"(I6-[0-9]+)", name)
    if m:
        return m.group(1)
    if re.search(r"底稿目录", name) or (re.search(r"\bI6\b", name) and "I6-" not in name and not re.search(r"I6A", name)):
        return "I6"
    return ""