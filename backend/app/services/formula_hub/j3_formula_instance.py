"""J3 股份支付：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

J3 股份支付。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_j3_sheet_code`（宿主 ``j3/GtJ3ShareBasedPayment.vue`` 的 ``currentSheet`` 内联判定逐行移植）。

判定顺序与宿主一致：程序表 ``J3A``（含「实质性程序表」关键词）→ IPO 要点（IPO / 股权激励工具 / 首发）
→ 编码 ``J3-n`` → 底稿目录（含「目录」或恰为 ``J3``）→ 原名透传（宿主的 ``return sn`` 兜底）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_j3_sheet_code(sheet_name: Any) -> str:
    """J3 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"\bJ3A\b", name) or "实质性程序表" in name:
        return "J3A"
    if "IPO" in name or "股权激励工具" in name or "首发" in name:
        return "J3-IPO"
    m = re.search(r"(J3-[0-9]+)", name)
    if m:
        return m.group(1)
    if "目录" in name or name == "J3":
        return "J3"
    return name