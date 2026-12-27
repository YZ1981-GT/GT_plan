"""前端 AI 按钮调用的 section 必须在后端 AI 端点登记（全循环）。

缺陷来源（spec frontend-type-debt-zero 任务 20 / 28）：D4~D7 共 15 个 AI 按钮调用后端
`_SUPPORTED_SECTIONS` 没登记的 section，端点 400、前端吞成「AI 生成失败」，持续数月没人发现。
任务 20 只给 D 循环加了前端守卫；本文件把对齐检查固化到全部循环：

1. 每个 ``use*AiGenerate.ts`` 的 section 联合类型 ⊆ 它调用的后端端点实际校验的集合
   （vue-tsc 保证组件调用 ⊆ 联合类型，两者合起来覆盖所有走 composable 的按钮）；
2. 组件里直接 ``http.post(`…/xx/ai-generate`, { section: 'x' …})`` 的字面量 ⊆ 后端集合；
3. 通用端点 ``/ai/generate-text`` 接受任意 section，不检查；但 H3 映射到专属端点的值要登记。

后端集合按 AST 取：AI 路由函数体里 ``if <x> not in _NAME:`` 的 ``_NAME``，import 模块取值。
"""

from __future__ import annotations

import ast
import importlib
import re
from functools import lru_cache
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROUTERS = BACKEND / "app" / "routers"
FE_SRC = BACKEND.parent / "audit-platform" / "frontend" / "src"

_UNION_RE = re.compile(r"export type (\w+AiSection)\s*=([\s\S]*?)\n\n")
_ENDPOINT_RE = re.compile(r"`/api/workpapers/\$\{[^}]+\}/([^`]+)`")
_DIRECT_POST_RE = re.compile(
    r"`/api/workpapers/\$\{[^}]+\}/([\w/-]*ai-generate)`\s*,\s*\{\s*section:\s*'([\w-]+)'"
)
_GENERIC_ENDPOINT = "ai/generate-text"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


@lru_cache(maxsize=1)
def backend_sections() -> dict[str, tuple[str, frozenset[str]]]:
    """端点后缀（``{wp_id}/`` 之后，``{section}`` 记成 ``*``）→ (模块, 校验集合)。"""
    out: dict[str, tuple[str, frozenset[str]]] = {}
    for py in ROUTERS.rglob("*.py"):
        src = _read(py)
        if "@router.post" not in src or "/ai" not in src:
            continue
        tree = ast.parse(src)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            paths = [
                d.args[0].value
                for d in fn.decorator_list
                if isinstance(d, ast.Call)
                and getattr(d.func, "attr", "") == "post"
                and d.args
                and isinstance(d.args[0], ast.Constant)
                and re.search(r"/ai(-generate)?(/|$)", str(d.args[0].value))
            ]
            if not paths:
                continue
            names = {
                c.comparators[0].id
                for c in ast.walk(fn)
                if isinstance(c, ast.Compare)
                and isinstance(c.ops[0], ast.NotIn)
                and isinstance(c.comparators[0], ast.Name)
                and c.comparators[0].id.startswith("_")
            }
            if len(names) != 1:
                continue  # 不按集合校验的端点（如通用生成）不纳入
            mod_name = py.relative_to(BACKEND).with_suffix("").as_posix().replace("/", ".")
            secs = frozenset(getattr(importlib.import_module(mod_name), names.pop()))
            for p in paths:
                m = re.search(r"\{wp_id\}/(.+)$", p)
                if m:
                    out[m.group(1).replace("{section}", "*")] = (py.relative_to(BACKEND).as_posix(), secs)
    return out


def _composables() -> list[Path]:
    return sorted(FE_SRC.rglob("use*AiGenerate.ts"))


def _union_of(src: str) -> set[str] | None:
    m = _UNION_RE.search(src)
    if not m:
        return None
    return set(re.findall(r"'([^']+)'", re.sub(r"//.*", "", m.group(2))))


def _unregistered(union: set[str], secs: frozenset[str]) -> list[str]:
    return sorted(union - secs)


# ─── 自检 ────────────────────────────────────────────────────────────────────


def test_scan_surface_not_empty() -> None:
    """扫描面不能静默变空：后端集合 ≥ 30 个端点，前端 composable ≥ 30 个。"""
    assert len(backend_sections()) >= 30
    assert len(_composables()) >= 30


def test_detector_catches_unregistered_name() -> None:
    """判据非空转：未登记的名字必须被找出来。"""
    assert _unregistered({"adj-conclusion", "not-registered-x"}, frozenset({"adj-conclusion"})) == ["not-registered-x"]


# ─── 1. composable 联合类型 ⊆ 后端集合 ───────────────────────────────────────


@pytest.mark.parametrize("ts", _composables(), ids=lambda p: p.name)
def test_composable_union_registered(ts: Path) -> None:
    src = _read(ts)
    endpoints = [re.sub(r"\$\{[^}]+\}", "*", m.group(1)) for m in _ENDPOINT_RE.finditer(src)]
    assert endpoints, f"{ts.name} 未找到 AI 端点模板"
    union = _union_of(src)
    if union is None:
        # 无联合类型只允许走通用端点（接受任意 section）；H3 命中映射才改走专属端点，映射值由下方单测检查
        assert _GENERIC_ENDPOINT in endpoints, (
            f"{ts.name} 调专属端点 {endpoints} 却没有 section 联合类型（调用点无类型约束）"
        )
        return
    endpoint = endpoints[0]
    assert endpoint in backend_sections(), f"{ts.name} 调用的 {endpoint} 在后端没有对应 AI 路由"
    mod, secs = backend_sections()[endpoint]
    assert not _unregistered(union, secs), (
        f"{ts.name} 的联合类型含 {mod} 未登记的 section（按钮会 400）: {_unregistered(union, secs)}"
    )


# ─── 2. 直接 post 的字面量 ⊆ 后端集合 ────────────────────────────────────────


def _direct_posts() -> list[tuple[str, int, str, str]]:
    out = []
    for p in list(FE_SRC.rglob("*.vue")) + list(FE_SRC.rglob("*.ts")):
        posix = p.as_posix()
        if "__tests__" in posix or p.name.endswith((".spec.ts", ".test.ts")):
            continue
        src = _read(p)
        for m in _DIRECT_POST_RE.finditer(src):
            out.append((p.relative_to(FE_SRC).as_posix(), src[: m.start()].count("\n") + 1, m.group(1), m.group(2)))
    return out


def test_direct_post_sections_registered() -> None:
    posts = _direct_posts()
    assert len(posts) >= 50, f"直接 post 扫描面异常偏少: {len(posts)}"
    backend = backend_sections()
    bad = [
        f"{f}:{line} {ep} {sec}"
        for f, line, ep, sec in posts
        if ep not in backend or sec not in backend[ep][1]
    ]
    assert bad == [], "以下直接调用的 section 后端未登记（按钮会 400）:\n" + "\n".join(bad)


# ─── 3. H3：命中映射的 section 改走专属端点 ──────────────────────────────────


def test_h3_section_map_values_registered() -> None:
    src = _read(next(FE_SRC.rglob("useH3AiGenerate.ts")))
    m = re.search(r"H3_SECTION_MAP[^=]*=\s*\{([\s\S]*?)\n\}", src)
    assert m, "未解析出 H3_SECTION_MAP"
    values = set(re.findall(r":\s*'([^']+)'", m.group(1)))
    assert values, "H3_SECTION_MAP 为空"
    _, secs = backend_sections()["h3/ai-generate"]
    assert not _unregistered(values, secs), f"H3_SECTION_MAP 值未在后端登记: {_unregistered(values, secs)}"
