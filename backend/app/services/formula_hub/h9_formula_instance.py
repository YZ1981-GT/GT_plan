"""H9 租赁负债：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 4）。

H9 租赁负债。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_h9_sheet_code`（宿主 ``GtH9LeaseLiabilities.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：底稿目录 → 附注上市 → 附注国企 → 程序表 ``H9A`` → 编码 ``H9-1``~``H9-4`` /
``H9-6`` → 关键词兜底（租赁负债明细 → H9-2 / 未确认融资费用明细 → H9-3 / 调整分录 → H9-4 /
摊销表 → 摊销表 / 关联 → H9-6）→ 底稿目录 ``H9``。「摊销表」是纯前端计算视图（无物理 sheet）。
认不出返回空串。
"""
from __future__ import annotations

import re
from typing import Any

_DIR = re.compile(r"底稿目录")
_LISTED = re.compile(r"附注.*上市")
_SOE = re.compile(r"附注.*国企|附注.*国有")
_PROC = re.compile(r"H9A")
_CODE = re.compile(r"(H9-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_h9_sheet_code(sheet_name: Any) -> str:
    """H9 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _DIR.search(name):
        return "H9"
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if _PROC.search(name):
        return "H9A"
    m = _CODE.search(name)
    if m:
        return m.group(1).upper()
    if re.search(r"租赁负债明细", name):
        return "H9-2"
    if re.search(r"未确认融资费用明细", name):
        return "H9-3"
    if re.search(r"调整分录", name):
        return "H9-4"
    if re.search(r"摊销表", name):
        return "摊销表"
    if re.search(r"关联", name):
        return "H9-6"
    if _DIR.search(name) or re.search(r"\bH9\b", name):
        return "H9"
    return ""


