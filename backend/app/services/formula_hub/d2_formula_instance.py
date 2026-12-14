"""D2 应收账款：公式中心「实例公式清单」的科目定义（spec formula-center-generalization-and-coverage C8 第 4 步）。

D2 无展开维度、不读 checklist，本模块只放页签名解析 :func:`resolve_d2_sheet_code`（前端
``d2Constants.normalizeD2SheetName`` 的逐行移植，契约见 ``__tests__/d2SheetRouting.spec.ts``）。
``formula_subjects.SUBJECTS["D2"]`` 登记它（任务 15.1）；共用页签取 ``wp_surfaced_d.D2_SHARED_SHEETS``，
值绑定在 :mod:`d2_value_bindings`，勾稽产出 ``d2_note_main.subject_checks``。
"""
from __future__ import annotations

import re
from typing import Any

# JS 正则无 m 标志时 ``$`` 只认串尾、``\d`` 只认 ASCII ⇒ 用 ``\Z`` 与 ASCII 模式
_CODE_RE = re.compile(r"D2(?:-\d+)?[A-Z]?\Z|D2A\Z", re.ASCII)


def resolve_d2_sheet_code(sheet_name: Any) -> str:
    """D2 页签名 → 内部分发键。附注披露页签必须先于尾部编码判定（尾部带 ``D2-1`` 的披露页签不能判成审定表）。"""
    name = str(sheet_name) if sheet_name else "D2"
    if "目录" in name:
        return "目录"
    if "附注" in name:
        if "上市" in name:
            return "附注上市"
        if "国企" in name or "国有" in name:
            return "附注国企"
    code = _CODE_RE.search(name)
    if code:
        return code.group(0)
    if "上市" in name:
        return "附注上市"
    if "国企" in name or "国有" in name:
        return "附注国企"
    if "截止" in name:
        return "截止测试"
    if name == "D2" or name.startswith("D2 "):
        return "D2"
    return name
