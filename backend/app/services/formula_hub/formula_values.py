"""公式中心通用值组装：给实例条目附当前值与勾稽状态（spec formula-center-generalization-and-coverage C4，R3.5）。

纯函数；值绑定按科目登记（:mod:`formula_value_bindings`），按形状组装：

* **single**（一条公式 = 一个值）：``current_value`` + ``value_key``（``{k}`` = 实例键，遇「未识别种类」或无实例键
  不出值；非模板绑定落在展开条目上也不出值）；
* **parts**（一条公式并列登记几个值）：``current_values = [{label, value, value_key}]``，段名取绑定的 ``label``，
  否则取元数据 ``name`` 按「 / 」拆分的第 ``part`` 段；无记录的段 ``value`` 为 None，全部无记录不带该字段；
* **rows**（逐行值，``"*"`` 或 ``"{前缀}*"``）：``value_summary = {count, value_key_prefixes}``，``count`` = 有任一绑定
  字段记录的不同行数（行 = ``(条目, row)``，聚合行 ``_aggregate`` 不算；前缀通配只数以该前缀开头的 row）；
  前缀 = ``wp:{wp}:{item}:{row 前缀}``；不带 ``current_value``；count 为 0 不带字段。

只用 ``values`` 里已有的记录组装，不造值；绑定登记了 ``unit`` 时 single 另带 ``value_unit``、parts 每段另带 ``unit``。

条目最后既没有值字段、也没有勾稽状态时，:func:`attach_hint` 补 ``value_hint = {text, title}`` 说明为什么没有值
（后端不出值的理由 / 有绑定但本底稿还没有记录），前端在「计算值」列显示，不再只是一个「—」。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.formula_value_bindings import (
    Binding,
    bindings_for,
    check_bindings as subject_check_bindings,
    is_each_row,
    realtime_reason,
    row_matches,
    row_prefix,
    shape_of,
)
from app.services.formula_hub.value_provenance import wp_value_key

#: 「未识别种类」实例键
UNCLASSIFIED_KEY = "unclassified"
PART_SEPARATOR = " / "


def _key_of(binding: Binding, wp_id: str, instance_key: str | None) -> str | None:
    """非逐行绑定的值来源键；``{k}`` 模板要有效实例键，非模板绑定不落在展开条目上。"""
    row = binding.row
    if "{k}" in row:
        if not instance_key or instance_key == UNCLASSIFIED_KEY:
            return None
        row = row.format(k=instance_key)
    elif instance_key:
        return None
    return wp_value_key(wp_id, binding.item, row, binding.field)


def single_value_key(subject: str, meta_id: str, wp_id: str, instance_key: str | None) -> str | None:
    """single 形状的候选值来源键；其他形状返回 None。"""
    bindings = bindings_for(subject, meta_id)
    if shape_of(bindings) != "single":
        return None
    return _key_of(bindings[0], wp_id, instance_key)


def _part_label(binding: Binding, index: int, name: str) -> str:
    if binding.label:
        return binding.label
    segments = name.split(PART_SEPARATOR)
    part = binding.part if binding.part is not None else index
    return segments[part].strip() if 0 <= part < len(segments) else name


def _row_summary(bindings: tuple[Binding, ...], wp_id: str, values: Mapping[str, Any]) -> dict[str, Any] | None:
    prefixes: list[str] = []
    #: 显示前缀 → (条目前缀, 该前缀下的逐行 pattern 与字段)
    groups: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    for b in bindings:
        item_prefix = f"{wp_value_key(wp_id, b.item)}:"
        prefix = f"{item_prefix}{row_prefix(b.row)}"
        if prefix not in prefixes:
            prefixes.append(prefix)
            groups[prefix] = (item_prefix, [])
        groups[prefix][1].append((b.row, b.field))
    rows: set[tuple[str, str]] = set()
    for key in values:
        for prefix in prefixes:
            if not key.startswith(prefix):
                continue
            item_prefix, patterns = groups[prefix]
            row, sep, fld = key[len(item_prefix):].rpartition(":")
            if sep and any(fld == f and row_matches(p, row) for p, f in patterns):
                rows.add((item_prefix, row))
    if not rows:
        return None
    return {"count": len(rows), "value_key_prefixes": prefixes}


def attach_values(entry: dict[str, Any], subject: str, meta_id: str, wp_id: str, instance_key: str | None,
                  values: Mapping[str, Any], *, name: str | None = None) -> dict[str, Any]:
    """按值绑定给条目附当前值字段（原地修改并返回 ``entry``）；``name`` 缺省取条目 ``row_name``（多段段名用）。"""
    bindings = bindings_for(subject, meta_id)
    shape = shape_of(bindings)
    if shape == "single":
        key = _key_of(bindings[0], wp_id, instance_key)
        if key and key in values:
            entry["value_key"] = key
            entry["current_value"] = values[key]
            if bindings[0].unit:
                entry["value_unit"] = bindings[0].unit
    elif shape == "parts":
        label_source = name if name is not None else str(entry.get("row_name") or "")
        parts: list[dict[str, Any]] = []
        for i, b in enumerate(bindings):
            key = _key_of(b, wp_id, instance_key)
            if key is None:
                continue
            part = {"label": _part_label(b, i, label_source), "value": values.get(key), "value_key": key}
            if b.unit:
                part["unit"] = b.unit
            parts.append(part)
        if any(p["value_key"] in values for p in parts):
            entry["current_values"] = parts
    elif shape == "rows" and not instance_key:
        summary = _row_summary(tuple(b for b in bindings if is_each_row(b.row)), wp_id, values)
        if summary:
            entry["value_summary"] = summary
    return entry


def attach_check(entry: dict[str, Any], subject: str, meta_id: str,
                 checks: Mapping[str, Mapping[str, Any]] | None, at: str | None, *,
                 check_bindings: Mapping[str, str] | None = None) -> dict[str, Any]:
    """按勾稽绑定附 ``check_status``；缺项是未刷新，显式 not_executed 才是数据不足。"""
    table = subject_check_bindings(subject) if check_bindings is None else check_bindings
    check_id = table.get(meta_id)
    if check_id is None or checks is None:
        return entry
    hit = checks.get(check_id)
    status: dict[str, Any] = {"ok": hit["ok"] if hit else None,
                              "diff": hit["diff"] if hit else None, "at": at}
    if hit and hit.get("status") == "not_executed":
        for key in ("status", "reason_code", "reason", "message"):
            if key in hit:
                status[key] = hit[key]
    entry["check_status"] = status
    return entry


#: 已带值或勾稽状态的字段：有其一就不补说明
_VALUE_FIELDS = ("current_value", "current_values", "value_summary", "check_status")
REALTIME_HINT_TEXT = "页面计算"
NO_RECORD_HINT = {
    "text": "无记录",
    "title": "这条绑定还没有数。空白不会写成 0；表里写出的 0 会显示为 0.00。这里是对应格仍空白，或填了数还没有统一刷新",
}


def _has_candidate(bindings: tuple[Binding, ...], wp_id: str, instance_key: str | None) -> bool:
    """这条条目按绑定能落到某个值来源键上（逐行形状不落在展开条目上；模板遇未识别种类不落）。"""
    if shape_of(bindings) == "rows":
        return not instance_key
    return any(_key_of(b, wp_id, instance_key) for b in bindings)


def attach_hint(entry: dict[str, Any], subject: str, meta_id: str, wp_id: str,
                instance_key: str | None) -> dict[str, Any]:
    """没有值也没有勾稽状态的条目补 ``value_hint``（原地修改并返回 ``entry``）；已有 ``value_hint``（如未识别种类）不覆盖。

    * 科目 ``REALTIME`` 登记了理由 ⇒ ``{text: 页面计算, title: 理由}``；
    * 有值绑定且能落到值来源键、但本底稿没有记录 ⇒ :data:`NO_RECORD_HINT`；
    * 其余（绑定落不到这个展开条目）不补，前端照旧显示「—」。
    """
    if "value_hint" in entry or any(k in entry for k in _VALUE_FIELDS):
        return entry
    reason = realtime_reason(subject, meta_id)
    if reason:
        entry["value_hint"] = {"text": REALTIME_HINT_TEXT, "title": f"后端不记录这条值：{reason}"}
        return entry
    bindings = bindings_for(subject, meta_id)
    if bindings and _has_candidate(bindings, wp_id, instance_key):
        entry["value_hint"] = dict(NO_RECORD_HINT)
    return entry
