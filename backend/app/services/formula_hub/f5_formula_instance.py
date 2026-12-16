"""F5 营业成本：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

F5 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_f5_sheet_code`：
宿主 ``GtF5CostOfSales.vue`` 内联 ``currentSheet`` 计算的逐行移植
（``props.sheetName || props.wpCode`` 后 ``name.match(/(F5A|F5-\\d+)/)``，取第一个捕获组，无匹配返回空串）。
F5 没有附注页签、没有跳过页 / 目录分支（``GT_Custom``、``底稿目录`` 都落到无匹配返回空串，实例清单丢弃空串）。
"""
from __future__ import annotations

import re
from typing import Any

#: JS ``/(F5A|F5-\d+)/``：\d 只认 ASCII ⇒ [0-9]；不锚定，取最左匹配（同 JS ``match``）
_CODE = re.compile(r"(F5A|F5-[0-9]+)")


def resolve_f5_sheet_code(sheet_name: Any) -> str:
    """F5 页签名 → 内部分发键。与宿主 ``GtF5CostOfSales`` 的 ``currentSheet`` 逐行一致。"""
    name = str(sheet_name) if sheet_name else ""
    m = _CODE.search(name)
    return m.group(1) if m else ""