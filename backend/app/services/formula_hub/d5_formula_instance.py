"""D5 应收款项融资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 1）。

只放页签名解析 :func:`resolve_d5_sheet_code`（前端 ``composables/useD5SheetRouting.resolveD5SheetCode`` 的逐行移植；
跨语言夹具 ``tests/fixtures/sheet_code_parity/d5.json`` 由前端真函数生成，``test_sheet_code_parity`` 重放）。

判定顺序与前端一致：跳过页 → 空名 → 目录（主入口 ``D5``）→ 尾部编码 ``D5A`` / ``D5-n`` → 附注（国企 / 上市）→
关键字兜底 → 原名透传。前端附注国企只认「国企」，这里照搬。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.formula_hub.d3_formula_instance import _is_skip_workpaper_sheet


def resolve_d5_sheet_code(sheet_name: Any) -> str:
    """D5 页签名 → 内部分发键。顺序与前端 ``resolveD5SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _is_skip_workpaper_sheet(name):
        return "skip"
    if not name:
        return "D5"
    if "目录" in name or "底稿目录" in name:
        return "D5"
    # JS \d 只认 ASCII ⇒ [0-9]；JS \s 认 Unicode 空白 ⇒ 不加 re.ASCII；无 m 标志的 $ 只认串尾 ⇒ \Z
    m = re.search(r"(D5(?:A|-[0-9]+))\s*\Z", name)
    if m:
        return m.group(1)
    if "附注" in name and "国企" in name:
        return "附注国企"
    if "附注" in name and ("上市" in name or "上市公司" in name):
        return "附注上市"
    if "程序表" in name or "D5A" in name:
        return "D5A"
    if "审定" in name or ("D5" in name and "D5-" not in name):
        return "D5-1"
    if "明细" in name or "D5-2" in name:
        return "D5-2"
    if "调整分录" in name or "D5-3" in name:
        return "D5-3"
    if "公允价值" in name or "D5-4" in name:
        return "D5-4"
    return name
