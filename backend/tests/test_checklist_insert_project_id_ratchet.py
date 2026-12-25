"""``checklist_responses`` 裸 SQL INSERT 必须写 ``project_id`` 的零基线守卫。

真库 ``checklist_responses.project_id`` NOT NULL、无默认；PG 在 ``ON CONFLICT`` 前校验待插入元组，
因此漏列时新行与已有行都会失败。任务 10 已把生产残留清零，``BASELINE`` 固定为空，现扫发现任一
遗漏都直接报错，不再允许用“稍后下调”的基线掩盖。

口径（AST）：字符串常量 / f-string 里出现 ``INSERT INTO checklist_responses (列…) VALUES|SELECT`` 且列清单没有
``project_id``，按「文件::所在函数」计数。注释不在 AST 里；docstring 里的这类字样后面不跟 VALUES / SELECT，不计。
"""
from __future__ import annotations

import ast
import re
import sys
import warnings
from collections import Counter
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
_INSERT = re.compile(r"INSERT\s+INTO\s+checklist_responses\s*\(([^)]*)\)\s*(?:VALUES|SELECT)\b", re.I | re.S)

#: 2026-12-24 任务 10 收口：生产代码现扫必须为 0；禁止重新抬高基线。
BASELINE: dict[str, int] = {}


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _violations(source: str) -> Counter[str]:
    with warnings.catch_warnings():  # 个别生产 docstring 含 \d 等转义，解析时的 SyntaxWarning 与本判据无关
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(parents.get(node), ast.JoinedStr):  # f-string 的字面量片段随整串算一次
            continue
        text = _text(node)
        if not text:
            continue
        for match in _INSERT.finditer(text):
            columns = {c.strip().strip('"').lower() for c in match.group(1).split(",")}
            if "project_id" in columns:
                continue
            owner = parents.get(node)
            while owner is not None and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                owner = parents.get(owner)
            found[owner.name if owner is not None else "<module>"] += 1
    return found


def scan() -> dict[str, int]:
    out: dict[str, int] = {}
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP.parent).as_posix()
        for func, n in _violations(path.read_text(encoding="utf-8")).items():
            out[f"{rel}::{func}"] = n
    return out


def test_real_scan_has_zero_insert_without_project_id():
    assert BASELINE == {}, "任务 10 已收口，BASELINE 不得重新抬高"
    offenders = scan()
    assert not offenders, (
        "checklist_responses 裸 INSERT 漏写 project_id（真库 NOT NULL，PG 上新行、已有行都会失败）："
        f"{offenders}。请改用 ChecklistResponseWriter；不得把违规重新加入 BASELINE。"
    )


def test_d1_import_has_no_raw_insert_without_project_id():
    assert not {k: v for k, v in scan().items() if "/_d1_import_export/" in k}


def test_scanner_catches_and_ignores_the_right_shapes():
    """判据自测：漏写计入；写了 project_id、docstring、注释、f-string 动态列名都不误报。"""
    source = '''
def bad(db):
    db.execute("INSERT INTO checklist_responses (id, wp_id, item_id, remark) VALUES (:a, :b, :c, :d)")

async def bad_select(db):
    await db.execute("""INSERT INTO checklist_responses (id, wp_id, item_id)
        SELECT :id, :w, :i""")

def good(db, column):
    """说明：INSERT INTO checklist_responses (from snapshot rows) 只是文档。"""
    db.execute(f"INSERT INTO checklist_responses (id, project_id, wp_id, item_id, {column}, "  # noqa: S608
               "updated_at) VALUES (:id, :p, :w, :i, :v, now())")
    # INSERT INTO checklist_responses (id, wp_id) VALUES (...)  注释不计
'''
    assert _violations(source) == Counter({"bad": 1, "bad_select": 1})


def test_public_zero_guard_rejects_injected_violation(monkeypatch):
    """断言级故障注入：扫描器若返回坏站点，公开零基线守卫必须真实打红。"""
    module = sys.modules[__name__]
    monkeypatch.setattr(
        module,
        "scan",
        lambda: {"app/routers/fake.py::bad_insert": 1},
    )
    with pytest.raises(AssertionError, match="漏写 project_id"):
        test_real_scan_has_zero_insert_without_project_id()
