"""F4 应付账款：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 2）。

F4 无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析 :func:`resolve_f4_sheet_code`
（宿主 ``GtF4AccountsPayable.vue`` 的 ``currentSheet`` 计算属性逐行移植；F4 没有单独的页签路由模块）。

判定顺序与前端一致（顺序即语义，改动前先对前端）：
名字含「附注披露」→ 含「国企」为 ``附注国企``、否则 ``附注上市`` → 名字里第一个 ``F4A`` / ``F4-n`` → 其余回空串
（底稿目录、修订说明、GT_Custom 等不进公式中心）。前端写的是 ``props.sheetName || props.wpCode``，
这里只收页签名：空名同样回空串。
"""
from __future__ import annotations

import re
from typing import Any

# JS ``/(F4A|F4-\d+)/``：不锚定，取第一处命中；``\d`` 只认 ASCII ⇒ ``[0-9]``
_CODE_RE = re.compile(r"(F4A|F4-[0-9]+)")


def resolve_f4_sheet_code(sheet_name: Any) -> str:
    """F4 页签名 → 内部分发键。顺序与宿主 ``currentSheet`` 逐行一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    if "附注披露" in name:
        return "附注国企" if "国企" in name else "附注上市"
    m = _CODE_RE.search(name)
    return m.group(1) if m else ""
