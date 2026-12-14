"""``SubjectSpec.own_node_sheets``：非编码表单独成节点与全册顺序（spec formula-center-generalization-and-coverage
任务 14.2，用户 2026-12-14 决定 D2「截止测试」单独成节点）。

被测：``formula_instance._placement`` / ``_sheet_order`` 经 ``static_entries`` 与 ``build_entries`` 的输出。
变异（进程内 exec 改源码，不写磁盘）：两处读 ``own_node_sheets`` 的分支被拿掉 ⇒ 判据各自打红。
"""
from __future__ import annotations

import dataclasses
import sys
import types
from pathlib import Path

import pytest

from app.services.formula_hub import formula_instance as fi
from app.services.formula_hub.formula_instance import Snapshot
from app.services.formula_hub.formula_subjects import D2_OWN_NODE_SHEETS, SubjectSpec

#: 测试科目（未登记 SUBJECTS ⇒ 无值绑定、不读 D2 缓存）
BASE = SubjectSpec(code="Z9", sheet_resolver="", shared_sheets="")
OWN = dataclasses.replace(BASE, own_node_sheets=D2_OWN_NODE_SHEETS)


def _meta(mid: str, sheet: str, order: int = 10) -> dict:
    return {"id": mid, "name": mid, "formula": "x", "category": "计算", "source": "s", "sheets": [sheet],
            "order": order}


# 元数据故意乱序：截止测试写在最前，附注在编码表之间
META = [_meta("cut.a", "截止测试"), _meta("note.a", "附注上市"), _meta("t13.a", "Z9-13"),
        _meta("t1.a", "Z9-1"), _meta("cut.b", "截止测试", 20)]


def _ident(target: str) -> list[str]:
    return [target]


def _static(mod, spec):
    return mod.static_entries(spec, META, sheet_codes_of=_ident)


def _built(mod, spec):
    snap = Snapshot(subject=spec.code, wp_id="w", sheets=frozenset({"Z9-1", "Z9-13", "截止测试", "附注上市"}))
    return mod.build_entries(spec, META, snap, sheet_codes_of=_ident)


def _shape(entries):
    return [(e["id"].split(":", 2)[2], e["row_code"], tuple(e["sheet_codes"])) for e in entries]


def check_own_node(mod) -> None:
    want = [("t1.a", "Z9-1", ("Z9-1",)), ("t13.a", "Z9-13", ("Z9-13",)),
            ("cut.a", "截止测试", ("截止测试",)), ("cut.b", "截止测试", ("截止测试",)),
            ("note.a", "Z9-1", ("Z9-1",))]
    assert _shape(_static(mod, OWN)) == want
    assert _shape(_built(mod, OWN)) == want


def check_default_unchanged(mod) -> None:
    """不登记 ⇒ 截止测试与附注一样归审定表节点，顺序同改动前（非编码表按表名：截 < 附）。"""
    want = [("t1.a", "Z9-1"), ("t13.a", "Z9-13"), ("cut.a", "Z9-1"), ("cut.b", "Z9-1"), ("note.a", "Z9-1")]
    assert [s[:2] for s in _shape(_static(mod, BASE))] == want


def check_order_rule(mod) -> None:
    """独立节点表排在其余非编码表之前且按登记顺序，与表名字序无关（「验收」「乙表」字序都在「附注」之后）。"""
    spec = dataclasses.replace(BASE, own_node_sheets=("验收", "乙表"))
    meta = [_meta("n", "附注上市"), _meta("b", "乙表"), _meta("a", "验收"), _meta("c", "Z9-2")]
    got = [(e["id"].split(":", 2)[2], e["row_code"]) for e in mod.static_entries(spec, meta, sheet_codes_of=_ident)]
    assert got == [("c", "Z9-2"), ("a", "验收"), ("b", "乙表"), ("n", "Z9-1")]


def check_own_node_not_filtered_by_manifest(mod) -> None:
    """任务 15.1：页签清册里没有独立节点表（页面自带页签）⇒ 仍出条目；清册没有的编码表照旧滤掉；
    不登记独立节点的科目（D1 同型）照旧按清册滤掉该表。"""
    snap = Snapshot(subject="Z9", wp_id="w", sheets=frozenset({"Z9-1", "附注上市"}))
    got = [s[:2] for s in _shape(mod.build_entries(OWN, META, snap, sheet_codes_of=_ident))]
    assert got == [("t1.a", "Z9-1"), ("cut.a", "截止测试"), ("cut.b", "截止测试"), ("note.a", "Z9-1")]
    base = [s[:2] for s in _shape(mod.build_entries(BASE, META, snap, sheet_codes_of=_ident))]
    assert base == [("t1.a", "Z9-1"), ("note.a", "Z9-1")]


CHECKS = (check_own_node, check_default_unchanged, check_order_rule, check_own_node_not_filtered_by_manifest)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_production(check) -> None:
    check(fi)


def _mutant(old: str, new: str, name: str) -> types.ModuleType:
    src = Path(fi.__file__).read_text("utf-8")
    assert src.count(old) == 1, f"变异靶点须恰好一处: {old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = fi.__file__
    sys.modules[name] = mod
    exec(compile(src.replace(old, new), f"<{name}>", "exec"), mod.__dict__)  # noqa: S102 — 进程内变异
    return mod


MUTANTS = {
    "所属节点忽略字段": (" or sheet in spec.own_node_sheets else", " else", check_own_node),
    "顺序忽略字段": ("    if sheet in spec.own_node_sheets:\n        return (2, spec.own_node_sheets.index(sheet), sheet)\n",
                 "", check_order_rule),
    "清册过滤不豁免独立节点表": (" and s not in spec.own_node_sheets:", ":", check_own_node_not_filtered_by_manifest),
}


@pytest.mark.parametrize("label", list(MUTANTS))
def test_mutants_are_caught(label: str) -> None:
    old, new, check = MUTANTS[label]
    name = f"_own_node_mut_{abs(hash(label))}"
    try:
        mod = _mutant(old, new, name)
        check_default_unchanged(mod)  # 变异不碰默认路径
        with pytest.raises(AssertionError):
            check(mod)
    finally:
        sys.modules.pop(name, None)
