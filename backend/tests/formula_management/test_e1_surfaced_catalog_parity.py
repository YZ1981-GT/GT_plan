# -*- coding: utf-8 -*-
"""E1 货币资金只读公式目录（``wp_surfaced_e1.E1_SHEET_FORMULAS``（2026-12-15 前在 ``wp_formula._E1_SHEET_FORMULAS``））↔ 前端 E1 页面实际计算的一致性守卫。

E1 目录此前没有任何守卫（D1~D7 都有），D2-7「三条全错」、D3-3-1「幽灵条目」已两次实证：
无守卫的目录必然漂移。判据与 D1 守卫同构（2026-12-13）：

1. 函数在用：说明里括号引用的驼峰标识符必须出现在该表页面的 import 闭包里
   （只在共享引擎 ``useE1FormulaEngine.ts`` 里有定义不算在用）；
2. 文字 = 代码：带算式 / 常数的条目在 ``PINS`` 里钉片段——目录文字含 A、页面代码（剔注释）含 B；
3. 表覆盖：目录的每张表都映射到真实存在的页面组件（防幽灵表）；
4. 钉住的条目必须还在目录里（防失效登记）。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_e1 import E1_SHEET_FORMULAS as _E1_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
ENGINE = (WP / "composables/useE1FormulaEngine.ts").resolve()

#: sheet → 页面组件（取自宿主 GtE1MonetaryFund.vue 的分发）
SHEET_TAB = {
    "E1-2": "e1/E1TabCashDetail.vue",
    "E1-3": "e1/E1TabBankDetail.vue",
    "E1-4": "e1/E1TabDigitalCurrency.vue",
    "E1-5": "e1/E1TabAdjustment.vue",
    "E1-6": "e1/E1TabReconciliation.vue",
    "E1-7": "e1/E1TabCashCount.vue",
    "E1-8": "e1/E1TabCashCount.vue",
    "E1-9": "e1/E1TabCertificateCount.vue",
    "E1-10": "e1/E1TabAccountList.vue",
    "E1-14": "e1/E1TabAnalysis.vue",
    "E1-15": "e1/E1TabInterestAnalysis.vue",
    "E1-20": "e1/E1TabAccruedInterest.vue",
    "E1-21": "e1/E1TabCutoffTest.vue",
    "E1-22": "e1/E1TabCutoffTest.vue",
    "E1-23": "e1/E1TabLargeCheck.vue",
}

#: (表, 条目名, 目录「公式 + 说明」必含片段, 代码文件, 代码（剔注释、去空白）必含片段)
PINS: list[tuple[str, str, str, str, str]] = [
    ("E1-2", "期末余额（原币）", "期初余额+本期增加-本期减少",
     "composables/useE1FormulaEngine.ts", "returnopening+increase-decrease"),
    ("E1-2", "期末审定数（人民币）", "期末折算人民币+审计调整（原币）×期末汇率",
     "composables/useE1CashDetail.ts", "constauditedRmb=endingRmb+calcFxConvert(row.adjustment,row.fxRate)"),
    ("E1-5", "借贷平衡校验", "容差0.001",
     "composables/useE1FormulaEngine.ts", "Math.abs(totalDebit-totalCredit)<0.001"),
    ("E1-6", "调节后企业余额", "账面余额+银行已收企业未收-银行已付企业未付",
     "composables/useE1Reconciliation.ts", "parseNum(row.bookBalance)+companyReceived-companyPaid"),
    ("E1-6", "调节后银行余额", "对账单余额+企业已收银行未收-企业已付银行未付",
     "composables/useE1Reconciliation.ts", "parseNum(row.statementBalance)+bankReceived-bankPaid"),
    ("E1-6", "调节差异", "容差0.005", "composables/useE1Reconciliation.ts", "constTOLERANCE=0.005"),
    ("E1-15", "计算利息（按月）", "/12", "composables/useE1InterestCalc.ts", "balance*account.annualRate/12"),
    ("E1-21", "跨期判定", "凭证日期>资产负债表日", "composables/useE1CutoffTest.ts",
     "returnd.getTime()>bs.getTime()"),
    ("E1-7", "盘点差异", "报表日账面余额+累计收入-累计支出", "composables/useE1CashCount.ts",
     "summary.reportDateBookBalance+summary.cumulativeIncome-summary.cumulativeExpense"),
    ("E1-7", "盘点差异", "实盘数-应存数", "composables/useE1CashCount.ts", "calcCountDiff(actual,expectedCountAmount)"),
]

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("＝", "=")):
        text = text.replace(a, b)
    return text


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _code_only(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"(?<![:'\"])//[^\n]*", "", text)


_IMPORT_STMT_RE = re.compile(r"""\bimport\s+(?:type\s+)?(?:\{[^}]*\}|[\w$]+|\*\s+as\s+\w+)(?:\s*,\s*\{[^}]*\})?"""
                             r"""\s*from\s*['"][^'"]+['"]""", re.S)


def _uses_only(text: str) -> str:
    """剔注释 + 剔 import 语句：只 import 不调用不算「在用」（变异实测：页面改成内联算式后，
    import 行里还留着函数名，不剔就假绿）。"""
    return _IMPORT_STMT_RE.sub("", _code_only(text))


def _resolve(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def _closure(entry: str, depth: int = 2) -> frozenset[Path]:
    start = (WP / entry).resolve()
    seen, frontier = {start}, [start]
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


def _entries():
    for sheet, rows in _E1_SHEET_FORMULAS.items():
        for name, formula, _cat, desc, _src in rows:
            yield sheet, name, formula, desc


def test_every_catalog_sheet_maps_to_a_real_page():
    ghost = sorted(set(_E1_SHEET_FORMULAS) - set(SHEET_TAB))
    assert not ghost, f"目录里这些表在 E1 宿主里没有页面（幽灵表）：{ghost}"
    for sheet, tab in SHEET_TAB.items():
        assert (WP / tab).is_file(), f"{sheet} 映射的页面 {tab} 不存在"


@pytest.mark.parametrize("sheet,name,formula,desc", list(_entries()))
def test_cited_symbols_are_used_by_that_sheet(sheet, name, formula, desc):
    assert sheet in SHEET_TAB, f"目录表 {sheet} 没有页面映射（幽灵表）"
    pats = _CAMEL_RE.findall(desc)
    files = [f for f in _closure(SHEET_TAB[sheet]) if f != ENGINE]
    missing = [s for s in pats if not any(re.search(rf"\b{re.escape(s)}\b", _uses_only(_read(f))) for f in files)]
    assert not missing, f"{sheet}「{name}」说明引用的 {missing} 不在该表页面代码里（目录与页面脱节）"


@pytest.mark.parametrize("sheet,name,cat_frag,code_file,code_frag", PINS)
def test_pinned_formula_matches_page_code(sheet, name, cat_frag, code_file, code_frag):
    hits = [(f, d) for s, n, f, d in _entries() if s == sheet and n == name]
    assert hits, f"PINS 钉的 {sheet}「{name}」已不在目录里（失效登记）"
    formula, desc = hits[0]
    assert _norm(cat_frag) in _norm(formula + desc), f"目录 {sheet}「{name}」不含「{cat_frag}」"
    code = _norm(_code_only(_read(WP / code_file)))
    assert _norm(code_frag) in code, f"{code_file} 的实现不含「{code_frag}」（算式变了，目录要跟着改）"
    tab_files = _closure(SHEET_TAB[sheet])
    assert (WP / code_file).resolve() in tab_files, f"{code_file} 不在 {sheet} 页面的 import 闭包里"
