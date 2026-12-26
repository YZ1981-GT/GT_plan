"""Instance-bound call edges for the writer inventory's delegation closure.

spec ``checklist-response-write-contract-closure`` moved every ``checklist_responses`` write
behind a class-based primitive: ``writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)``
followed by ``await writer.upsert(...)``. The delegation resolver follows module functions and
``ImportedClass.method(...)`` calls only, so the 63 migrated writers fell out of the writer set --
an under-count, not a migration (spec ``writer-bulk-m10-review-followups`` W0).

Edges are restored conservatively:

* a binding is function-local: ``x = [await] Cls(...)``, ``x = [await] Cls.factory(...)``, a
  parameter annotated ``Cls`` / ``Cls | None`` / ``Optional[Cls]`` / ``"Cls"``, or
  ``x = [await] f(...)`` where module-level ``f`` is annotated ``-> Cls``;
* ``x.leaf`` gets an edge only when ``Cls`` is an explicitly imported class and ``Cls.leaf``
  itself writes a content store through SQL.

Measured 2026-12-25: following every instance-bound call adds 56 rows, mostly deliverable
rendering that assigns ``file_path`` on non-workpaper models; following calls to methods that
write directly in any form adds 35. The SQL restriction adds 19 rows, all real content-store
writes. The edge is recorded as ``Cls.leaf`` in ``called_dotted`` -- the form the resolver
already resolves through the module's import bindings -- so the closure code is unchanged.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parents[3]


def _annotated_class(node: ast.AST | None) -> str | None:
    """Class name an annotation names, or None when it is not exactly one class."""
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id if node.id[:1].isupper() else None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _annotated_class(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        names = {_annotated_class(node.left), _annotated_class(node.right)} - {None, "None"}
        return names.pop() if len(names) == 1 else None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        if node.value.id == "Optional":
            return _annotated_class(node.slice)
    return None


def _bindings(
    function: ast.AST,
    returns: dict[str, str],
    iter_own_nodes: Callable[[ast.AST], Iterator[ast.AST]],
) -> dict[str, str]:
    """Local name -> class name, from parameters and single-target assignments."""
    bound: dict[str, str] = {}
    args = getattr(function, "args", None)
    if args is not None:
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            cls = _annotated_class(arg.annotation)
            if cls:
                bound[arg.arg] = cls
    for node in iter_own_nodes(function):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        value = node.value.value if isinstance(node.value, ast.Await) else node.value
        if not isinstance(target, ast.Name) or not isinstance(value, ast.Call):
            continue
        func = value.func
        if isinstance(func, ast.Name):
            cls = func.id if func.id[:1].isupper() else returns.get(func.id)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            cls = func.value.id if func.value.id[:1].isupper() else None
        else:
            cls = None
        if cls:
            bound[target.id] = cls
    return bound


def add_instance_call_edges(
    functions: list[dict[str, Any]],
    iter_functions: Callable[[ast.AST], Iterable[tuple[str, ast.AST]]],
    iter_own_nodes: Callable[[ast.AST], Iterator[ast.AST]],
) -> list[dict[str, Any]]:
    """Add ``Cls.leaf`` to ``called_dotted`` for instance calls that reach an SQL writer method.

    Only modules that contain a candidate call (``<unimported name>.<leaf of an SQL writer
    method>``) are parsed a second time, so the extra cost stays proportional to the callers.
    Mutates and returns ``functions``.
    """
    sql_methods = {
        f"{item['module']}.{item['qualname']}"
        for item in functions
        if "." in item["qualname"] and item["facts_obj"].sql_update_columns
    }
    leaves = {name.rsplit(".", 1)[-1] for name in sql_methods}
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in functions:
        imports = item["import_bindings"]
        for dotted in item["facts_obj"].called_dotted:
            root, _, leaf = dotted.partition(".")
            if leaf in leaves and root not in imports:
                candidates[item["source_path"]].append(item)
                break
    for source_path, items in sorted(candidates.items()):
        tree = ast.parse((_REPO / source_path).read_text(encoding="utf-8-sig"))
        returns = {
            node.name: cls
            for node in getattr(tree, "body", [])
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and (cls := _annotated_class(node.returns))
        }
        nodes = dict(iter_functions(tree))
        for item in items:
            node = nodes.get(item["qualname"])
            if node is None:
                continue
            bound = _bindings(node, returns, iter_own_nodes)
            facts = item["facts_obj"]
            for dotted in list(facts.called_dotted):
                root, _, leaf = dotted.partition(".")
                origin = item["import_bindings"].get(bound.get(root, ""))
                if origin and f"{origin}.{leaf}" in sql_methods:
                    facts.called_dotted.add(f"{bound[root]}.{leaf}")
    return functions
