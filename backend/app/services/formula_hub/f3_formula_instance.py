"""F3 应付票据：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

F3 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_f3_sheet_code`：
宿主 ``GtF3NotesPayable.vue`` 内联 ``currentSheet`` 计算的逐行移植（F3 还没有抽出 ``useF3SheetRouting.ts``，
暂无前端真函数生成的跨语言夹具；抽出后照 D4~D7 登记 ``generateSheetCodeParity`` / ``test_sheet_code_parity``）。

判定顺序与宿主一致（顺序即语义，改动前先对宿主）：
附注上市（含 ``F3-note-listed``）→ 附注国企（含 ``F3-note-soe``）→ 其余带「附注」的按有无「国企」分 → 编码 ``F3A`` / ``F3-n`` → 空串。
宿主没有跳过页 / 目录分支：``GT_Custom``、``底稿目录`` 都落到末尾返回空串（实例清单丢弃空串）。
宿主取 ``sheetName || wpCode``，后端只有页签名，这里只按页签名判定。
"""
from __future__ import annotations

import re
from typing import Any

#: JS 无 s 标志的 ``.`` 不认四种行终止符（\n \r \u2028 \u2029），Python 的 ``.`` 只不认 \n ⇒ 显式写字符类
_JS_DOT = r"[^\n\r\u2028\u2029]"
_NOTE_LISTED = re.compile(rf"F3-note-listed|附注披露{_JS_DOT}*上市|附注{_JS_DOT}*上市")
_NOTE_SOE = re.compile(rf"F3-note-soe|附注披露{_JS_DOT}*国企|附注{_JS_DOT}*国企")
#: JS ``/(F3A|F3-\d+)/``：\d 只认 ASCII ⇒ [0-9]；不锚定，取最左匹配（同 JS ``match``）
_CODE = re.compile(r"(F3A|F3-[0-9]+)")


def resolve_f3_sheet_code(sheet_name: Any) -> str:
    """F3 页签名 → 内部分发键。顺序与宿主 ``GtF3NotesPayable`` 的 ``currentSheet`` 逐行一致。"""
    name = str(sheet_name) if sheet_name else ""
    if _NOTE_LISTED.search(name):
        return "附注上市"
    if _NOTE_SOE.search(name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE.search(name)
    return m.group(1) if m else ""
