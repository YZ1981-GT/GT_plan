"""J1 应付职工薪酬：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 5）。

J1 应付职工薪酬。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_j1_sheet_code`（宿主 ``j1/GtJ1EmployeeCompensation.vue`` 的 ``currentSheet`` 内联判定逐行移植；
J 系宿主在各自子目录，与其他循环的根目录 ``Gt*.vue`` 布局不同）。

判定顺序与宿主一致：程序表 ``J1A``（含「实质性程序表」关键词）→ IPO 提示 → 编码 ``J1-n`` →
附注（上市 / 国企·国有，宿主用原名键 ``J1附注(上市)`` / ``J1附注(国企)``）→ 底稿目录 ``J1-index``
→ 原名透传（宿主的 ``return sn`` 兜底：认不出的页签名原样返回，走 OnlyOffice 兜底）。
"""
from __future__ import annotations

import re
from typing import Any


def resolve_j1_sheet_code(sheet_name: Any) -> str:
    """J1 页签名 → 分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if re.search(r"\bJ1A\b", name) or "实质性程序表" in name:
        return "J1A"
    if "IPO" in name:
        return "IPO-tips"
    m = re.search(r"(J1-[0-9]+)", name)
    if m:
        return m.group(1)
    if "上市" in name:
        return "J1附注(上市)"
    if "国有" in name or "国企" in name:
        return "J1附注(国企)"
    if "目录" in name:
        return "J1-index"
    return name