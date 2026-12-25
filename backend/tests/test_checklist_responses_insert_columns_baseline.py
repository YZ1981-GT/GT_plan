"""全仓 ``INSERT INTO checklist_responses`` 列清单零基线守卫。

真库 ``checklist_responses`` 只有 ``REAL_COLUMNS`` 中的 11 列，且 ``project_id`` NOT NULL、无默认。
任务 10 已清零漏 ``project_id`` 与写入幽灵列的生产站点；任一残留直接报错，不再保留 slack 或“修后下调”逻辑。

扫描口径（纯 AST，不做文本匹配）：
- 只看 ``backend/app/**/*.py`` 里非 docstring 的字符串常量与 f-string；
- f-string 的插值段记为 ``{…}``，动态列不计入两类缺陷；
- 列清单取 ``INSERT INTO checklist_responses (`` 后第一个括号。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

#: 真库列（V085 + V089 + V098 + V161 叠加后，information_schema 现查）
REAL_COLUMNS = frozenset({
    "id", "project_id", "wp_id", "item_id", "conclusion", "remark", "wp_ref",
    "updated_by", "created_at", "updated_at", "content_version",
})

#: 2026-12-24 任务 10 收口：两类生产违规都必须保持为 0。
BASELINE_MISSING_PROJECT_ID = 0
BASELINE_UNKNOWN_COLUMN = 0

_PAT = re.compile(r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+checklist_responses\s*\(([^)]*)\)", re.IGNORECASE)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def _string_texts(tree: ast.AST) -> list[tuple[int, str]]:
    skip = _docstring_nodes(tree)
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("{…}")
            out.append((node.lineno, "".join(parts)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            out.append((node.lineno, node.value))
    return out


def scan_source(source: str, path: str = "<mem>") -> list[dict]:
    """返回该源码里每个 INSERT 站点的列清单与缺陷分类。"""
    tree = ast.parse(source)
    sites: list[dict] = []
    seen_f_parts: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for v in node.values:
                seen_f_parts.add(id(v))
    for lineno, text in _string_texts(tree):
        for m in _PAT.finditer(text):
            cols = [c.strip().strip('"') for c in m.group(1).replace("\n", " ").split(",") if c.strip()]
            dynamic = any("{…}" in c for c in cols)
            unknown = [c for c in cols if "{…}" not in c and c not in REAL_COLUMNS]
            sites.append({
                "path": path, "line": lineno, "cols": cols, "dynamic": dynamic,
                "missing_project_id": "project_id" not in cols,
                "unknown": unknown,
            })
    return sites


def _all_sites() -> list[dict]:
    sites: list[dict] = []
    for p in sorted(APP.rglob("*.py")):
        # utf-8-sig：仓内有带 BOM 的源文件，按 utf-8 解码 ast.parse 会报 U+FEFF
        src = p.read_bytes().decode("utf-8-sig", errors="replace")
        if "checklist_responses" not in src:
            continue
        # f-string 内的常量片段会被 ast.walk 单独再遇到一次 ⇒ 去重（同行同文本只算一次）
        uniq: dict[tuple[int, str], dict] = {}
        for s in scan_source(src, str(p.relative_to(APP.parent)).replace("\\", "/")):
            uniq[(s["line"], ",".join(s["cols"]))] = s
        sites.extend(uniq.values())
    return sites


def test_scanner_self_check():
    """反向自检：扫描器能命中坏样本、放过好样本，且不被 docstring / 注释骗到。"""
    bad = scan_source('q = "INSERT INTO checklist_responses (wp_id, item_id, value) VALUES (1,2,3)"')
    assert len(bad) == 1 and bad[0]["missing_project_id"] and bad[0]["unknown"] == ["value"]
    good = scan_source('q = "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark)"')
    assert len(good) == 1 and not good[0]["missing_project_id"] and not good[0]["unknown"]
    doc = scan_source('def f():\n    """INSERT INTO checklist_responses (from snapshot rows)"""\n    return 1\n')
    assert doc == [], "docstring 被当成真实写入站点"
    comment = scan_source('# INSERT INTO checklist_responses (wp_id)\nx = 1\n')
    assert comment == [], "注释被当成真实写入站点"
    dyn = scan_source('f = "remark"\nq = f"INSERT INTO checklist_responses (id, project_id, {f})"')
    assert dyn and dyn[0]["dynamic"] and not dyn[0]["unknown"]


def test_real_scan_is_not_empty():
    """防空转：真实扫描必须命中站点（否则口径失效，两条基线断言会恒绿）。"""
    assert len(_all_sites()) >= 60


def test_missing_project_id_is_zero():
    offenders = [s for s in _all_sites() if s["missing_project_id"] and not s["dynamic"]]
    assert BASELINE_MISSING_PROJECT_ID == 0, "任务 10 已收口，missing 基线不得重新抬高"
    assert len(offenders) == 0, (
        "checklist_responses INSERT 漏写 project_id（真库 NOT NULL，必失败）：\n"
        + "\n".join(f"  {s['path']}:{s['line']} cols={s['cols']}" for s in offenders)
    )


def test_unknown_columns_are_zero():
    offenders = [s for s in _all_sites() if s["unknown"]]
    assert BASELINE_UNKNOWN_COLUMN == 0, "任务 10 已收口，unknown 基线不得重新抬高"
    assert len(offenders) == 0, (
        "checklist_responses INSERT 写入不存在列：\n"
        + "\n".join(
            f"  {s['path']}:{s['line']} 不存在列={s['unknown']}" for s in offenders
        )
    )


def test_formula_runtime_adapter_is_clean():
    """本 spec 修过的站点钉死为干净（回退即红）。"""
    mine = [s for s in _all_sites() if s["path"].endswith("formula_runtime/adapters/workpaper.py")]
    assert mine, "适配器 INSERT 站点未被扫描到（口径失效）"
    assert all(not s["missing_project_id"] and not s["unknown"] for s in mine), mine


def test_public_zero_guards_reject_injected_offenders(monkeypatch):
    """断言级故障注入：missing / unknown 两个公开守卫都不能因零基线而恒绿。"""
    module = sys.modules[__name__]
    missing = {
        "path": "app/fake.py",
        "line": 1,
        "cols": ["id", "wp_id", "item_id", "remark"],
        "dynamic": False,
        "missing_project_id": True,
        "unknown": [],
    }
    monkeypatch.setattr(module, "_all_sites", lambda: [missing])
    with pytest.raises(AssertionError, match="漏写 project_id"):
        test_missing_project_id_is_zero()

    unknown = {
        **missing,
        "cols": ["id", "project_id", "wp_id", "item_id", "value"],
        "missing_project_id": False,
        "unknown": ["value"],
    }
    monkeypatch.setattr(module, "_all_sites", lambda: [unknown])
    with pytest.raises(AssertionError, match="不存在列"):
        test_unknown_columns_are_zero()
