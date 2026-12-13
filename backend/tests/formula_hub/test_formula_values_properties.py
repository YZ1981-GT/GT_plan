"""性质测试：通用值组装只用已有记录，含前缀通配逐行（spec formula-center-generalization-and-coverage 任务 3.3，Property 6）。

本文件临时登记一个测试科目 ``ZZ``（``SubjectSpec.bindings`` 指向本模块的 ``SUBJECT_BINDINGS``），绑定覆盖
single（带 unit）、parts（带 unit / label / 模板段）、逐行 ``"net-*"`` 与 ``"gross-*"``（同条目不同前缀）
与 ``"*"`` 混用。参考判定在本文件内独立写成：形状、候选键、行计数、段名都直接从 ``BINDINGS`` 与候选键表推，
不调用被测模块的 ``_key_of`` / ``_row_summary`` / ``row_matches`` / ``row_prefix`` / ``wp_value_key``。

**Validates: Requirements 3.5**
"""
from __future__ import annotations

from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import formula_subjects
from app.services.formula_hub import formula_value_bindings as fvb
from app.services.formula_hub import formula_values as fv
from app.services.formula_hub.formula_subjects import SubjectSpec
from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

SUBJECT = "ZZ"
WP = "11111111-2222-3333-4444-555555555555"
OTHER_WP = "99999999-8888-7777-6666-555555555555"
UNCLASSIFIED = "unclassified"  # 与被测常量独立写一份，测试里断言两者一致

ADJ = "ZZ-adj-rows"
LIST = "ZZ-list-rows"
SUM = "ZZ-sum"
GHOST = "ZZ-adj-rows-x"  # 以绑定条目名开头的未绑定条目：不得被条目前缀误收

BINDINGS: tuple[Binding, ...] = (
    # rows：同条目不同前缀 + 另一条目 "*" + 一条非逐行（逐行形状里不参与计数）
    Binding("zz.rows-mixed", ADJ, "net-*", "amount"),
    Binding("zz.rows-mixed", ADJ, "gross-*", "bd"),
    Binding("zz.rows-mixed", LIST, "*", "value"),
    Binding("zz.rows-mixed", LIST, "_aggregate", "total"),
    # rows：只有前缀通配
    Binding("zz.net-only", ADJ, "net-*", "amount"),
    # single：聚合值（带单位）与按种类模板
    Binding("zz.single-agg", SUM, "_aggregate", "total", unit="ratio"),
    Binding("zz.single-tpl", ADJ, "net-{k}", "amount"),
    # parts：段名取元数据名第 part 段 / label 覆盖；带单位；混一个模板段
    Binding("zz.parts", SUM, "_aggregate", "debit"),
    Binding("zz.parts", SUM, "_aggregate", "credit", part=1, unit="bool"),
    Binding("zz.parts", SUM, "_aggregate", "rate", label="自定义比率", unit="ratio"),
    Binding("zz.parts", ADJ, "gross-{k}", "bd", part=0),
)
SUBJECT_BINDINGS = SubjectBindings(BINDINGS)

BOUND_IDS = tuple(dict.fromkeys(b.meta_id for b in BINDINGS))
UNBOUND_IDS = ("zz.not-registered",)
INSTANCE_KEYS = (None, "", "bank", "c-finance", UNCLASSIFIED)
TEMPLATE_KINDS = ("bank", "c-finance", UNCLASSIFIED)
#: 逐行候选 row：匹配 / 不匹配前缀（"netx" 不以 "net-" 开头，"gross-net-1" 以 "gross-" 开头）、聚合行、模板展开行
ROW_IDS = ("net-1", "net-2", "net-", "netx", "gross-1", "gross-net-1", "r1", "行3", "_aggregate",
           *(f"net-{k}" for k in TEMPLATE_KINDS), *(f"gross-{k}" for k in TEMPLATE_KINDS))
NAMES = ("借方 / 贷方 / 比率", "合计", "")

#: 多段 / 单值 / 逐行各自允许新增的字段
NEW_FIELDS = {
    "single": {"value_key", "current_value", "value_unit"},
    "parts": {"current_values"},
    "rows": {"value_summary"},
    "none": set(),
}


@pytest.fixture(scope="module", autouse=True)
def _register_test_subject():
    """临时登记测试科目；前后都清 ``resolve`` 的 lru_cache 与按科目的索引缓存。"""
    spec = SubjectSpec(code=SUBJECT, sheet_resolver="", shared_sheets="",
                       bindings=f"{__name__}:SUBJECT_BINDINGS", item_prefixes=("ZZ-",))
    formula_subjects.resolve.cache_clear()
    fvb._INDEX_CACHE.pop(SUBJECT, None)
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(formula_subjects.SUBJECTS, SUBJECT, spec)
        yield
    formula_subjects.resolve.cache_clear()
    fvb._INDEX_CACHE.pop(SUBJECT, None)


def _key(wp: str, item: str, row: str, field: str) -> str:
    return f"wp:{wp}:{item}:{row}:{field}"


def _bindings(meta_id: str) -> list[Binding]:
    return [b for b in BINDINGS if b.meta_id == meta_id]


def _each_row(row: str) -> bool:
    return row.endswith("*") and "{k}" not in row


def _shape(meta_id: str) -> str:
    bs = _bindings(meta_id)
    if not bs:
        return "none"
    if any(_each_row(b.row) for b in bs):
        return "rows"
    return "single" if len(bs) == 1 else "parts"


#: 候选键 → (wp, 条目, row, 字段)：参考判定按这张表解析键，不按冒号拆
KEY_PARTS: dict[str, tuple[str, str, str, str]] = {}


def _candidates(meta_id: str) -> list[str]:
    """该 meta 的候选键：绑定条目 + 以其开头的幽灵条目 × 全部候选 row × 绑定字段与非绑定字段 × 本底稿与其他底稿。"""
    bs = _bindings(meta_id)
    items = [*dict.fromkeys(b.item for b in bs), GHOST]
    fields = [*dict.fromkeys(b.field for b in bs), "otherField"]
    out: list[str] = []
    for wp in (WP, OTHER_WP):
        for item in items:
            for row in ROW_IDS:
                for field in fields:
                    key = _key(wp, item, row, field)
                    KEY_PARTS[key] = (wp, item, row, field)
                    out.append(key)
    return out


CANDIDATES = {m: _candidates(m) for m in BOUND_IDS}


def _expected_key(b: Binding, instance_key: str | None) -> str | None:
    """非逐行绑定的参考键：模板要有效实例键；非模板绑定不落在展开条目上。"""
    if "{k}" in b.row:
        if not instance_key or instance_key == UNCLASSIFIED:
            return None
        return _key(WP, b.item, b.row.replace("{k}", instance_key), b.field)
    if instance_key:
        return None
    return _key(WP, b.item, b.row, b.field)


def _expected_label(b: Binding, index: int, name: str) -> str:
    if b.label:
        return b.label
    segments = name.split(" / ")
    part = index if b.part is None else b.part
    return segments[part].strip() if 0 <= part < len(segments) else name


def _expected_rows(bs: list[Binding], values: dict[str, Any]) -> dict[str, Any]:
    """逐行参考：本底稿、非聚合行、条目与字段相同且 row 以绑定前缀开头的不同 (条目, row) 数。"""
    each = [b for b in bs if _each_row(b.row)]
    counted: set[tuple[str, str]] = set()
    for key in values:
        wp, item, row, field = KEY_PARTS[key]
        if wp != WP or not row or row == "_aggregate":
            continue
        if any(b.item == item and b.field == field and row.startswith(b.row[:-1]) for b in each):
            counted.add((item, row))
    if not counted:
        return {}
    prefixes = list(dict.fromkeys(f"wp:{WP}:{b.item}:{b.row[:-1]}" for b in each))
    return {"value_summary": {"count": len(counted), "value_key_prefixes": prefixes}}


def _reference_new_fields(meta_id: str, instance_key: str | None, values: dict[str, Any],
                          name: str) -> dict[str, Any]:
    shape = _shape(meta_id)
    bs = _bindings(meta_id)
    if shape == "single":
        key = _expected_key(bs[0], instance_key)
        if not (key and key in values):
            return {}
        unit = {"value_unit": bs[0].unit} if bs[0].unit else {}
        return {"value_key": key, "current_value": values[key], **unit}
    if shape == "parts":
        parts = []
        for i, b in enumerate(bs):
            key = _expected_key(b, instance_key)
            if key is None:
                continue
            part = {"label": _expected_label(b, i, name), "value": values.get(key), "value_key": key}
            if b.unit:
                part["unit"] = b.unit
            parts.append(part)
        return {"current_values": parts} if any(p["value_key"] in values for p in parts) else {}
    if shape == "rows":
        return {} if instance_key else _expected_rows(bs, values)
    return {}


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
    source = meta_id if meta_id in CANDIDATES else draw(st.sampled_from(BOUND_IDS))
    keys = draw(st.lists(st.sampled_from(CANDIDATES[source]), unique=True, max_size=24))
    values = {k: draw(_NUMBERS) for k in keys}
    name = draw(st.sampled_from(NAMES))
    return meta_id, instance_key, values, name


def _check(case) -> None:
    meta_id, instance_key, values, name = case
    assert fv.UNCLASSIFIED_KEY == UNCLASSIFIED
    base = {"id": f"{SUBJECT}:x:{meta_id}", "row_name": name, "formula": "a + b", "category": "计算"}
    entry = dict(base)
    snapshot = dict(values)
    out = fv.attach_values(entry, SUBJECT, meta_id, WP, instance_key, values, name=name)

    shape = _shape(meta_id)
    assert out is entry
    assert values == snapshot  # 不改输入映射
    assert {k: out[k] for k in base} == base  # 既有字段原样保留
    added = {k: v for k, v in out.items() if k not in base}
    assert set(added) <= NEW_FIELDS[shape], (shape, sorted(added))
    assert added == _reference_new_fields(meta_id, instance_key, values, name), (meta_id, instance_key, added)

    # 每个数值都取自映射中对应键；无记录的段为 null
    if "current_value" in added:
        assert added["current_value"] == values[added["value_key"]]
    for p in added.get("current_values", ()):
        assert (p["value"] == values[p["value_key"]]) if p["value_key"] in values else p["value"] is None
    if "value_summary" in added:
        assert added["value_summary"]["count"] >= 1


#: 固定例：net-* 只数 net- 行（gross- / gross-net- / netx / 聚合行 / 幽灵条目 / 其他底稿都不算）
CASE_NET_SKIPS_GROSS = ("zz.net-only", None, {
    _key(WP, ADJ, "gross-1", "amount"): 5,
    _key(WP, ADJ, "gross-net-1", "amount"): 1,
    _key(WP, ADJ, "net-1", "amount"): 0,
    _key(WP, ADJ, "netx", "amount"): 2,
    _key(WP, ADJ, "_aggregate", "amount"): 3,
    _key(WP, GHOST, "net-2", "amount"): 4,
    _key(OTHER_WP, ADJ, "net-2", "amount"): 6,
}, "")
#: 固定例：前缀与字段都要匹配（gross- 行只认 bd，net- 行只认 amount；"*" 条目不数聚合行）
CASE_MIXED = ("zz.rows-mixed", None, {
    _key(WP, ADJ, "net-1", "amount"): 1,
    _key(WP, ADJ, "gross-1", "amount"): 2,
    _key(WP, ADJ, "gross-1", "bd"): 0,
    _key(WP, ADJ, "net-2", "bd"): 5,
    _key(WP, LIST, "r1", "value"): 0,
    _key(WP, LIST, "_aggregate", "value"): 1,
    _key(WP, LIST, "_aggregate", "total"): 3,
}, "")
#: 固定例：多段全无记录不出字段（其他底稿 / 非绑定字段 / 无实例键的模板段都不算）
CASE_PARTS_NONE = ("zz.parts", None, {
    _key(OTHER_WP, SUM, "_aggregate", "debit"): 1,
    _key(WP, SUM, "_aggregate", "otherField"): 2,
    _key(WP, ADJ, "gross-bank", "bd"): 3,
}, "借方 / 贷方 / 比率")


# Feature: formula-center-generalization-and-coverage, Property 6: 值组装只用已有记录（含前缀通配）
@settings(max_examples=5, deadline=None)
@given(case=_cases())
@example(case=CASE_NET_SKIPS_GROSS)
@example(case=("zz.net-only", None, {_key(WP, ADJ, "gross-1", "amount"): 0}, ""))
@example(case=CASE_MIXED)
@example(case=CASE_PARTS_NONE)
@example(case=("zz.parts", None, {_key(WP, SUM, "_aggregate", "debit"): 0}, "借方 / 贷方 / 比率"))
@example(case=("zz.parts", "bank", {_key(WP, ADJ, "gross-bank", "bd"): 0}, "借方 / 贷方 / 比率"))
@example(case=("zz.single-agg", None, {_key(WP, SUM, "_aggregate", "total"): 0}, ""))
@example(case=("zz.single-tpl", UNCLASSIFIED, {_key(WP, ADJ, "net-unclassified", "amount"): 1}, ""))
@example(case=("zz.rows-mixed", "bank", {_key(WP, ADJ, "net-1", "amount"): 1}, ""))
def test_attach_values_only_uses_existing_records(case):
    _check(case)


def test_fixed_examples_hit_expected_counts():
    """固定例的参考结果本身钉死，防参考判定与被测一起漂移。"""
    entry = fv.attach_values({}, SUBJECT, "zz.net-only", WP, None, CASE_NET_SKIPS_GROSS[2])
    assert entry["value_summary"] == {"count": 1, "value_key_prefixes": [f"wp:{WP}:{ADJ}:net-"]}
    entry = fv.attach_values({}, SUBJECT, "zz.rows-mixed", WP, None, CASE_MIXED[2])
    assert entry["value_summary"]["count"] == 3
    assert entry["value_summary"]["value_key_prefixes"] == [
        f"wp:{WP}:{ADJ}:net-", f"wp:{WP}:{ADJ}:gross-", f"wp:{WP}:{LIST}:"]
    assert "current_values" not in fv.attach_values({}, SUBJECT, "zz.parts", WP, None, CASE_PARTS_NONE[2])


def _matches_ignoring_prefix(pattern: str, row: str) -> bool:
    return pattern.endswith("*") and "{k}" not in pattern and row != "_aggregate" and bool(row)


def _no_prefix(row: str) -> str:
    return ""


# 只改 row_matches 是等价变异：_row_summary 先按含 row 前缀的键前缀筛，每个前缀组只带本前缀的 pattern，
# 计数不变 ⇒ 不登记。退化为 "*" 的两种真实形态：只丢前缀（显示前缀与分组变了）、前缀与匹配都丢（计数也变）。
@pytest.mark.parametrize("mutants", [
    {"row_prefix": _no_prefix},
    {"row_prefix": _no_prefix, "row_matches": _matches_ignoring_prefix},
], ids=["row_prefix", "row_prefix+row_matches"])
@pytest.mark.parametrize("case", [CASE_NET_SKIPS_GROSS, CASE_MIXED], ids=["net-only", "mixed"])
def test_mutation_prefix_wildcard_degraded_to_star_is_caught(monkeypatch, mutants, case):
    """变异：前缀通配退化为 "*" ⇒ 性质判定打红（改的是被测模块里绑定的名字，进程内、不碰磁盘）。"""
    _check(case)  # 现行实现通过
    for name, fn in mutants.items():
        monkeypatch.setattr(fv, name, fn)
    with pytest.raises(AssertionError):
        _check(case)
