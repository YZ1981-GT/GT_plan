"""D7 合同负债：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 1）。

D7 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_d7_sheet_code`
（前端 ``composables/useD7SheetRouting.resolveD7SheetCode`` 的逐行移植；跨语言夹具
``tests/fixtures/d567_sheet_code_parity.json`` 由前端真函数生成，``test_d567_sheet_code_parity`` 重放）。

判定顺序与前端一致（顺序即语义，改动前先对前端）：
跳过页 → 空名 → 目录（主入口 ``D7``）→ 尾部编码 ``D7A`` / ``D7-n`` → 附注（国企 / 上市）→ 关键字兜底 → 原名透传。
前端附注国企只认「国企」不认「国有」，这里照搬（默认页签名「…（国企）」能回到自己的键，用例钉住）。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.formula_hub.d3_formula_instance import _is_skip_workpaper_sheet


def resolve_d7_sheet_code(sheet_name: Any) -> str:
    """D7 页签名 → 内部分发键。顺序与前端 ``resolveD7SheetCode`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _is_skip_workpaper_sheet(name):
        return "skip"
    if not name:
        return "D7"
    if "目录" in name or "底稿目录" in name:
        return "D7"
    # JS \d 只认 ASCII ⇒ [0-9]；JS \s 认 Unicode 空白 ⇒ 不加 re.ASCII；无 m 标志的 $ 只认串尾 ⇒ \Z
    m = re.search(r"(D7(?:A|-[0-9]+))\s*\Z", name)
    if m:
        return m.group(1)
    if "附注" in name and "国企" in name:
        return "附注国企"
    if "附注" in name and ("上市" in name or "上市公司" in name):
        return "附注上市"
    if "程序表" in name or "D7A" in name:
        return "D7A"
    if "审定" in name or ("D7" in name and "D7-" not in name):
        return "D7-1"
    if "明细" in name or "D7-2" in name:
        return "D7-2"
    if "调整分录" in name or "D7-3" in name:
        return "D7-3"
    if "分析" in name or "D7-4" in name:
        return "D7-4"
    if "账龄" in name or "D7-5" in name:
        return "D7-5"
    if "关联方" in name or "D7-6" in name:
        return "D7-6"
    if "凭证" in name or "D7-7" in name:
        return "D7-7"
    return name
