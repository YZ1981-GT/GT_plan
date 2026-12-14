"""D3 预收账款：公式中心「实例公式清单」的科目定义（spec d3-formula-center-onboarding-pilot C1 / C2）。

D3 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_d3_sheet_code`
（前端 ``composables/useD3SheetRouting.resolveD3SheetCode`` 的逐行移植，契约见
``__tests__/useD3SheetRouting.spec.ts``；跨语言夹具见任务 2.3 的 ``d3_sheet_code_parity.json``）。

判定顺序与前端一致（顺序即语义，改动前先对前端）：
跳过页（``GT_Custom`` 等占位）→ 空名 → 主入口 ``D3`` → 目录 → 尾部编码 ``D3A`` / ``D3-n`` →
附注（上市 / 国企或国有）→ 关键字兜底 → 原名透传。
"""
from __future__ import annotations

import re
from typing import Any

# 与前端 workpaperSkipSheets.ts 同一清单（GT_Custom 占位 sheet，大小写不敏感）
_SKIP_SHEETS = frozenset({"GT_Custom", "gt_custom"})


def _is_skip_workpaper_sheet(name: str) -> bool:
    """前端 ``isSkipWorkpaperSheet``：去首尾空白后与占位名比对（大小写不敏感的 GT_Custom）。"""
    trimmed = name.strip()
    if not trimmed:
        return False
    return trimmed in _SKIP_SHEETS or trimmed.upper() == "GT_CUSTOM"


def resolve_d3_sheet_code(sheet_name: Any) -> str:
    """D3 页签名 → 内部分发键。顺序与前端 ``resolveD3SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _is_skip_workpaper_sheet(name):
        return "skip"
    if not name:
        return "D3"
    if "目录" in name or "底稿目录" in name:
        return "directory"
    if name == "D3" or re.match(r"^D3\s", name.strip()) or re.search(r"D3\Z", name.strip(), re.ASCII):
        return "D3"

    m = re.search(r"(D3(?:A|-\d+))\s*\Z", name)
    if m:
        return m.group(1)

    if "附注" in name and ("国企" in name or "国有" in name):
        return "附注国企"
    if "附注" in name and ("上市" in name or "上市公司" in name):
        return "附注上市"

    if "审定表" in name or "D3-1" in name:
        return "D3-1"
    if "明细表" in name or "D3-2" in name:
        return "D3-2"
    if "调整分录" in name or "D3-3" in name:
        return "D3-3"
    if "分析表" in name or "D3-4" in name:
        return "D3-4"
    if "账龄" in name or "长期" in name or "D3-5" in name:
        return "D3-5"
    if "关联方" in name or "关联关系" in name or "D3-6" in name:
        return "D3-6"
    if "检查表" in name or "凭证" in name or "D3-7" in name:
        return "D3-7"

    return name