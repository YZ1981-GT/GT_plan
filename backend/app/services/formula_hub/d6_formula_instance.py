"""D6 合同资产：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 1）。

只放页签名解析 :func:`resolve_d6_sheet_code`（前端 ``composables/useD6SheetRouting.resolveD6SheetCode`` 的逐行移植；
跨语言夹具 ``tests/fixtures/sheet_code_parity/d6.json`` 由前端真函数生成，``test_sheet_code_parity`` 重放）。

判定顺序与前端一致：跳过页 → 空名 → 目录（主入口 ``D6``）→ 尾部编码 ``D6A`` / ``D6-n`` → 附注（国企 / 上市）→
关键字兜底 → 原名透传。🔴「明细」先于「减值准备明细」判定（前端如此：不带编码的「减值准备明细表」落到 D6-2），照搬。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.formula_hub.d3_formula_instance import _is_skip_workpaper_sheet


def resolve_d6_sheet_code(sheet_name: Any) -> str:
    """D6 页签名 → 内部分发键。顺序与前端 ``resolveD6SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _is_skip_workpaper_sheet(name):
        return "skip"
    if not name:
        return "D6"
    if "目录" in name or "底稿目录" in name:
        return "D6"
    # JS \d 只认 ASCII ⇒ [0-9]；JS \s 认 Unicode 空白 ⇒ 不加 re.ASCII；无 m 标志的 $ 只认串尾 ⇒ \Z
    m = re.search(r"(D6(?:A|-[0-9]+))\s*\Z", name)
    if m:
        return m.group(1)
    if "附注" in name and "国企" in name:
        return "附注国企"
    if "附注" in name and ("上市" in name or "上市公司" in name):
        return "附注上市"
    if "程序表" in name or "D6A" in name:
        return "D6A"
    if "审定" in name or ("D6" in name and "D6-" not in name):
        return "D6-1"
    if "明细" in name or "D6-2" in name:
        return "D6-2"
    if "减值准备明细" in name or "D6-3" in name:
        return "D6-3"
    if "调整分录" in name or "D6-4" in name:
        return "D6-4"
    if "关联" in name or "D6-5" in name:
        return "D6-5"
    if "检查表" in name or "D6-6" in name:
        return "D6-6"
    if "减值政策" in name or "D6-7" in name:
        return "D6-7"
    if "减值准备测算" in name or "ECL" in name or "D6-8" in name:
        return "D6-8"
    if "转回" in name or "核销" in name or "D6-9" in name:
        return "D6-9"
    return name
