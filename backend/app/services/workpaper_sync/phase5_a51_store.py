# -*- coding: utf-8 -*-
"""A5-1 现金流量表审计 —— HTML store ↔ 投影（`phase5_a51_cashflow_audit` 的伴生模块）。

spec: workpaper-sync-phase1-bidirectional-acceptance · Task 9

═══ store 形态：逐字段纯文本 item ═══

HTML 页面（`useA51CashflowAudit.setField`）每个字段写一条 `checklist_responses`，值在
`remark`：`a51-audit-1.unadjusted` = `"88888"`。契约管的是审定表 24 个可编辑格，它们的
stable_field_key 就是这 24 个 item_id。清单在模块加载时由 `AUDIT_FIELD_MAP` 定死，不按前缀
枚举 ⇒ 平台已有的多 item 读路径（`store_projection_response.read_store_payload`）直接可用；
回写走注册表的 `fixed_text_merge_fn` 分派（`store_mirror`），每个 item 写回一段纯文本。

程序表 / 勾稽核对 / 核查 / 其他现金流量的字段不在契约里，不进投影也不被回写改动。
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Mapping

from app.services.workpaper_sync import phase5_a51_sheets as _sheets
from app.services.workpaper_sync.contracts import ValueType
from app.services.workpaper_sync.models import SyncDomainError

__all__ = [
    "A51StorePayloadError",
    "STORE_ITEM_IDS_FIXED_TEXT",
    "STORE_ITEM_IDS",
    "STORE_ITEM_ID",
    "all_store_item_ids",
    "build_combined_store_projection",
    "build_store_projection",
    "merge_fixed_text_from_projection",
]

_ITEM_PREFIX: Final[str] = "a51-audit-"

#: 契约受管的全部 HTML item（顺序 = `AUDIT_FIELD_MAP`）。
STORE_ITEM_IDS_FIXED_TEXT: Final[tuple[str, ...]] = tuple(
    f"{_ITEM_PREFIX}{suffix}"
    for suffix, _col, _row, mode, _desc in _sheets.AUDIT_FIELD_MAP
    if mode == "editable"
)
#: 平台多 item 路径的门槛是复数常量长度 > 1（`read_store_payload` / `_store_projection_for_provider`）。
STORE_ITEM_IDS: Final[tuple[str, ...]] = STORE_ITEM_IDS_FIXED_TEXT
#: 单数常量：目标解析按它的字节数排序、`read_store_payload` 按它判 store-backed。
STORE_ITEM_ID: Final[str] = STORE_ITEM_IDS_FIXED_TEXT[0]

_LABELS: Final[dict[str, str]] = {
    f"{_ITEM_PREFIX}{suffix}": desc for suffix, _c, _r, _m, desc in _sheets.AUDIT_FIELD_MAP
}
_DECIMAL_TYPES: Final[frozenset[ValueType]] = frozenset(
    {ValueType.amount, ValueType.rate, ValueType.ratio, ValueType.percent_points}
)


class A51StorePayloadError(SyncDomainError):
    """A5-1 store 载荷读不成「每格一段文本」（形态不对 / 金额格不是数字）。"""

    error_code = "sync_phase5_a51_store_payload_invalid"


def all_store_item_ids() -> tuple[str, ...]:
    """两方向共用的 item 清单（出方向 `read_store_payload`、回方向 `store_mirror` 都按它取）。"""
    return STORE_ITEM_IDS_FIXED_TEXT


def _payload_mapping(payloads: Any) -> Mapping[str, Any]:
    if isinstance(payloads, Mapping):
        return payloads
    if isinstance(payloads, str):
        try:
            parsed = json.loads(payloads.strip() or "{}")
        except ValueError as exc:
            raise A51StorePayloadError(
                "A5-1 的 store 是逐字段 item，必须按 {item_id: 文本} 读取，"
                f"实得一段非 JSON 文本 {payloads[:40]!r}"
            ) from exc
        if isinstance(parsed, Mapping):
            return parsed
    raise A51StorePayloadError(
        "A5-1 的 store 是逐字段 item，载荷必须是 {item_id: 文本}，"
        f"实得 {type(payloads).__name__}"
    )


def _projection_value(item_id: str, raw: Any, value_type: ValueType) -> Any:
    """一条 item 的原文 → 投影值。空白 = 未填（None）；金额格必须是数字。"""
    if raw is None:
        return None
    text = str(raw)
    if not text.strip():
        return None
    if value_type not in _DECIMAL_TYPES:
        return text
    try:
        Decimal(text.strip())
    except InvalidOperation:
        raise A51StorePayloadError(
            f"A5-1 审定表「{_LABELS.get(item_id, item_id)}」的值 {text!r} 不是数字 —— "
            "请先在结构化视图改成数字再进在线编辑"
        ) from None
    return text.strip()


def build_combined_store_projection(payloads: Any, *, contract: Any, limits: Any = None) -> Any:
    """HTML store（`{item_id: remark 原文}`）→ 按 stable key 索引的 `Projection`。

    24 个可编辑格全部出现在投影里：没填的值为 None，叠加到已发布底板时会把 OO 里的旧值
    清掉（HTML 是这些格的权威；底板没有该键时 None 被丢弃，不会造出空格）。
    """
    from app.services.workpaper_sync.adapters.base import FieldValue, Projection

    mapping = _payload_mapping(payloads)
    values: dict[str, FieldValue] = {}
    for item_id in STORE_ITEM_IDS_FIXED_TEXT:
        spec = contract.field_by_stable_key(item_id)
        values[item_id] = FieldValue(
            stable_key=item_id,
            value=_projection_value(item_id, mapping.get(item_id), spec.value_type),
            value_type=spec.value_type,
            mode=spec.mode,
        )
    return Projection(
        contract_id=contract.contract_id,
        semantic_version=contract.semantic_version,
        document_type=contract.document_type,
        values=values,
        row_keys={},
    )


#: 单载荷入口与多 item 入口同一实现：单载荷只接受 `{item_id: 文本}` 形态（JSON 文本或映射），
#: 只读到一个 item 的原文（标量）时抛错，不把 23 格静默当成空。
build_store_projection = build_combined_store_projection


def _decimal_text(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _store_text(value: Any) -> str:
    """投影值 → 写回 remark 的文本（与前端输入框的字符串口径一致）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return _decimal_text(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _decimal_text(Decimal(str(value)))
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _same_store_value(base: str | None, new_text: str, value_type: ValueType) -> bool:
    old = base or ""
    if not old.strip() and not new_text.strip():
        return True
    if value_type in _DECIMAL_TYPES and old.strip() and new_text.strip():
        try:
            return Decimal(old.strip()) == Decimal(new_text.strip())
        except InvalidOperation:
            return False
    return old == new_text


def merge_fixed_text_from_projection(
    *, projection: Any, base_by_item: Mapping[str, str | None]
) -> dict[str, str]:
    """OO 抽回的投影 → 需要改写的 item（`{item_id: 新文本}`，没变的不出现）。

    `store_mirror` 按注册表 `fixed_text_merge_fn` 调用：读出 24 个 item 的当前 remark，按本函数
    结果逐条 UPDATE / INSERT。投影里没有的键不动（静态格在 OO 里被清空时三方合并判载体缺失冲突，
    不会走到这里）；显式 None 写成空串；金额按数值比较，`"500.00"` 与 OO 回来的 500 视为未变。
    """
    updates: dict[str, str] = {}
    for item_id in STORE_ITEM_IDS_FIXED_TEXT:
        field = projection.values.get(item_id)
        if field is None or field.is_protected:
            continue
        new_text = _store_text(field.value)
        if _same_store_value(base_by_item.get(item_id), new_text, field.value_type):
            continue
        updates[item_id] = new_text
    return updates
