# 参考副本：原样取自基准提交 3dabfe846 的 backend/app/services/formula_hub/d1_formula_values.py
# （git show 3dabfe846:backend/app/services/formula_hub/d1_formula_values.py，改动前实现）。只用于 test_d1_instance_equivalence_properties.py 的
# Property 3 对照，不得被生产代码引用、不得随实现同步修改；除本段注释与下文一处内部 import 改指参考副本外与该提交逐字节一致。
# 原文 sha256 = 04f77e2155695c48ed83795ddb03e302b3601fb77012c8d5a0f328c896c6ed44
# ---- 以下为原文 ----
"""D1 公式中心：给实例条目附当前值（spec d1-formula-center-value-and-binding-closure R4 / design C4）。

纯函数，供 :mod:`d1_formula_instance` 调用；值绑定登记在 :mod:`d1_value_bindings`，按 :func:`value_shape` 三种形状组装：

* **single**（一条公式 = 一个值）：``current_value`` + ``value_key``，语义同改动前（``{k}`` = 实例键，遇「未识别种类」
  或无实例键不出值；非模板绑定落在展开条目上也不出值）；
* **parts**（一条公式并列登记几个值，如「借方合计 / 贷方合计」）：``current_values = [{label, value, value_key}]``，
  段名取绑定的 ``label``，否则取元数据 ``name`` 按「 / 」拆分的第 ``part`` 段；无记录的段 ``value`` 为 None，
  全部无记录不带该字段；
* **rows**（逐行值）：``value_summary = {count, value_key_prefixes}``，``count`` = 有任一绑定字段记录的不同行数
  （行 = ``(条目, row)``，聚合行 ``_aggregate`` 不算）；不带 ``current_value``（不挑一行冒充当前值）；count 为 0 不带字段。

只用 ``values`` 里已有的记录组装，不造值（R4.4）；新增字段都是可选的（R12.1）。绑定登记了 ``unit``（比率 / 判定）时
single 另带 ``value_unit``、parts 每段另带 ``unit``，前端据此显示百分比 / 是否；没登记的不带。

勾稽状态由 :func:`attach_check` 按 :data:`d1_value_bindings.CHECK_BINDINGS` 附 ``check_status``（R6.3 / R6.4 / C6）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tests.formula_hub._d1_value_bindings_ref import (
    AGGREGATE_ROW,
    CHECK_BINDINGS,
    EACH_ROW,
    Binding,
    bindings_for,
    value_shape,
)
from app.services.formula_hub.value_provenance import wp_value_key

#: 「未识别种类」实例键（实例服务同名常量从这里取）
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


def single_value_key(meta_id: str, wp_id: str, instance_key: str | None) -> str | None:
    """single 形状的候选值来源键；其他形状返回 None。"""
    if value_shape(meta_id) != "single":
        return None
    return _key_of(bindings_for(meta_id)[0], wp_id, instance_key)


def _part_label(binding: Binding, index: int, name: str) -> str:
    if binding.label:
        return binding.label
    segments = name.split(PART_SEPARATOR)
    part = binding.part if binding.part is not None else index
    return segments[part].strip() if 0 <= part < len(segments) else name


def _row_summary(bindings: tuple[Binding, ...], wp_id: str, values: Mapping[str, Any]) -> dict[str, Any] | None:
    prefixes: list[str] = []
    fields: dict[str, set[str]] = {}
    for b in bindings:
        prefix = f"{wp_value_key(wp_id, b.item)}:"
        if prefix not in prefixes:
            prefixes.append(prefix)
        fields.setdefault(prefix, set()).add(b.field)
    rows: set[tuple[str, str]] = set()
    for key in values:
        for prefix in prefixes:
            if not key.startswith(prefix):
                continue
            row, sep, fld = key[len(prefix):].rpartition(":")
            if sep and row and row != AGGREGATE_ROW and fld in fields[prefix]:
                rows.add((prefix, row))
    if not rows:
        return None
    return {"count": len(rows), "value_key_prefixes": prefixes}


def attach_values(entry: dict[str, Any], meta_id: str, wp_id: str, instance_key: str | None,
                  values: Mapping[str, Any], *, name: str | None = None) -> dict[str, Any]:
    """按值绑定给条目附当前值字段（原地修改并返回 ``entry``）；``name`` 缺省取条目 ``row_name``（多段段名用）。"""
    shape = value_shape(meta_id)
    bindings = bindings_for(meta_id)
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
        summary = _row_summary(tuple(b for b in bindings if b.row == EACH_ROW), wp_id, values)
        if summary:
            entry["value_summary"] = summary
    return entry


def attach_check(entry: dict[str, Any], meta_id: str, checks: Mapping[str, Mapping[str, Any]] | None,
                 at: str | None, *, check_bindings: Mapping[str, str] | None = None) -> dict[str, Any]:
    """按勾稽绑定附 ``check_status = {ok, diff, at}``（R6.3 / R6.4，原地修改并返回 ``entry``）。

    ``meta_id`` 不在勾稽绑定里或 ``checks`` 为 None（运行记录读取失败）⇒ 不加字段；映射里缺该勾稽标识
    （无运行 / 旧记录无 ``checks`` / 本次未产出）⇒ ``ok`` / ``diff`` 为 None，前端显示「未刷新」。
    ``check_bindings`` 缺省用 :data:`CHECK_BINDINGS`（性质测试可传入）。
    """
    check_id = (CHECK_BINDINGS if check_bindings is None else check_bindings).get(meta_id)
    if check_id is None or checks is None:
        return entry
    hit = checks.get(check_id)
    entry["check_status"] = {"ok": hit["ok"] if hit else None, "diff": hit["diff"] if hit else None, "at": at}
    return entry
