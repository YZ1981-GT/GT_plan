"""D1 只读公式目录 ↔ 前端 D1 页面实际计算的一致性守卫。

spec: d1-formula-management-and-save-integrity-closure R1.4

目录是给审计师看的「这张表怎么算」，写错比不写更糟（2026-12-09 实测 6 条与代码不符，
其中业务模式判定显示的正是已修掉的反向逻辑）。四条判据：

1. 函数在用：说明里的驼峰标识符必须在该表页面的 import 闭包里被引用（D1 共享计算模块里只有定义不算）。
2. 文字 = 代码：带算法常数 / 分支的函数在 ``FORMULA_PIN`` 里钉片段，目录公式与函数定义块（JSDoc + 函数体）都要含它。
3. 表全覆盖：``D1_SHEET_LABEL_MAP`` 每张表都有条目或登记「无计算」。
4. 「无计算」可证伪：其页面闭包不得引用 D1 共享计算模块的导出函数。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d1 import D1_CATALOG, D1_NO_COMPUTATION_SHEETS, D1_SHARED_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: D1 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD1FormulaEngine.ts",
    COMPOSABLES / "d1InspectionFormulas.ts",
    COMPOSABLES / "d1AdjudicationModel.ts",
    COMPOSABLES / "d1SharedFormulas.ts",
    COMPOSABLES / "templateChangeRate.ts",
}

#: sheet → 页面组件；宿主（全局勾稽告警）在每张表都挂着
SHEET_TAB = {
    "D1A": "d1/D1TabProcedure.vue",
    "D1-1": "d1/D1TabAdjudication.vue",
    "D1-2": "d1/D1TabDetailCategory.vue",
    "D1-3": "d1/D1TabDetailCustomer.vue",
    "D1-4": "d1/D1TabBadDebt.vue",
    "D1-5": "d1/D1TabAdjustment.vue",
    "D1-6": "d1/D1TabBusinessMode.vue",
    "D1-7": "d1/D1TabMemoReconciliation.vue",
    "D1-8": "d1/D1TabEndorsementDetail.vue",
    "D1-9": "d1/D1TabInterestCheck.vue",
    "D1-10": "d1/D1TabInventoryCount.vue",
    "D1-11": "d1/D1TabRelatedPartyCheck.vue",
    "D1-12": "d1/D1TabPledgeCheck.vue",
    "D1-13": "d1/D1TabVoucherCheck.vue",
    "D1-14": "d1/D1TabPolicyCheck.vue",
    "D1-15": "d1/D1TabEclCalc.vue",
    "D1-16": "d1/D1TabWriteoffCheck.vue",
    "附注上市": "d1/D1TabDisclosure.vue",
    "附注国企": "d1/D1TabDisclosure.vue",
}
HOST = "GtD1NotesReceivable.vue"

#: 目录条目说明里引用的函数 → [(目录公式必含片段, 代码必含片段, 代码所在符号（缺省=本函数）)]。
#: 代码片段取函数**实现**（不是注释），改了算式而目录没跟着改 ⇒ 红；规范化后比较（去空白、÷→/、−→-）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | None]]] = {
    "calcDiscountInterest": [("÷365", "days)/365", None)],
    "calcDiscountDays": [("贴现日晚于到期日→负数", "return(maturity-discount)/86400000", None)],
    "calcMemoOpeningBalance": [("YEAR(收到票据日期)<YEAR(截止日期)", "memoYear(receivedDate)<memoYear(cutoffDate)?amount:0", None)],
    "determineBusinessMode": [
        ("Q1=是∧Q2=否→收取合同现金流量和出售", "if(q1==='Y'&&q2==='N')returnD1_MODE_COLLECT_AND_SELL", None),
        ("Q1=是∧Q2=是→其他业务模式", "if(q1==='Y'&&q2==='Y')returnD1_MODE_OTHER", None),
        ("Q3=是∧Q4≠是→收取合同现金流量和出售", "if(q3==='Y'&&q4!=='Y')returnD1_MODE_COLLECT_AND_SELL", None),
    ],
    "suggestCreditRating": [("其余→A", "return'A'", None)],
    "calcBadDebtEndBalance": [("期初未审+本期计提+其他增加-本期转回-本期核销-其他减少（含收回）",
                               "priorUnadjusted+provision-recovery-reversal-writeOff+other", None)],
    "calcDisclosureBadDebtEnd": [("收回或转回-核销-转销-其他变动", "prior+provision-reversal-writeOff-transfer-other", None)],
    "calcCurrentUnadjusted": [("期初未审+本期增加-本期减少", "priorUnadjusted+increase-decrease", None)],
    "calcUnexpiredEndorsedDiscounted": [
        ("IF(到期日<截止日期,0,", "if(maturity<cutoff)return0", None),
        ("IF(流转日期<到期日,本期背书+本期贴现,0)", "transfer<maturity?endorsed+discounted:0", None),
    ],
    "calcChangeRate": [
        ("期初=0且审定>0→1", "if(prior===0)returncurrent>0?1:'N/A'", "calcTemplateChangeRate"),
        ("其他→变动额/期初审定数", "return(current-prior)/prior", "calcTemplateChangeRate"),
    ],
    "isPledgeWarning": [(">0.5", "pledgeRatio.value>0.5", None)],
    "calculateDifference": [("应计提-期末坏账准备账面余额", "returnshouldProvision-actualProvision", None)],
    "calculateShouldProvision": [("余额×损失率", "returnbalance*lossRate", None)],
    "eclDifference": [("ECL应计提合计-本表小计期末审定数", "eclTestTotal.value-subtotalRow.value.currentAudited", None)],
    "isBalanced": [("<0.005", "Math.abs(balanceDiff.value)<BALANCE_TOLERANCE", None)],
    "pullFromD1_4": [("+账项调整+重分类", "calcAuditedAmount(currentUnadjusted,parseNum(r.currentAje),parseNum(r.currentRje))",
                      "parseD1_4Rows")],
    "d1_4ProvisionCheck": [("④期末坏账准备账面余额合计-D1-4期末审定合计", "diff:d1_15-d1_4", None)],
}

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


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("＝", "="), ("（", "（")):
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
    return any(pat.search(_uses_only(_read(f))) for f in _sheet_files(sheet) if f not in {s.resolve() for s in SHARED})


def _definition_block(symbol: str) -> str:
    """函数 / computed 的定义块：前置 JSDoc + 定义起 60 行。"""
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    d1_files = sorted(COMPOSABLES.glob("useD1*.ts")) + sorted(COMPOSABLES.glob("d1*.ts")) + [
        COMPOSABLES / "gCycleSourceEcl.ts", COMPOSABLES / "templateChangeRate.ts"] + sorted((WP / "d1").glob("*.vue"))
    for f in d1_files:
        text = _read(f)
        m = pat.search(text)
        if not m:
            continue
        head = text.rfind("/**", 0, m.start())
        start = head if head != -1 and m.start() - head < 3000 else m.start()
        lines = text[start:].split("\n")
        return "\n".join(lines[:80])
    raise AssertionError(f"前端找不到 {symbol} 的定义")


def _code_only(block: str) -> str:
    """去掉注释（`/** */`、`//`），只留实现 —— 片段必须出现在代码里，写在注释里不算。"""
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _entries():
    for sheet, entries in D1_CATALOG.items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_is_what_formula_manager_serves():
    assert CYCLE_SHEET_FORMULAS["D1"] is D1_CATALOG or CYCLE_SHEET_FORMULAS["D1"] == D1_CATALOG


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


def test_every_sheet_has_entries_or_is_declared_without_computation():
    label_map = _read(COMPOSABLES / "d1SheetLabels.ts")
    block = label_map[label_map.index("D1_SHEET_LABEL_MAP"):label_map.index("D1_INDEX_ROWS")]
    sheets = set(re.findall(r"^\s*'?([^':\s]+)'?\s*:", block, re.M)) - {"D1_SHEET_LABEL_MAP"}
    assert len(sheets) == 19, sheets
    assert all(target in D1_CATALOG for target in D1_SHARED_SHEETS.values())
    uncovered = sheets - set(D1_CATALOG) - set(D1_NO_COMPUTATION_SHEETS) - set(D1_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not set(D1_CATALOG) & set(D1_NO_COMPUTATION_SHEETS)
    assert set(SHEET_TAB) == sheets


@pytest.mark.parametrize("sheet", sorted(D1_NO_COMPUTATION_SHEETS))
def test_no_computation_claim_is_falsifiable(sheet):
    exported = set()
    for f in SHARED:
        exported |= set(re.findall(r"export\s+(?:function|const)\s+(\w+)", _read(f)))
    shared = {s.resolve() for s in SHARED}
    hits = sorted({
        sym for f in _closure(SHEET_TAB[sheet]) if f not in shared
        for sym in exported if re.search(rf"\b{sym}\b", _read(f))
    })
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"
