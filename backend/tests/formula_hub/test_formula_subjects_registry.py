"""公式中心科目登记守卫（spec formula-center-generalization-and-coverage 任务 3.1，C1 / C4，R3.2 / R3.4）。

1. ``SUBJECTS`` 每项登记的「模块路径:属性名」都能 :func:`formula_subjects.resolve`（None / 空串跳过），
   ``bindings`` 解析出 ``SubjectBindings``、``code`` 与键一致；
2. ``formula_subjects`` / ``formula_value_bindings`` 只 import 标准库与同包纯标准库模块（ast 解析，传递闭包也查）；
3. 不同科目值绑定的 ``(条目, 字段)`` 不相交；
4. 变异：进程内构造撞键的绑定表、写错的登记路径、注入非标准库 import，判据必须报出。
"""
from __future__ import annotations

import ast
import dataclasses
import sys
from pathlib import Path

import pytest

from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub import formula_value_bindings as fvb

HUB_DIR = Path(fs.__file__).resolve().parent
HUB_PKG = "app.services.formula_hub"

#: 只依赖标准库的同包模块；彼此可以互相 import（登记 → 元数据路径、绑定 → 登记），其他同包模块一律不行
PURE_MODULES = frozenset({"formula_subjects", "formula_value_bindings", "formula_meta"})
#: 必须保持纯标准库的入口（``formula_push.rules`` / ``checklist_*`` 会 import，不能拉起实例服务）
ENTRY_MODULES = ("formula_subjects", "formula_value_bindings")


def _registered_paths(spec: fs.SubjectSpec) -> list[tuple[str, str]]:
    out = []
    for f in dataclasses.fields(spec):
        value = getattr(spec, f.name)
        if f.name in ("code", "item_prefixes", "own_node_sheets") or value is None or value == "":
            continue
        for path in value if isinstance(value, tuple) else (value,):
            out.append((f.name, path))
    return out


def unresolvable(subjects) -> list[str]:
    bad = []
    for code, spec in subjects.items():
        for name, path in _registered_paths(spec):
            try:
                fs.resolve(path)
            except Exception as exc:  # noqa: BLE001 — 守卫要把任何解析失败报出来
                bad.append(f"{code}.{name} = {path!r}：{type(exc).__name__}: {exc}")
    return bad


def impure_imports(source: str) -> list[str]:
    """不在标准库、也不是 :data:`PURE_MODULES` 的 import。"""
    bad = []

    def ok(module: str) -> bool:
        if module.split(".")[0] in sys.stdlib_module_names:
            return True
        return module.startswith(f"{HUB_PKG}.") and module[len(HUB_PKG) + 1:] in PURE_MODULES

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names if not ok(a.name)]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                bad.append("." * node.level + module)
            elif module == HUB_PKG:
                bad += [f"{module}.{a.name}" for a in node.names if a.name not in PURE_MODULES]
            elif not ok(module):
                bad.append(module)
    return bad


def _source(name: str) -> str:
    return (HUB_DIR / f"{name}.py").read_text(encoding="utf-8")


def all_bindings(subjects) -> dict[str, tuple]:
    return {code: fvb.subject_bindings(code).bindings for code in subjects}


# ── 守卫 ──────────────────────────────────────────────────────────────────────


def test_registered_paths_resolve():
    assert unresolvable(fs.SUBJECTS) == []


def test_registry_shape():
    assert fs.META_SUBJECTS == frozenset(fs.SUBJECTS)
    for code, spec in fs.SUBJECTS.items():
        assert spec.code == code
        assert spec.item_prefixes, f"{code} 没登记值来源条目前缀"
        if spec.bindings:
            assert isinstance(fs.resolve(spec.bindings), fvb.SubjectBindings), code
        assert fs.meta_path(code).name == f"{code.lower()}.json"


def test_d1_registration_is_the_d1_module_data():
    """D1 登记就是 d1_value_bindings 的数据，Binding 是同一个类（重导出）。"""
    sb = fvb.subject_bindings("D1")
    assert sb is vb.SUBJECT_BINDINGS
    assert sb.bindings is vb.BINDINGS and sb.check_bindings is vb.CHECK_BINDINGS
    assert vb.Binding is fvb.Binding
    assert all(fs.subject_for_item(b.item) == "D1" for b in vb.BINDINGS)


@pytest.mark.parametrize("name", sorted(PURE_MODULES))
def test_pure_modules_import_stdlib_only(name):
    """入口模块与它们 import 的同包模块（传递闭包 = :data:`PURE_MODULES`）都只依赖标准库。"""
    assert impure_imports(_source(name)) == []


def test_entry_modules_closure_within_pure_set():
    assert set(ENTRY_MODULES) <= PURE_MODULES


def test_no_cross_subject_collisions():
    assert fvb.cross_subject_collisions(all_bindings(fs.SUBJECTS)) == []


# ── 变异 ──────────────────────────────────────────────────────────────────────


def test_mutation_cross_subject_collision_detected():
    """另一个科目登记了 D1 已有的 ``(条目, 字段)`` ⇒ 报出该交集项与两个科目。"""
    d1 = vb.BINDINGS
    stolen = dataclasses.replace(d1[2], meta_id="d9-x.stolen")
    other = (fvb.Binding("d9-x.own", "D9-own-rows", fvb.EACH_ROW, "amount"), stolen)
    found = fvb.cross_subject_collisions({"D1": d1, "D9": other})
    assert found == [(stolen.item, stolen.field, ("D1", "D9"))]


def test_mutation_bad_registered_path_detected():
    broken = dataclasses.replace(fs.SUBJECTS["D1"], sheet_resolver=f"{HUB_PKG}.d1_formula_instance:no_such_resolver")
    typo_module = dataclasses.replace(fs.SUBJECTS["D1"], bindings=f"{HUB_PKG}.d1_value_binding:SUBJECT_BINDINGS")
    no_colon = dataclasses.replace(fs.SUBJECTS["D1"], shared_sheets="app.routers.wp_surfaced_d1.D1_SHARED_SHEETS")
    for spec in (broken, typo_module, no_colon):
        assert unresolvable({"D1": spec}), spec


@pytest.mark.parametrize("injected", [
    "from app.services.formula_hub import d1_formula_instance\n",
    "from app.services.formula_hub.d1_value_bindings import BINDINGS\n",
    "import sqlalchemy\n",
    "from . import formula_meta\n",
])
@pytest.mark.parametrize("name", ENTRY_MODULES)
def test_mutation_impure_import_detected(name, injected):
    assert impure_imports(_source(name) + "\n" + injected)
