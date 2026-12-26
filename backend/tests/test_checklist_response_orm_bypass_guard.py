"""``checklist_responses`` 不得经 ORM 绕过 writer 写入（spec ``writer-bulk-m10-review-followups`` R5.4）。

``ChecklistResponseWriter`` 是该表的唯一写入原语（只认 active 底稿、项目取自底稿、版本列 +1）。
现状（2026-12-25 现扫）：``backend/app`` 里没有映射这张表的 ORM 模型，也没有 ``ChecklistResponse(...)``
构造。守卫钉住两点，任一出现即红：

1. 任何类声明 ``__tablename__ = "checklist_responses"``（有了模型就能 ``session.add`` / ``merge`` 绕过 writer）；
2. 构造 ``ChecklistResponse(...)`` 后交给 ``add`` / ``add_all`` / ``merge``。

判据用 AST（只看真实节点，docstring 与注释不算）。
"""

from __future__ import annotations

import ast
import warnings
from pathlib import Path

_APP = Path(__file__).resolve().parents[1] / "app"
_TABLE = "checklist_responses"
_MODEL = "ChecklistResponse"


def _violations(source: str, label: str) -> list[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)  # 其他文件里的旧转义写法，与本守卫无关
        tree = ast.parse(source)
    found: list[str] = []
    constructed: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                targets = stmt.targets if isinstance(stmt, ast.Assign) else (
                    [stmt.target] if isinstance(stmt, ast.AnnAssign) else []
                )
                value = getattr(stmt, "value", None)
                if any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in targets) and (
                    isinstance(value, ast.Constant) and value.value == _TABLE
                ):
                    found.append(f"{label}:{node.lineno} 类 {node.name} 映射了 {_TABLE}")
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            if (isinstance(func, ast.Name) and func.id == _MODEL) or (
                isinstance(func, ast.Attribute) and func.attr == _MODEL
            ):
                constructed.update(t.id for t in node.targets if isinstance(t, ast.Name))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in {"add", "add_all", "merge"}:
            continue
        for arg in node.args:
            direct = isinstance(arg, ast.Call) and (
                (isinstance(arg.func, ast.Name) and arg.func.id == _MODEL)
                or (isinstance(arg.func, ast.Attribute) and arg.func.attr == _MODEL)
            )
            named = isinstance(arg, ast.Name) and arg.id in constructed
            if direct or named:
                found.append(f"{label}:{node.lineno} {node.func.attr}({_MODEL}) 绕过 writer")
    return found


def test_no_orm_path_to_checklist_responses() -> None:
    violations: list[str] = []
    for path in sorted(_APP.rglob("*.py")):
        violations.extend(_violations(path.read_text(encoding="utf-8"), str(path.relative_to(_APP))))
    assert not violations, (
        "checklist_responses 只能经 ChecklistResponseWriter 写入：\n" + "\n".join(violations)
    )


def test_guard_detects_each_bypass_shape() -> None:
    """判据自检：三种绕过写法都能抓到，docstring 里的说明文字不算。"""
    model = 'class ChecklistResponse(Base):\n    __tablename__ = "checklist_responses"\n'
    annotated = 'class Row(Base):\n    __tablename__: str = "checklist_responses"\n'
    add_direct = "def f(db):\n    db.add(models.ChecklistResponse(item_id='x'))\n"
    merge_named = "async def f(db):\n    row = ChecklistResponse(item_id='x')\n    await db.merge(row)\n"
    prose = '"""示例：db.add(ChecklistResponse(...)) 是禁止写法。"""\n'

    assert len(_violations(model, "m")) == 1
    assert len(_violations(annotated, "a")) == 1
    assert len(_violations(add_direct, "d")) == 1
    assert len(_violations(merge_named, "n")) == 1
    assert _violations(prose, "p") == []
