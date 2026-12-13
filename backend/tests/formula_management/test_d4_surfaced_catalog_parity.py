# -*- coding: utf-8 -*-
"""D4 营业收入公式目录 parity 守卫（承接 D1/D2/D3 同范式）。

D4 是 D 循环中子表最多的（36+ 张），CATALOG 覆盖 22 张，其余登记为 NO_COMPUTATION。
D4 没有 D4_INDEX_ROWS（只有 D4_SHEET_LABEL_MAP），sheet 枚举取 SHEET_TAB.keys()。

四条判据：函数在用 / 算式钉住 / 表全覆盖 / 无计算可证伪。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import CATALOG, D4_NO_COMPUTATION_SHEETS, D4_SHARED_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"

SHARED = {
    WP / "composables/useD4FormulaEngine.ts",
}

SHEET_TAB = {
    "D4A":   "d4/core/D4TabProcedure.vue",
    "D4-1":  "d4/core/D4TabAdjudication.vue",
    "D4-2":  "d4/core/D4TabRevenueDetail.vue",
    "D4-3":  "d4/core/D4TabOtherRevenue.vue",
    "D4-4":  "d4/core/D4TabAdjustment.vue",
    "D4-5":  "d4/policy/D4TabPolicyCheck.vue",
    "D4-6":  "d4/analysis/D4TabIndicator.vue",
    "D4-7":  "d4/analysis/D4TabMarginMonthly.vue",
    "D4-8":  "d4/analysis/D4TabProductMargin.vue",
    "D4-9":  "d4/analysis/D4TabCustomerStructure.vue",
    "D4-10": "d4/analysis/D4TabCustomerPrice.vue",
    "D4-11": "d4/analysis/D4TabProductPrice.vue",
    "D4-12": "d4/inspection/D4TabContract.vue",
    "D4-13": "d4/inspection/D4TabErpCheck.vue",
    "D4-14": "d4/inspection/D4TabVoucherCheck.vue",
    "D4-15": "d4/inspection/D4TabCompleteness.vue",
    "D4-16": "d4/inspection/D4TabExport.vue",
    "D4-17": "d4/inspection/D4TabCutoffForward.vue",
    "D4-18": "d4/inspection/D4TabCutoffBackward.vue",
    "D4-19": "d4/inspection/D4TabDiscount.vue",
    "D4-20": "d4/inspection/D4TabReturn.vue",
    "D4-21": "d4/related/D4TabRelatedPrice.vue",
    "D4-22A": "d4/ipo/D4TabIpoProcedure.vue",
    "D4-22": "d4/ipo/D4TabIpoIndicator.vue",
    "D4-23": "d4/ipo/D4TabInvoiceCompare.vue",
    "D4-24": "d4/ipo/D4TabThirdParty.vue",
    "D4-25": "d4/ipo/D4TabDealer.vue",
    "D4-26": "d4/ipo/D4TabOverseas.vue",
    "D4-27": "d4/ipo/D4TabUndisclosedRp.vue",
    "D4-28": "d4/ipo/D4TabCustomerChecklist.vue",
    "D4-29": "d4/ipo/D4TabCustomerDetail.vue",
    "D4-30": "d4/ipo/D4TabInterviewSummary.vue",
    "D4-31": "d4/ipo/D4TabInterviewDetail.vue",
    "D4-31T": "d4/ipo/D4TabInterviewTemplate.vue",
    "D4-32": "d4/ipo/D4TabFundFlow.vue",
    "D4-33": "d4/other/D4TabOtherMargin.vue",
    "D4-34": "d4/other/D4TabOtherContract.vue",
    "D4-35": "d4/other/D4TabOtherCheck.vue",
    "D4-36": "d4/other/D4TabOtherCutoff.vue",
    "附注上市": "d4/core/D4TabDisclosureListed.vue",
    "附注国企": "d4/core/D4TabDisclosureSoe.vue",
}
HOST = "GtD4OperatingRevenue.vue"

CROSS_TABLE_CONTAINERS = {HOST, "composables/useD4CrossSheet.ts"}

FORMULA_PIN: list[tuple[str, str, tuple[str, ...]]] = [
    ("composables/useD4FormulaEngine.ts", "calcAuditedAmount", ("return unadjusted + aje + rje",)),
    ("composables/useD4FormulaEngine.ts", "calcMonthlyTotal", ("months.reduce((sum, v) => sum + v, 0)",)),
    ("composables/useD4FormulaEngine.ts", "calcAuditedWithAdj", ("return unadjustedTotal + adjustment",)),
    ("composables/useD4FormulaEngine.ts", "calcGrossMarginRate", ("return (revenue - cost) / revenue",)),
    ("composables/useD4FormulaEngine.ts", "calcProportion", ("return (item / total) * 100",)),
    ("composables/useD4FormulaEngine.ts", "calcPriceDiffRate", (
        "return ((relatedPrice - nonRelatedPrice) / nonRelatedPrice) * 100",)),
    ("composables/useD4FormulaEngine.ts", "calcAnomalyRate", ("return (anomalyCount / totalChecked) * 100",)),
    ("composables/useD4FormulaEngine.ts", "calcCoverageRate", ("return (checkedAmount / revenueTotal) * 100",)),
    ("composables/useD4FormulaEngine.ts", "calcDiscountRate", ("return discountAmount / revenueAmount",)),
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


def _d4_catalog() -> dict[str, list]:
    return CATALOG["D4"]


def _entries():
    for sheet, entries in _d4_catalog().items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_is_what_formula_manager_serves():
    served = CYCLE_SHEET_FORMULAS["D4"]
    assert served == _d4_catalog() or all(served.get(k) == v for k, v in _d4_catalog().items())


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


def _all_sheets() -> set[str]:
    """D4 没有 INDEX_ROWS，从 SHEET_TAB keys 获取全量 sheet（去掉目录）。"""
    return set(SHEET_TAB.keys())


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _all_sheets()
    assert all(target in _d4_catalog() for target in D4_SHARED_SHEETS.values())
    uncovered = sheets - set(_d4_catalog()) - set(D4_NO_COMPUTATION_SHEETS) - set(D4_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not set(_d4_catalog()) & set(D4_NO_COMPUTATION_SHEETS)


@pytest.mark.parametrize("sheet", sorted(s for s in D4_NO_COMPUTATION_SHEETS if s in SHEET_TAB))
def test_no_computation_claim_is_falsifiable(sheet):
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
