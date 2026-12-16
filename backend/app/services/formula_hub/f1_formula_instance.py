"""F1 预付账款：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

F1 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_f1_sheet_code`
（宿主 ``GtF1Prepayment.vue`` 的 ``currentSheet`` 计算属性的逐行移植；前端判定内联在宿主里，没有单独的路由函数）。

判定顺序与前端一致（顺序即语义，改动前先对前端）：
附注上市 → 附注国企（「国企」「国有企业」都认）→ 其余附注按有无「国企 / 国有」分 → 函证 → 编码 ``F1A`` / ``F1-n`` → 空串。
前端没有跳过页判定：底稿目录、修订前程序表等认不出的页签返回空串，实例服务按「认不出」丢弃。
``F1-CONF`` 是 GtWpRenderer 补的 HTML 虚拟页签「函证程序F1-CONF」，不在 render-config 页签清册里。
"""
from __future__ import annotations

import re
from typing import Any

# JS 正则的 . 不匹配行终止符（\n \r \u2028 \u2029），Python 的 . 只不匹配 \n ⇒ 显式写字符类
_ANY = "[^\n\r\u2028\u2029]*"
_NOTE_LISTED = re.compile(f"F1-note-listed|附注披露{_ANY}上市|附注{_ANY}上市")
_NOTE_SOE = re.compile(f"F1-note-soe|附注披露{_ANY}(国企|国有)|附注{_ANY}(国企|国有)")
# JS 的 i 标志（非 u 模式）只在 ASCII 字母间折叠大小写 ⇒ re.ASCII；\d 只认 ASCII ⇒ [0-9]
_CONF = re.compile(r"函证|F1-CONF|F1CONF", re.IGNORECASE | re.ASCII)
_CODE = re.compile(r"(F1A|F1-[0-9]+)", re.IGNORECASE | re.ASCII)


def resolve_f1_sheet_code(sheet_name: Any) -> str:
    """F1 页签名 → 宿主分发键（``附注上市`` / ``附注国企`` / ``F1-CONF`` / ``F1A`` / ``F1-n``；认不出返回空串）。"""
    name = "" if sheet_name is None else str(sheet_name)
    if _NOTE_LISTED.search(name):
        return "附注上市"
    if _NOTE_SOE.search(name):
        return "附注国企"
    if "附注" in name:
        return "附注国企" if "国企" in name or "国有" in name else "附注上市"
    if _CONF.search(name):
        return "F1-CONF"
    m = _CODE.search(name)
    return m.group(1).upper() if m else ""
