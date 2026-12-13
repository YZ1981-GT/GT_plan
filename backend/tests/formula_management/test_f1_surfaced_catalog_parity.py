"""F1 预付账款只读公式目录 ↔ 前端 F1 页面实际计算的一致性守卫（F 循环首个守卫）。

目录是给审计师看的「这张表怎么算」，写错比不写更糟：2026-12-12 实测 F1-2「期末余额」
仍写修复前的「期初审定 + 借 − 贷」，代码实为「期初未审 + 借 − 贷」（模板 O = E + M − N）。
照 D1 守卫的四条判据：

1. 函数在用：说明里的驼峰标识符必须在该表页面的 import 闭包里被引用（共享引擎里只有定义不算）。
2. 文字 = 代码：带算式的函数在 ``FORMULA_PIN`` 里钉片段，目录公式与函数实现（剥注释）都要含它。
3. 表全覆盖：F1 各 sheet 有条目、登记「无计算」或登记「待补目录」。
4. 「无计算」可证伪：其页面闭包不得引用 F1 共享计算模块的导出函数。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_f import CATALOG, F1_NO_COMPUTATION_SHEETS, F1_UNCATALOGUED_SHEETS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
OVERRIDES = REPO / "backend/app/data/wp_code_overrides.json"

F1_CATALOG = CATALOG["F1"]
ENGINE = COMPOSABLES / "useF1FormulaEngine.ts"
#: 只在这里「定义」的函数不算页面在用
SHARED = {ENGINE.resolve()}
HOST = "GtF1Prepayment.vue"

SHEET_TAB = {
    "F1A": "f1/F1TabProcedure.vue",
    "F1-1": "f1/F1TabAdjudication.vue",
    "F1-2": "f1/F1TabDetail.vue",
    "F1-3": "f1/F1TabAdjustment.vue",
    "F1-4": "f1/F1TabAnalysis.vue",
    "F1-5": "f1/F1TabLongTerm.vue",
    "F1-6": "f1/F1TabRelatedParty.vue",
    "F1-7": "f1/F1TabComprehensiveCheck.vue",
}

#: 目录条目说明里引用的函数 → [(目录公式必含片段, 代码必含片段, 代码所在符号（缺省=本函数）)]。
#: 代码片段取函数实现（剥注释），改了算式而目录没跟着改 ⇒ 红；规范化后比较。
FORMULA_PIN: dict[str, list[tuple[str, str, str | None]]] = {
    "calcPriorAudited": [("期初未审+账项调整+重分类调整", "returnunadjusted+adjustment+reclass", None)],
    # 页面调的是 calcEndBalance，算式在它包的 calcEndUnadjustedDebit 里（起算基数 = 期初未审，非期初审定）
    "calcEndBalance": [("期初未审+借方发生-贷方发生", "returnpriorUnadjusted+debit-credit", "calcEndUnadjustedDebit")],
    "calcEndUnadjusted": [("期末余额+被审计单位重分类调整", "returnendBalance+entityReclass", None)],
    "calcEndAudited": [("期末未审+期末账项调整+期末重分类调整", "returnendUnadjusted+endAje+endRje", None)],
    "calcAuditedAmount": [("未审数+AJE+RJE", "returnunadjusted+aje+rje", None)],
    "calcTemplateChangeRate": [
        ("期初=0且期末=0→0", "if(prior===0&&current===0)returnblank", None),
        ("期初=0且期末>0→1", "if(prior===0)returncurrent>0?1:'N/A'", None),
        ("期初=0且期末<0→N/A", "if(prior===0)returncurrent>0?1:'N/A'", None),
        ("÷期初审定", "return(current-prior)/prior", None),
    ],
    "calcRelatedPartyEndBalance": [("期初+借方-贷方", "returnprior+debit-credit", None)],
    "calcAnomalyRate": [("异常笔数÷已检查笔数×100%", "(anomalyCount/totalChecked)*100", None)],
}

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("×", "*"), ("＝", "="), ("→", "→")):
        text = text.replace(a, b)
    return text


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
    return any(pat.search(_read(f)) for f in _sheet_files(sheet) if f not in SHARED)


def _definition_block(symbol: str) -> str:
    """函数 / computed 的定义块：前置 JSDoc + 定义起 80 行。"""
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    for f in [*sorted(COMPOSABLES.glob("useF1*.ts")), COMPOSABLES / "templateChangeRate.ts"]:
        text = _read(f)
        m = pat.search(text)
        if not m:
            continue
        head = text.rfind("/**", 0, m.start())
        start = head if head != -1 and m.start() - head < 3000 else m.start()
        return "\n".join(text[start:].split("\n")[:80])
    raise AssertionError(f"前端找不到 {symbol} 的定义")


def _code_only(block: str) -> str:
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _entries():
    for sheet, entries in F1_CATALOG.items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_sheets_all_have_a_page():
    assert set(F1_CATALOG) <= set(SHEET_TAB), sorted(set(F1_CATALOG) - set(SHEET_TAB))


@pytest.mark.parametrize("sheet,name,formula,desc", list(_entries()))
def test_cited_symbols_are_used_by_that_sheet(sheet, name, formula, desc):
    symbols = _CAMEL_RE.findall(desc)
    missing = [s for s in symbols if not _used_in(sheet, s)]
    assert not missing, f"{sheet}「{name}」引用的 {missing} 不在该表页面代码里"


def test_pinned_fragments_match_code_and_catalog():
    problems = []
    for symbol, pins in FORMULA_PIN.items():
        cited = [(s, n, f) for s, n, f, d in _entries() if re.search(rf"\b{symbol}\b", d)]
        assert cited, f"FORMULA_PIN 的 {symbol} 没有目录条目引用（失效登记）"
        for cat_frag, code_frag, code_symbol in pins:
            owner = code_symbol or symbol
            if _norm(code_frag) not in _norm(_code_only(_definition_block(owner))):
                problems.append(f"[{symbol}] 代码 {owner} 的实现不含「{code_frag}」（算式变了，目录要跟着改）")
            for sheet, name, formula in cited:
                if _norm(cat_frag) not in _norm(formula):
                    problems.append(f"[{symbol}] 目录 {sheet}「{name}」不含「{cat_frag}」")
    assert not problems, "\n".join(problems)


def test_every_f1_sheet_has_entries_or_is_declared():
    overrides = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    sheets = {k for k in overrides if re.match(r"^F1-", k) or k == "F1A"}
    assert {"F1-1", "F1-2", "F1-7"} <= sheets, "wp_code_overrides 里应有 F1 各表（读取口径变了？）"
    uncovered = sheets - set(F1_CATALOG) - set(F1_NO_COMPUTATION_SHEETS) - set(F1_UNCATALOGUED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记：{sorted(uncovered)}"
    assert not set(F1_CATALOG) & set(F1_NO_COMPUTATION_SHEETS)
    # 「待补目录」登记必须真的还没补：补了就从登记里删，避免登记失效
    assert not set(F1_UNCATALOGUED_SHEETS) & set(F1_CATALOG)


@pytest.mark.parametrize("sheet", sorted(F1_NO_COMPUTATION_SHEETS))
def test_no_computation_claim_is_falsifiable(sheet):
    exported = set(re.findall(r"export\s+(?:function|const)\s+(\w+)", _read(ENGINE)))
    hits = sorted({
        sym for f in _closure(SHEET_TAB[sheet]) if f not in SHARED
        for sym in exported if re.search(rf"\b{sym}\b", _read(f))
    })
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"
