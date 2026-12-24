"""E1 货币资金：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

E1 无展开维度；本模块放页签名解析 :func:`resolve_e1_sheet_code`，并由
:func:`facts_loader` 给公式中心附 E1 值来源健康状态：
宿主 ``GtE1MonetaryFund.vue`` 内联 ``currentSheet`` 计算（约 553~565 行）+ ``ipoSheetCode`` 分支的逐行移植
（E1 还没有抽出 ``useE1SheetRouting.ts``，暂无前端真函数生成的跨语言夹具；抽出后照 D4~D7 登记
``generateSheetCodeParity`` / ``test_sheet_code_parity``）。

判定顺序与宿主一致（顺序即语义，改动前先对宿主）：
``E26A``（须先于 ``E1A``，避免误匹配）→ ``E1A`` → ``E1-n`` 编码 → 含「上市」→ 含「国企」→ 原名透传。
宿主没有跳过页 / 目录分支：``GT_Custom``、``底稿目录`` 都落到末尾返回原名（实例清单丢弃空串，非空原名会作为
未知表丢弃，与宿主 OnlyOffice 兜底同语义）。``ipoSheetCode``（E1-27 / E1-28）已由 ``E1-n`` 分支归出，无需另判。
宿主取 ``props.sheetName || ''``，后端只有页签名，这里只按页签名判定。
"""
from __future__ import annotations

import re
from typing import Any

#: JS ``/E26A/``、``/E1A/`` 非全局 search，等价 Python ``re.search``
_E26A = re.compile(r"E26A")
_E1A = re.compile(r"E1A")
#: JS ``name.match(/E1-(\d+)/)``：\d 只认 ASCII ⇒ [0-9]；不锚定，取最左匹配（同 JS ``match``）
_CODE = re.compile(r"E1-([0-9]+)")


def resolve_e1_sheet_code(sheet_name: Any) -> str:
    """E1 页签名 → 内部分发键。顺序与宿主 ``GtE1MonetaryFund`` 的 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    # E26A 须在 E1A 之前（宿主注释：避免误匹配）
    if _E26A.search(name):
        return "E26A"
    if _E1A.search(name):
        return "E1A"
    m = _CODE.search(name)
    if m:
        return f"E1-{m.group(1)}"
    if "上市" in name:
        return "附注上市"
    if "国企" in name:
        return "附注国企"
    return name


async def facts_loader(db: Any, wp_id: Any, project_id: Any, _meta_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """E1 surfaced 的科目级值来源健康；只读失败由 health 返回 unknown。"""
    from app.services.formula_hub.e1_source_health import compute_e1_source_health
    from app.services.formula_hub.formula_instance import _project_year

    year = await _project_year(db, project_id)
    return {"source_health": await compute_e1_source_health(db, wp_id, project_id, year)}
