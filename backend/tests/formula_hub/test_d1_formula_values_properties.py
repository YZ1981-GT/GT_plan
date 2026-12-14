"""性质测试：D1 公式中心值组装只用已有记录（spec d1-formula-center-value-and-binding-closure 任务 7.2，Property 3）。

参考判定在本文件内独立写成：形状、候选键、行计数都直接从公开绑定表 ``BINDINGS`` 推，不调用被测模块的
``_key_of`` / ``_row_summary`` / ``single_value_key`` 等辅助函数，也不调用 ``wp_value_key``。

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 12.1**
"""
from __future__ import annotations

from typing import Any

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_formula_values as fv
from app.services.formula_hub.d1_value_bindings import BINDINGS

WP = "11111111-2222-3333-4444-555555555555"
OTHER_WP = "99999999-8888-7777-6666-555555555555"
UNCLASSIFIED = "unclassified"  # 与被测常量独立写一份，下面断言两者一致
INSTANCE_KEYS = (None, "bank", "c-finance", UNCLASSIFIED)
ROW_IDS = ("r1", "r2", "p-1", "行3", "_aggregate")
TEMPLATE_KINDS = ("bank", "c-finance", UNCLASSIFIED)
NAMES = ("借方合计 / 贷方合计", "例外占比", "")

BOUND_IDS = tuple(dict.fromkeys(b.meta_id for b in BINDINGS))
UNBOUND_IDS = ("d1-2.current-unadjusted", "d1-99.not-registered", "d1-4.note-type-check")

#: 新增字段按形状的允许集合（R12.1：只加这些，不改既有字段）
NEW_FIELDS = {
    "single": {"value_key", "current_value", "value_unit"},
    "parts": {"current_values"},
    "rows": {"value_summary"},
    "none": set(),
}


def _key(wp: str, item: str, row: str, field: str) -> str:
    return f"wp:{wp}:{item}:{row}:{field}"


def _bindings(meta_id: str) -> list:
    return [b for b in BINDINGS if b.meta_id == meta_id]


def _each(row: str) -> bool:
    """逐行绑定：``"*"`` 或以 ``*`` 结尾的前缀通配（如 ``"gross-*"``），模板 ``{k}`` 不算。"""
    return row.endswith("*") and "{k}" not in row


def _shape(meta_id: str) -> str:
    bs = _bindings(meta_id)
    if not bs:
        return "none"
    if any(_each(b.row) for b in bs):
        return "rows"
    return "single" if len(bs) == 1 else "parts"


def _expected_key(b, instance_key: str | None) -> str | None:
    """非逐行绑定的参考键：模板要有效实例键；非模板绑定不落在展开条目上。"""
    if "{k}" in b.row:
        if not instance_key or instance_key == UNCLASSIFIED:
            return None
        return _key(WP, b.item, b.row.replace("{k}", instance_key), b.field)
    if instance_key:
        return None
    return _key(WP, b.item, b.row, b.field)


def _candidates(meta_id: str) -> list[str]:
    """该 meta 的候选键：按绑定构造的键、逐行键（含 _aggregate 行与非绑定字段）、其他底稿的同形键。"""
    out: list[str] = []
    for b in _bindings(meta_id):
        if "{k}" in b.row:
            rows = [b.row.replace("{k}", k) for k in TEMPLATE_KINDS]
        elif _each(b.row):
            prefix = b.row[:-1]
            rows = list(ROW_IDS) if not prefix else ["_aggregate", *(prefix + r for r in ROW_IDS if r != "_aggregate")]
        else:
            rows = [b.row]
        for row in rows:
            for field in (b.field, "otherField"):
                out.append(_key(WP, b.item, row, field))
                out.append(_key(OTHER_WP, b.item, row, field))
    return list(dict.fromkeys(out))


_NUMBERS = st.one_of(
    st.just(0), st.just(0.0),
    st.integers(min_value=-10**12, max_value=10**12),
    st.floats(allow_nan=False, allow_infinity=False, width=64),
)


@st.composite
def _cases(draw):
    meta_id = draw(st.sampled_from(BOUND_IDS + UNBOUND_IDS))
    instance_key = draw(st.sampled_from(INSTANCE_KEYS))
    # 未绑定 id 用随机一条已绑定 meta 的候选键当噪声
    source = meta_id if _bindings(meta_id) else draw(st.sampled_from(BOUND_IDS))
    keys = draw(st.lists(st.sampled_from(_candidates(source)), unique=True, max_size=12))
    values = {k: draw(_NUMBERS) for k in keys}
    name = draw(st.sampled_from(NAMES))
    return meta_id, instance_key, values, name


def _reference_new_fields(meta_id: str, instance_key: str | None, values: dict[str, Any]) -> dict[str, Any]:
    shape = _shape(meta_id)
    bs = _bindings(meta_id)
    if shape == "single":
        key = _expected_key(bs[0], instance_key)
        if not (key and key in values):
            return {}
        unit = {"value_unit": bs[0].unit} if bs[0].unit in ("ratio", "bool", "count") else {}
        return {"value_key": key, "current_value": values[key], **unit}
    if shape == "parts":
        parts = [(k, values.get(k), b.unit) for b in bs if (k := _expected_key(b, instance_key)) is not None]
        return {"current_values": parts} if any(k in values for k, _, _ in parts) else {}
    if shape == "rows":
        if instance_key:
            return {}
        each = [b for b in bs if _each(b.row)]
        counted: set[tuple[str, str]] = set()
        # 行 = 本底稿键里某条逐行绑定的条目、字段相同且 row 以其前缀开头（聚合行不算）
        for key in values:
            parts = key.split(":")
            if len(parts) != 5 or parts[1] != WP or parts[3] in ("", "_aggregate"):
                continue
            _, _, item, row, field = parts
            if any(b.item == item and b.field == field and row.startswith(b.row[:-1]) for b in each):
                counted.add((item, row))
        if not counted:
            return {}
        prefixes = list(dict.fromkeys(f"wp:{WP}:{b.item}:{b.row[:-1]}" for b in each))
        return {"value_summary": {"count": len(counted), "value_key_prefixes": prefixes}}
    return {}


# Feature: d1-formula-center-value-and-binding-closure, Property 3: 值组装只用已有记录
@settings(max_examples=5)
@given(case=_cases())
# 固定边界：逐行聚合行不计数 / 多段全无记录不出字段 / 模板遇未识别种类 / 非模板绑定落在展开条目上
@example(case=("d1-15.should-provision", None, {
    _key(WP, "D1-ecl-individual-rows", "_aggregate", "shouldProvision"): 5,
    _key(WP, "D1-ecl-portfolio-rows", "r1", "difference"): 0,
    _key(OTHER_WP, "D1-ecl-portfolio-rows", "r2", "shouldProvision"): 1,
}, ""))
@example(case=("d1-5.debit-credit-total", None, {
    _key(WP, "D1-entry-rows", "_aggregate", "otherField"): 1,
    _key(OTHER_WP, "D1-entry-rows", "_aggregate", "debitTotal"): 2,
}, "借方合计 / 贷方合计"))
@example(case=("d1-13.exception-rate", None, {
    _key(WP, "D1-sampling-vouching-rows", "_aggregate", "accuracyExceptionRate"): 0,
}, "例外占比"))
@example(case=("d1-1.gross-from-d1-2", UNCLASSIFIED, {
    _key(WP, "D1-adj-rows", "gross-unclassified", "current-unadj"): 3,
}, ""))
@example(case=("d1-5.balance-check", None, {
    _key(WP, "D1-entry-rows", "_aggregate", "isBalanced"): 1.0,
}, ""))
@example(case=("d1-12.pledge-ratio", "bank", {
    _key(WP, "D1-pledge-rows", "_aggregate", "pledgeRatio"): 0.6,
}, ""))
# 前缀通配逐行（"gross-*"）：旧参考模型只认 "*"，把它当单值，与生产 is_each_row 不同口径
@example(case=("d1-1.audited", None, {
    _key(WP, "D1-adj-rows", "gross-*", "prior-aud"): 0,
}, "借方合计 / 贷方合计"))
def test_attach_values_only_uses_existing_records(case):
    meta_id, instance_key, values, name = case
    assert fv.UNCLASSIFIED_KEY == UNCLASSIFIED
    base = {"id": f"D1:x:{meta_id}", "row_name": name, "formula": "a + b", "category": "计算"}
    entry = dict(base)
    snapshot = dict(values)
    out = fv.attach_values(entry, meta_id, WP, instance_key, values, name=name)

    shape = _shape(meta_id)
    assert values == snapshot  # 不改输入映射
    # R12.1：既有字段原样保留，新增字段只在对应形状出现
    assert {k: out[k] for k in base} == base
    added = {k: v for k, v in out.items() if k not in base}
    assert set(added) <= NEW_FIELDS[shape], (shape, sorted(added))

    expected = _reference_new_fields(meta_id, instance_key, values)
    if shape == "parts" and "current_values" in added:
        parts = added["current_values"]
        assert [(p["value_key"], p["value"], p.get("unit")) for p in parts] == expected.get("current_values")
        assert all(p["unit"] in ("ratio", "bool", "count") for p in parts if "unit" in p)  # 没登记单位的段不带 unit 键
        assert all(isinstance(p["label"], str) for p in parts)
        # 每段 value 为映射值或 null，不造值
        for p in parts:
            assert (p["value"] == values[p["value_key"]]) if p["value_key"] in values else p["value"] is None
    else:
        assert added == expected, (meta_id, instance_key, added, expected)

    if "current_value" in added:  # 只在 single 形状、键有记录时出现，值等于映射值
        assert shape == "single" and added["current_value"] == values[added["value_key"]]
    if shape == "rows":
        assert "current_value" not in out and "current_values" not in out
        if "value_summary" in added:
            assert added["value_summary"]["count"] >= 1
