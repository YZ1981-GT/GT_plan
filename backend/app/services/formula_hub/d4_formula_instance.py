"""D4 营业收入：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 1）。

只放页签名解析 :func:`resolve_d4_sheet_code`（前端 ``composables/useD4SheetRouting.resolveD4SheetCode`` 的逐行移植，
该函数是从宿主 GtD4OperatingRevenue 内联 currentSheet 原样抽出的；跨语言夹具 ``tests/fixtures/sheet_code_parity/d4.json``
由前端真函数生成，``test_sheet_code_parity`` 重放）。

判定顺序与前端一致：跳过页 → 访谈记录模板 → 末尾编码 → 附注（上市 / 国企或国有）→ 原名透传。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.formula_hub.d3_formula_instance import _is_skip_workpaper_sheet

#: JS ``/D4(?:-\d+)?[A-Z]?$|D4$|D0-5$/``：无 m 标志的 $ 只认串尾 ⇒ \Z；\d 只认 ASCII ⇒ [0-9]；leftmost 交替同 JS
_TAIL_CODE = re.compile(r"D4(?:-[0-9]+)?[A-Z]?\Z|D4\Z|D0-5\Z")


def resolve_d4_sheet_code(sheet_name: Any) -> str:
    """D4 页签名 → 内部分发键。顺序与前端 ``resolveD4SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _is_skip_workpaper_sheet(name):
        return "skip"
    if "访谈记录与核对" in name:
        return "D4-31T"
    m = _TAIL_CODE.search(name)
    if m:
        return m.group(0)
    if "上市" in name:
        return "附注上市"
    if "国企" in name or "国有" in name:
        return "附注国企"
    return name
