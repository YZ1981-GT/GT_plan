# -*- coding: utf-8 -*-
"""D5 应收款项融资公式目录 parity 守卫（承接 D1/D2/D3 同范式）。

四条判据（与 D3 版同构）：
1. **函数在用**：说明里的驼峰标识符必须在该表页面闭包里被引用。
2. **算式钉住**：``FORMULA_PIN`` 按文件+符号精确定位，片段取实现（剔注释）。
3. **表全覆盖**：``D5_INDEX_ROWS`` 里每张表都有条目或登记在 ``D5_NO_COMPUTATION_SHEETS``。
4. **「无计算」可证伪**：页面闭包不引用共享计算模块的导出函数。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import CATALOG, D5_NO_COMPUTATION_SHEETS, D5_SHARED_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"

SHARED = {
    WP / "composables/useD5FormulaEngine.ts",
}

SHEET_TAB = {
    "D5A":   "d5/D5TabProcedure.vue",
    "D5-1":  "d5/D5TabAdjudication.vue",
    "D5-2":  "d5/D5TabVoucherCheck.vue",
    "D5-3":  "d5/D5TabAdjustment.vue",
    "D5-4":  "d5/D5TabFairValue.vue",
    "附注上市": "d5/D5TabDisclosure.vue",
    "附注国企": "d5/D5TabDisclosure.vue",
}
HOST = "GtD5ReceivablesFinancing.vue"

CROSS_TABLE_CONTAINERS = {HOST, "composables/useD5CrossSheet.ts"}

FORMULA_PIN: list[tuple[str, str, tuple[str, ...]]] = [
    ("composables/useD5FormulaEngine.ts", "calcAuditedAmount", ("return unadjusted + aje + rje",)),
    ("composables/useD5FormulaEngine.ts", "calcEndBalance", ("return priorAudited + increase - decrease",)),
    ("composables/useD5FormulaEngine.ts", "calcEndUnadjusted", ("return endBalance + entityReclass",)),
    ("composables/useD5FormulaEngine.ts", "calcEndAudited", ("return endUnadjusted + aje + rje",)),
    ("composables/useD5FormulaEngine.ts", "calcDiscountInterest", ("/ 365",)),
    ("composables/useD5FormulaEngine.ts", "calcFairValue", ("return faceValue - discountInterest",)),
    ("composables/useD5FormulaEngine.ts", "calcRemainingDays", ("new Date(measurementDate)",)),
    ("composables/useD5FormulaEngine.ts", "calcImpairmentEnd", ("return priorEnd + provision - reversal - writeOff",)),
]

REMOVED_SYMBOLS: tuple[str, ...] = ()

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")


_IMPORT_STMT_RE = re.compile(r"""\bimport\s+(?:type\s+)?(?:\{[^}]*\}|[\w$]+|\*\s+as\s+\w+)(?:\s*,\s*\{[^}]*\})?"""
                             r"""\s*from\s*['"][^'"]+['"]""", re.S)


def _uses_only(text: str) -> str:
    """找「用处」时剔注释与 import 语句：只 import 不调用、或只在注释里提到，都不算在用
    （2026-12-13 E1 守卫变异实测：页面改成内联算式后 import 行还留着函数名，不剔就假绿；
    剔掉后 D5 / D6 / D7 抓出 5 条引用已删 adjustmentTotals / 错用 calcChangeRate 的条目）。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?<![:'\"])//[^\n]*", "", text)
    return _IMPORT_STMT_RE.sub("", text)


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _resolve(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def _closure(entry: str, depth: int = 2) -> frozenset[Path]:
    start = (WP / entry).resolve()
    seen = {start}
    frontier = [start]
    for _ in range(depth):
        nxt = []
        for f in frontier:
            for spec in _IMPORT_RE.findall(_read(f)):
                hit = _resolve(f, spec)
                if hit and hit not in seen and hit.suffix in (".ts", ".vue"):
                    seen.add(hit)
                    nxt.append(hit)
        frontier = nxt
    return frozenset(seen)


def _sheet_files(sheet: str) -> frozenset[Path]:
    return _closure(SHEET_TAB[sheet]) | _closure(HOST, 1)


def _used_in(sheet: str, symbol: str) -> bool:
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    shared = {s.resolve() for s in SHARED}
    return any(pat.search(_uses_only(_read(f))) for f in _sheet_files(sheet) if f not in shared)


def _definition_block(rel_path: Path | str, symbol: str) -> str:
    text = _read(WP / str(rel_path))
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    m = pat.search(text)
    assert m, f"{rel_path} 里找不到 {symbol} 的定义"
    head = text.rfind("/**", 0, m.start())
    start = head if head != -1 and m.start() - head < 3000 else m.start()
    block = "\n".join(text[start:].split("\n")[:80])
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _d5_catalog() -> dict[str, list]:
    return CATALOG["D5"]


def _entries():
    for sheet, entries in _d5_catalog().items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_is_what_formula_manager_serves():
    served = CYCLE_SHEET_FORMULAS["D5"]
    assert served == _d5_catalog() or all(served.get(k) == v for k, v in _d5_catalog().items())


@pytest.mark.parametrize("sheet,name,formula,desc", list(_entries()))
def test_cited_symbols_are_used_by_that_sheet(sheet, name, formula, desc):
    symbols = _CAMEL_RE.findall(desc)
    missing = [s for s in symbols if not _used_in(sheet, s)]
    assert not missing, f"{sheet}「{name}」引用的 {missing} 不在该表页面代码里"


def test_pinned_formulas_still_match_code():
    problems = []
    for rel_path, symbol, frags in FORMULA_PIN:
        block = _definition_block(rel_path, symbol)
        for frag in frags:
            if frag not in block:
                problems.append(f"{rel_path}::{symbol} 的实现不含「{frag}」")
    assert not problems, "\n".join(problems)


def test_every_pinned_symbol_is_cited_by_some_catalog_entry():
    cited = " ".join(f"{d} {f}" for _s, _n, f, d in _entries())
    stale = [f"{rel}::{sym}" for rel, sym, _frags in FORMULA_PIN
             if not re.search(rf"\b{re.escape(sym)}\b", cited)]
    assert not stale, f"这些钉住的符号没有被任何目录条目引用：{stale}"


def _index_sheets() -> set[str]:
    """从 D5_INDEX_ROWS 提取 sheet code 集合（去 D5- 前缀的附注别名映射到 CATALOG 键）。"""
    text = _read(WP / "composables/d5SheetLabels.ts")
    block = text[text.index("D5_INDEX_ROWS"):text.index("D5_PROC_INDEX_SHEET_MAP")]
    raw = set(re.findall(r"code:\s*'([^']+)'", block))
    # D5_INDEX_ROWS 中附注带前缀 D5-附注上市 → CATALOG 键为 附注上市
    mapped = set()
    for c in raw:
        if c.startswith("D5-附注"):
            mapped.add(c.replace("D5-", ""))
        elif c == "D5" or c == "D5-目录":
            continue  # 底稿目录不是 Tab
        else:
            mapped.add(c)
    return mapped


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _index_sheets()
    assert all(target in _d5_catalog() for target in D5_SHARED_SHEETS.values())
    uncovered = sheets - set(_d5_catalog()) - set(D5_NO_COMPUTATION_SHEETS) - set(D5_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not set(_d5_catalog()) & set(D5_NO_COMPUTATION_SHEETS)


@pytest.mark.parametrize("sheet", sorted(D5_NO_COMPUTATION_SHEETS))
def test_no_computation_claim_is_falsifiable(sheet):
    if sheet not in SHEET_TAB:
        pytest.skip(f"{sheet} 无对应 Tab 组件（目录/模板页）")
    exported = set()
    for f in SHARED:
        exported |= set(re.findall(r"export\s+(?:function|const)\s+(\w+)", _read(f)))
    shared = {s.resolve() for s in SHARED}
    containers = {c.resolve() for c in (_resolve(WP, c) for c in CROSS_TABLE_CONTAINERS) if c}
    hits = sorted({
        sym for f in _closure(SHEET_TAB[sheet])
        if f not in shared and f not in containers
        for sym in exported if re.search(rf"\b{sym}\b", _read(f))
    })
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"


@pytest.mark.parametrize("ghost", REMOVED_SYMBOLS if REMOVED_SYMBOLS else ["__placeholder__"])
def test_removed_symbols_are_not_cited_again(ghost):
    if ghost == "__placeholder__":
        pytest.skip("D5 当前无已删除符号")
    for sheet, name, formula, desc in _entries():
        assert ghost not in desc and ghost not in formula, (
            f"{sheet}「{name}」引用了已删除的 {ghost}")


def test_discount_interest_divides_by_365():
    """D5-4 贴现利息必须除以 365（非 360），防口径回漂。"""
    entry = next(e for e in _d5_catalog()["D5-4"] if "贴现利息" in e[0])
    assert "365" in entry[1], f"目录 D5-4 贴现利息公式文案缺 365：{entry[1]}"
    block = _definition_block("composables/useD5FormulaEngine.ts", "calcDiscountInterest")
    assert "/ 365" in block, "calcDiscountInterest 实现不含 / 365（贴现口径变了）"
