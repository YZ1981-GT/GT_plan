"""writer 清册：经实例调用写内容库的函数必须仍是 writer（spec writer-bulk-m10-review-followups W0）。

spec 245 把 ``checklist_responses`` 的写入收进 ``ChecklistResponseWriter``：调用方先
``writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)`` 再 ``await writer.upsert(...)``。
委派解析原先只认模块函数和 ``导入类.method`` 静态调用，63 个迁移后的写入点掉出 writer 集合，
overlay 裁决变成「源码不存在」。修法在 ``writer_inventory_instance_bindings``，本文件钉住：
合成源码正反例、真实行、全仓独立对账。
"""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_BACKEND = Path(__file__).resolve().parents[2]
_GEN_DIR = _BACKEND / "scripts" / "gen"
_INVENTORY_PATH = _BACKEND / "data" / "workpaper_writer_inventory.json"
_APP = _BACKEND / "app"
_UPSERT = "app.services.checklist_response_writer::ChecklistResponseWriter.upsert"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def generator() -> ModuleType:
    return _load("instance_bindings_writer_inventory_generator", _GEN_DIR / "generate_workpaper_writer_inventory.py")


@pytest.fixture(scope="module")
def bindings() -> ModuleType:
    if str(_GEN_DIR) not in sys.path:
        sys.path.insert(0, str(_GEN_DIR))
    return _load("instance_bindings_under_test", _GEN_DIR / "writer_inventory_instance_bindings.py")


_PRIMITIVE = '''
from sqlalchemy import text

class Primitive:
    @classmethod
    async def for_workpaper(cls, db, wp_id):
        return cls()

    async def upsert(self, item_id, remark):
        await self.db.execute(text("UPDATE checklist_responses SET remark = :v WHERE item_id = :i"))

class Renderer:
    def render(self, target):
        target.file_path = "out.docx"
'''

_CALLERS = '''
from pkg.prim import Primitive, Renderer

async def via_factory(db, wp_id):
    writer = await Primitive.for_workpaper(db, wp_id)
    await writer.upsert("a", "x")

async def via_annotation(rows, writer: Primitive | None = None):
    await writer.upsert("b", "y")

async def _scope(db, wp_id) -> Primitive:
    return await Primitive.for_workpaper(db, wp_id)

async def via_returning_helper(db, wp_id):
    scope = await _scope(db, wp_id)
    await scope.upsert("c", "z")

def non_sql_method(target):
    renderer = Renderer()
    renderer.render(target)

async def unbound(writer):
    await writer.upsert("d", "w")
'''


def _world(generator: ModuleType, bindings: ModuleType, tmp_path: Path, monkeypatch) -> dict[str, list[str]]:
    sources = {"pkg/prim.py": _PRIMITIVE, "pkg/callers.py": _CALLERS}
    functions: list[dict[str, Any]] = []
    for rel, source in sources.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(source, encoding="utf-8")
        tree = ast.parse(source)
        module = rel[:-3].replace("/", ".")
        imports = generator._module_import_targets(tree)
        for qualname, node in generator._iter_functions(tree):
            functions.append(
                {
                    "writer_id": f"{module}::{qualname}",
                    "module": module,
                    "source_path": rel,
                    "qualname": qualname,
                    "facts_obj": generator._collect_facts(node),
                    "import_bindings": imports,
                }
            )
    monkeypatch.setattr(bindings, "_REPO", tmp_path)
    bindings.add_instance_call_edges(functions, generator._iter_functions, generator._iter_own_nodes)
    return generator._propagate_content_writers(functions)


def test_bound_instance_calls_to_an_sql_writer_method_are_delegations(generator, bindings, tmp_path, monkeypatch) -> None:
    delegated = _world(generator, bindings, tmp_path, monkeypatch)
    target = ["pkg.prim::Primitive.upsert"]
    assert delegated.get("pkg.callers::via_factory") == target
    assert delegated.get("pkg.callers::via_annotation") == target
    assert delegated.get("pkg.callers::via_returning_helper") == target


def test_unbound_or_non_sql_instance_calls_add_no_edge(generator, bindings, tmp_path, monkeypatch) -> None:
    """反向：没有绑定的名字不猜；绑到只改内存属性的方法不算写内容库（实测的误报类）。"""
    delegated = _world(generator, bindings, tmp_path, monkeypatch)
    assert "pkg.callers::unbound" not in delegated
    assert "pkg.callers::non_sql_method" not in delegated
    assert "pkg.callers::_scope" not in delegated, "工厂只构造实例，不写库"


def test_migrated_checklist_writers_are_back_in_the_inventory() -> None:
    """真实行：代表性迁移点经 writer 原语写库，仍是 checklist lane 的 writer。"""
    entries = {e["writer_id"]: e for e in json.loads(_INVENTORY_PATH.read_text(encoding="utf-8"))["entries"]}
    assert entries[_UPSERT]["adjudication"]["domain"] == "checklist_response_store"
    for writer_id in (
        "app.services.m10_other_equity_instruments_service::import_data",
        "app.services.l6_special_payables_service::import_data",
        "app.routers.wp_render_strategies._d1_import_export._d1_cells::upsert_d1_response",
    ):
        row = entries[writer_id]
        assert _UPSERT in row["delegates_to_content_writer"], (writer_id, row["delegates_to_content_writer"])
        assert row["adjudication"]["status"] == "adjudicated", writer_id


def _independent_writer_callers() -> set[str]:
    """独立现算：函数内把 ``ChecklistResponseWriter.for_workpaper(...)`` 绑给名字、或形参注解为
    ``ChecklistResponseWriter``，并调用该名字的 ``.upsert``。不调用被测模块。"""
    found: set[str] = set()
    for path in sorted(_APP.rglob("*.py")):
        if path.name == "checklist_response_writer.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        module = ".".join(path.relative_to(_BACKEND).with_suffix("").parts)
        stack: list[tuple[str, ast.AST]] = [("", tree)]
        while stack:
            prefix, parent = stack.pop()
            for child in ast.iter_child_nodes(parent):
                if isinstance(child, ast.ClassDef):
                    stack.append((f"{prefix}{child.name}.", child))
                    continue
                if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    stack.append((prefix, child))
                    continue
                qualname = f"{prefix}{child.name}"
                stack.append((f"{qualname}.", child))
                names = {
                    a.arg for a in (*child.args.args, *child.args.kwonlyargs)
                    if a.annotation is not None and "ChecklistResponseWriter" in ast.unparse(a.annotation)
                }
                own = [n for n in ast.walk(child) if n is not child]
                nested = {id(n) for f in own if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                          for n in ast.walk(f)}
                for node in own:
                    if id(node) in nested:
                        continue
                    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        if "ChecklistResponseWriter.for_workpaper" in ast.unparse(node.value):
                            names.add(node.targets[0].id)
                calls = {
                    node.func.value.id
                    for node in own
                    if id(node) not in nested and isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute) and node.func.attr == "upsert"
                    and isinstance(node.func.value, ast.Name)
                }
                if names & calls:
                    found.add(f"{module}::{qualname}")
    return found


def test_every_writer_primitive_caller_is_a_delegating_writer_row() -> None:
    """全仓对账：每个持有 writer 并调 upsert 的函数都委派到 ``ChecklistResponseWriter.upsert``。

    分母非空（迁移点 > 30 个）⇒ 判据不会因扫描范围失效而恒绿。
    """
    callers = _independent_writer_callers()
    assert len(callers) > 30, sorted(callers)
    entries = {e["writer_id"]: e for e in json.loads(_INVENTORY_PATH.read_text(encoding="utf-8"))["entries"]}

    def covered(writer_id: str) -> bool:
        row = entries.get(writer_id)
        if row is None:
            return False
        facts = row["facts"]
        # 自身就直接写库的行不记委派链（生成器只给非直接写入方记），它照样在 writer 集合里
        direct = any(facts[key] for key in ("sql_update_columns", "content_fields_written", "version_fields_written"))
        return direct or _UPSERT in row["delegates_to_content_writer"]

    missing = sorted(c for c in callers if not covered(c))
    assert missing == [], f"清册漏掉了经 writer 原语写库的函数：{missing}"
