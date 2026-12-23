"""推广科目值绑定登记守卫（spec formula-center-subject-rollout，D4~N 共用一份）。

每个推广科目的 ``{code}_value_bindings`` 是「元数据 id ↔ 值来源键」的唯一登记。逐科目断言：

1. 每条绑定的 ``meta_id`` 在 ``backend/data/formula_meta/{code}.json`` 里存在，``part`` 不越界；
2. 每条绑定 ``(item, row, field)`` 在真实值来源键里有记录（宁缺勿造）：键清单 = 共享库该科目 wp 域值来源去重，
   入库夹具 ``tests/fixtures/value_source_keys/{code}.txt``（只读采集脚本见 spec design 3.5）；
3. ``unit`` 只用合法取值；同一 ``(item, field)`` 至多一条 ``labels_source=True``；
4. 模块只依赖标准库与 ``formula_value_bindings``（ast 断言，``formula_push.rules`` 等纯模块链会 import 它）；
5. 变异：把一条绑定的字段改成键清单里没有的名字 ⇒ 判据 2 点名。
"""
from __future__ import annotations

import ast
import dataclasses
import importlib
from collections import Counter
from pathlib import Path

import pytest

from app.services.formula_hub.formula_meta import meta_index
from app.services.formula_hub.formula_value_bindings import UNITS, row_pattern_matches
from tests.formula_hub.test_d1_value_bindings import missing_meta_ids, part_out_of_range

BACKEND = Path(__file__).resolve().parents[2]
KEYS_DIR = BACKEND / "tests" / "fixtures" / "value_source_keys"
#: 推广科目 → 值绑定模块
SUBJECT_MODULES = {
    "D4": "app.services.formula_hub.d4_value_bindings",
    "D5": "app.services.formula_hub.d5_value_bindings",
    "D6": "app.services.formula_hub.d6_value_bindings",
    "D7": "app.services.formula_hub.d7_value_bindings",
    # 2026-12-22 补登 K1/K2 绑定后同批纳入（此前这两科绑定没有「必须在真库有记录」的守卫）
    "K1": "app.services.formula_hub.k1_value_bindings",
    "K2": "app.services.formula_hub.k2_value_bindings",
    # 2026-12-22 E1-1 审定表 9 条转值绑定后纳入（夹具按陕西华氏真实刷新后的真库现扫 3→51 键）
    "E1": "app.services.formula_hub.e1_value_bindings",
}
_ALLOWED_IMPORTS = frozenset({"__future__", "dataclasses", "typing",
                              "app.services.formula_hub.formula_value_bindings"})


def _module(code: str):
    return importlib.import_module(SUBJECT_MODULES[code])


def _meta(code: str) -> dict:
    meta = meta_index(code)
    assert meta, f"{code.lower()}.json 不存在或没有条目"
    return meta


def _keys(code: str) -> frozenset[tuple[str, str, str]]:
    lines = (KEYS_DIR / f"{code.lower()}.txt").read_text("utf-8").splitlines()
    out = set()
    for line in lines:
        if line.strip():
            item, *mid, field = line.strip().split(":")
            out.add((item, ":".join(mid), field))
    return frozenset(out)


def unmatched(bindings, keys) -> list[str]:
    return [f"{b.item}:{b.row}:{b.field}（{b.meta_id}）" for b in bindings
            if not any(item == b.item and field == b.field and row_pattern_matches(b.row, row)
                       for item, row, field in keys)]


SUBJECTS = sorted(SUBJECT_MODULES)


@pytest.mark.parametrize("code", SUBJECTS)
def test_bound_ids_exist_in_meta_and_parts_in_range(code):
    meta = _meta(code)
    bindings = _module(code).BINDINGS
    assert bindings, f"{code} 没有值绑定（宁缺勿造 ≠ 一条不登记：库里有记录的都要登记）"
    assert missing_meta_ids(bindings, meta) == []
    assert part_out_of_range(bindings, meta) == []
    assert set(_module(code).CHECK_BINDINGS) <= set(meta)


@pytest.mark.parametrize("code", SUBJECTS)
def test_every_binding_has_a_real_value_source_record(code):
    problems = unmatched(_module(code).BINDINGS, _keys(code))
    assert problems == [], f"{code} 这些绑定在真实值来源键里没有记录：{problems}"


@pytest.mark.parametrize("code", SUBJECTS)
def test_units_and_label_sources(code):
    bindings = _module(code).BINDINGS
    assert {b.unit for b in bindings if b.unit is not None} <= UNITS
    dup = [k for k, n in Counter((b.item, b.field) for b in bindings if b.labels_source).items() if n > 1]
    assert dup == [], f"{code} 同一 (条目, 字段) 有多条 labels_source=True：{dup}"


@pytest.mark.parametrize("code", SUBJECTS)
def test_module_imports_only_stdlib_and_binding_types(code):
    path = Path(_module(code).__file__)
    tree = ast.parse(path.read_text("utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert imported <= _ALLOWED_IMPORTS, f"{path.name} import 了 {sorted(imported - _ALLOWED_IMPORTS)}"


@pytest.mark.parametrize("code", SUBJECTS)
def test_mutation_unknown_field_is_detected(code):
    bindings = _module(code).BINDINGS
    bad = (dataclasses.replace(bindings[0], field=bindings[0].field + "__不存在"), *bindings[1:])
    problems = unmatched(bad, _keys(code))
    assert problems and bindings[0].meta_id in problems[0]
