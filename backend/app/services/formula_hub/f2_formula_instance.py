"""F2 存货：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

F2 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_f2_sheet_code`。
F2 由四个宿主共用一个科目，各宿主 ``currentSheet`` 判定不同（F2 没有抽出路由模块，判定都内联在宿主里）：

- ``GtF2InventoryMain``：附注上市 → 附注国企 → 其余附注按有无「国企」分 → 编码 ``(F2A|F2-\\d+[A-Z]?)`` → 空串；
- ``GtF2InventorySpecial``：编码 ``(F2A|F2-\\d+[A-Z]?)`` → 空串（无附注分支）；
- ``GtF2InventoryValuation``：编码 ``(F2-\\d+)``（无字母后缀、无 F2A、无附注分支）→ 空串；
- ``GtF2StocktakeBundle``：编码 ``(F2-21A|F2-2[1-6])`` → 认不出**默认 F2-21A**（不是空串）。

公式中心只见页签名、不知道宿主，四宿主的判定按「特例先行」合成一个函数：
附注分支（只可能出现在核心组）→ 监盘编码 → 通用编码 → 空串。
合成后对每个宿主自身可见的行为差异：监盘键（F2-21A、F2-21~26）只有本函数认得（另两个宿主本来就分不出）；
``F2-21A`` 之外的监盘页在 Valuation / Special 宿主下仍按通用编码解析（与 Special 的 ``F2-\\d+[A-Z]?`` 一致）。
默认 F2-21A 的兜底**不移植**：那会让「底稿目录」「GT_Custom」等空认不出页在实例清单里错挂监盘程序表。

JS 无 s 标志的 ``.`` 不认四种行终止符（\\n \\r \\u2028 \\u2029），Python 的 ``.`` 只不认 \\n ⇒ 显式写字符类；
``\\d`` 只认 ASCII ⇒ ``[0-9]``。宿主写法变了先对宿主再改这里（守卫 ``test_f2_surfaced_catalog_parity`` 钉住判定片段）。
"""
from __future__ import annotations

import re
from typing import Any

#: JS 无 s 标志的 ``.`` 不认 \n \r \u2028 \u2029 ⇒ 显式字符类
_JS_DOT = r"[^\n\r\u2028\u2029]"
#: GtF2InventoryMain：``/F2-note-listed|附注披露.*上市|附注.*上市/``
_NOTE_LISTED = re.compile(rf"F2-note-listed|附注披露{_JS_DOT}*上市|附注{_JS_DOT}*上市")
#: GtF2InventoryMain：``/F2-note-soe|附注披露.*国企|附注.*国企/``
_NOTE_SOE = re.compile(rf"F2-note-soe|附注披露{_JS_DOT}*国企|附注{_JS_DOT}*国企")
#: GtF2StocktakeBundle：``/(F2-21A|F2-2[1-6])/``（先于通用编码，否则 F2-21A 会被截成 F2-21）
_STOCKTAKE = re.compile(r"(F2-21A|F2-2[1-6])")
#: GtF2InventoryMain / GtF2InventorySpecial：``/(F2A|F2-\d+[A-Z]?)/``；Valuation 的 ``(F2-\d+)`` 是其子集
_CODE = re.compile(r"(F2A|F2-[0-9]+[A-Z]?)")


def resolve_f2_sheet_code(sheet_name: Any) -> str:
    """F2 页签名 → 内部分发键（``附注上市`` / ``附注国企`` / ``F2A`` / ``F2-n[A-Z]``；认不出返回空串）。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _NOTE_LISTED.search(name):
        return "附注上市"
    if _NOTE_SOE.search(name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if "国企" in name else "附注上市"
    m = _STOCKTAKE.search(name)
    if m:
        return m.group(1)
    m = _CODE.search(name)
    return m.group(1) if m else ""