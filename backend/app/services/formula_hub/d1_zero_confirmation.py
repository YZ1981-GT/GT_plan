"""D1-1 审定表「本期确认无业务（金额为 0）」标记的读取（spec consol-note-d1-refresh-integrity D-2，R1.5）。

独立小模块：公式中心（``d1_disclosure_extract``）与附注导出确认（``d1_note_export_confirmation``）都要读，
放在这里两边都不必导入对方。前端同口径 ``composables/d1ZeroConfirmation.ts``。
"""
from __future__ import annotations

import json
from typing import Any

#: remark 存 ``{"confirmed": bool, "confirmedBy", "confirmedAt"}``；键名刻意避开 ``D1-adj-`` 前缀（审定表锚点按前缀收集）
D1_ZERO_CONFIRMED_ITEM = "D1-1-zero-confirmed"


def d1_zero_confirmation(responses: dict[str, Any] | None) -> dict[str, Any]:
    """``readD1ZeroConfirmation``：``{"confirmed", "confirmedBy", "confirmedAt"}``；解析不了按未确认。"""
    raw = ((responses or {}).get(D1_ZERO_CONFIRMED_ITEM) or {}).get("remark")
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else None
    except ValueError:
        parsed = None
    obj = parsed if isinstance(parsed, dict) else {}
    return {"confirmed": obj.get("confirmed") is True,
            "confirmedBy": obj["confirmedBy"] if isinstance(obj.get("confirmedBy"), str) else "",
            "confirmedAt": obj["confirmedAt"] if isinstance(obj.get("confirmedAt"), str) else ""}


def d1_zero_confirmed(responses: dict[str, Any] | None) -> bool:
    """编制人是否勾选了「本期确认无业务」；解析不了按未确认（不靠金额推断）。"""
    return d1_zero_confirmation(responses)["confirmed"]
