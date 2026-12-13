"""D2 只读公式目录 ↔ 前端 D2 页面实际计算的一致性守卫。

承接 D1（spec d1-formula-management-and-save-integrity-closure R1）的同一范式，逐科目推进到 D2。
目录是给审计师看的「这张表怎么算」，写错比不写更糟。2026-12-12 逐条现读前端实现后抓到并改正：
  - D2-7 三条全错：跨期判定引的 `determineCutoff`/`autoMarkCutoff` 属**截止测试**（D2TabCutoff）
    而不是 D2-7 抽凭；`autoMarkCutoff` 全仓不存在（幽灵函数）；「抽样进度 = 已抽 ÷ 目标样本量」
    这个指标页面上根本没有（真实指标是检查覆盖比例 / MUS 与随机推荐样本量 / 样本量偏离）。
四条判据：

1. 函数在用：说明里的驼峰标识符必须在该表页面（Tab + 其 import 闭包）里被引用；
   只在 D2 共享计算模块里「定义」而页面没引用的不算在用。
2. 算式钉住：``FORMULA_PIN`` 里每个函数按**文件 + 符号**精确定位（同名函数在 D2 里有多个，
   如 recalcRow / importFromDetail / totalRow 分属不同表），片段取函数**实现**（剔注释）；
   算式常数或分支改了而目录没跟着改 ⇒ 红。目录侧不钉具体文字 —— 同一函数被多张表引用、
   各表措辞本就不同，钉文字必然脆（这正是本轮重构掉的第一版缺陷）。
3. 表全覆盖：``D2TabIndex.vue`` 目录数组里每张表都有条目，或登记在 ``D2_NO_COMPUTATION_SHEETS``。
4. 「无计算」可证伪：其页面闭包不得引用 D2 共享计算模块的导出函数。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import CATALOG, D2_NO_COMPUTATION_SHEETS, D2_SHARED_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: D2 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD2FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "d2AdjudicationModel.ts",
    COMPOSABLES / "useSamplingAlgorithms.ts",
}

#: sheet → 页面组件（D2TabIndex 按 currentSheet 分发）
SHEET_TAB = {
    "D2A": "d2/D2TabProcedure.vue",
    "D2-1": "d2/D2TabAdjudication.vue",
    "D2-2": "d2/D2TabDetail.vue",
    "D2-3": "d2/D2TabBadDebt.vue",
    "D2-4": "d2/D2TabAdjustment.vue",
    "D2-5": "d2/D2TabAnalysis.vue",
    "D2-6": "d2/D2TabRelatedParty.vue",
    "D2-7": "d2/D2TabVoucherCheck.vue",
    "D2-8": "d2/D2TabPolicyCheck.vue",
    "D2-9": "d2/D2TabEcl.vue",
    "D2-10": "d2/D2TabEcl.vue",
    "D2-11": "d2/D2TabWriteoffCheck.vue",
    "D2-12": "d2/D2TabPledgeCheck.vue",
    "D2-13": "d2/D2TabBizModel.vue",
    "附注上市": "d2/D2TabDisclosure.vue",
    "附注国企": "d2/D2TabDisclosure.vue",
}
HOST = "GtD2AccountsReceivable.vue"

#: 跨表容器：宿主与 crossSheet 被**每张**表共用，把它们算进单表闭包会让「无计算」判据恒假
#: （D2-8 政策检查只用 useD2PolicyCheck，却因宿主 → useD2CrossSheet 被判「引用了共享计算」）。
#: 「函数在用」判据仍含它们（页面确实经宿主拿 crossSheet 的数据），只有「无计算」证伪用它排除。
CROSS_TABLE_CONTAINERS = {HOST, "composables/useD2CrossSheet.ts"}

#: 算式钉：(所在文件相对 workpaper/ 的路径, 符号, 代码必含片段…)。
#: 同名符号在 D2 有多份定义时**必须**写文件，否则定位到第一个命中会误判。
FORMULA_PIN: list[tuple[str, str, tuple[str, ...]]] = [
    # ── 共享引擎（useD2FormulaEngine）──
    ("composables/useD2FormulaEngine.ts", "getAuditedAmount", ("return unadjusted + aje + rje",)),
    ("composables/useD2FormulaEngine.ts", "getChangeRate", ("return calcTemplateChangeRate(prior, audited)",)),
    ("composables/useD2FormulaEngine.ts", "calculateProvision", ("return balance * lossRate",)),
    ("composables/useD2FormulaEngine.ts", "calculateDifference", ("return should - actual",)),
    ("composables/useD2FormulaEngine.ts", "calculateExpectedLossRate",
     ("migrationRates.reduce((acc, rate) => acc * rate, 1)",)),
    ("composables/useD2FormulaEngine.ts", "calculateTurnoverRate", ("return revenue / avgReceivable",)),
    ("composables/useD2FormulaEngine.ts", "calculateTurnoverDays", ("return 365 / turnoverRate",)),
    ("composables/useD2FormulaEngine.ts", "calculatePledgeRatio", ("return pledged / total",)),
    # ── D2-1 审定表 ──
    ("composables/useD2Adjudication.ts", "buildTotalRow",
     ("dataRows.reduce((s, r) => s + r.currentAudited, 0)",)),
    ("composables/useD2Adjudication.ts", "isChangeRateWarning", ("Math.abs(changeRate) > 0.3",)),
    ("composables/useD2Adjudication.ts", "trialBalanceDiff", ("Math.abs(diff) < 0.005",)),
    ("composables/useD2Adjudication.ts", "detailCrossValidation",
     ("r.currentUnadjusted + r.currentAje + r.currentRje",)),
    ("composables/useD2Adjudication.ts", "eclCrossValidation", ("bdTotal - eclTotal",)),
    # ── D2-2 明细表 ──
    ("composables/useD2Detail.ts", "recalcRow", (
        "parseNum(row.priorUnadjusted) + parseNum(row.debitOccurrence) - parseNum(row.creditOccurrence)",
        "row.endBalance + parseNum(row.reclassification)",
    )),
    ("composables/useD2Detail.ts", "matchRelatedParty", ("return '非关联方'",)),
    # ── D2-3 坏账准备 ──
    ("composables/useD2BadDebt.ts", "recalcRow", (
        "+ parseNum(row.currentProvision)",
        "- parseNum(row.currentReversal)",
        "- parseNum(row.currentWriteOff)",
        "- parseNum(row.currentOtherDecrease)",
    )),
    ("composables/useD2BadDebt.ts", "recalcFixedRow", ("rows.filter(r => r.isSubRow)",)),
    ("composables/useD2BadDebt.ts", "eclDifference", ("totalRow.value.currentAudited - eclTestTotal.value",)),
    # ── D2-4 调整分录汇总 ──
    ("composables/useD2Adjustment.ts", "isBalanced", ("Math.abs(balanceDiff.value) < BALANCE_TOLERANCE",)),
    ("composables/useD2Adjustment.ts", "debitTotal", ("entries.value.reduce((sum, e) => sum + parseNum(e.debitAmount), 0)",)),
    ("composables/useD2Adjustment.ts", "creditTotal", ("entries.value.reduce((sum, e) => sum + parseNum(e.creditAmount), 0)",)),
    # ── D2-5 分析程序 ──
    ("composables/useD2Analysis.ts", "buildTop5FromDetail", ("return top5 / total",)),
    ("composables/useD2Analysis.ts", "turnoverDaysWarning",
     ("Math.abs(change) > TURNOVER_DAYS_WARNING_THRESHOLD",)),
    # ── D2-6 关联方 ──
    ("composables/useD2RelatedParty.ts", "importFromDetail", ("rel !== '非关联方'",)),
    ("composables/useD2RelatedParty.ts", "totalRow", ("NUMERIC_SUM_FIELDS",)),
    # ── D2-7 抽凭 / 方法学 ──
    ("composables/useD2VoucherCheckEnhanced.ts", "classifyVoucherToZone",
     ("return voucherDate <= bsDate ? 'current' : 'post'",)),
    ("composables/useD2VcAuditSummary.ts", "computeAuditSummary", (
        "(abnormalCount / checkedCount) * 100",
        "(checkedAmount / occurrenceAmount) * 100",
    )),
    ("composables/useD2VcMethodology.ts", "computeMusSampleSize",
     ("const interval = tolerableMisstatement / reliabilityFactor_",)),
    ("composables/useD2VcMethodology.ts", "computeSampleSizeDeviation",
     ("return userSize < recommendedSize ? 'below' : 'ok'",)),
    # ── D2-9 / D2-10 ECL ──
    ("composables/useD2Ecl.ts", "d3BadDebtTotal", ("r.isFixed",)),
    ("composables/useD2Ecl.ts", "importFromDetail", ("=== '单项计提'",)),
    ("composables/useD2Ecl.ts", "recalcAllMigration", ("rates.reduce((a, b) => a + b, 0) / rates.length",)),
    ("composables/useD2Ecl.ts", "recalcDiscountRow", ("1 - totalPV / row.balance",)),
    ("composables/useD2Ecl.ts", "migrationChangeWarning", ("change > 0.5",)),
    # ── D2-11 转回核销 ──
    ("composables/useD2WriteoffCheck.ts", "reversalTotal",
     ("reversalRows.value.reduce((sum, r) => sum + r.amount, 0)",)),
    ("composables/useD2WriteoffCheck.ts", "writeoffTotal",
     ("writeoffRows.value.reduce((sum, r) => sum + r.amount, 0)",)),
    ("composables/useD2WriteoffCheck.ts", "reversalConsistencyWarning", ("Math.abs(diff) > 0.005",)),
    # ── D2-12 质押保理 ──
    ("composables/useD2PledgeCheck.ts", "pledgeRatioWarning", ("pledgeRatio.value > PLEDGE_RATIO_WARNING",)),
    ("composables/useD2PledgeCheck.ts", "determineDerecognition", (
        "if (riskTransferred) return '终止确认'",
        "if (!riskTransferred && !controlRetained) return '终止确认'",
    )),
    # ── D2-13 业务模式 ──
    ("composables/useD2BizModel.ts", "recommendedModel", (
        "if (answers['q4'] === 'N')",
        "if (answers['q1'] === 'Y' && answers['q2'] === 'N' && answers['q3'] === 'N')",
        "if (answers['q3'] === 'Y')",
    )),
    # ── 附注 ──
    ("composables/useD2CrossSheet.ts", "adjudicationForDisclosure", ("readD2AdjudicationTotals",)),
    ("composables/useD2CrossSheet.ts", "agingFromDetail", ("sumAgingBySegments(rows",)),
]

#: 2026-12-12 抓到的形态：目录写了全仓不存在的函数名。守卫钉住它不回来。
GHOST_FUNCTIONS = ("autoMarkCutoff",)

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


def _definition_block(rel_path: str, symbol: str) -> str:
    """指定文件里该函数 / computed 的定义块（剔注释，只留实现）。"""
    text = _read(WP / rel_path)
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    m = pat.search(text)
    assert m, f"{rel_path} 里找不到 {symbol} 的定义"
    head = text.rfind("/**", 0, m.start())
    start = head if head != -1 and m.start() - head < 3000 else m.start()
    block = "\n".join(text[start:].split("\n")[:80])
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _d2_catalog() -> dict[str, list]:
    return CATALOG["D2"]


def _entries():
    for sheet, entries in _d2_catalog().items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_is_what_formula_manager_serves():
    served = CYCLE_SHEET_FORMULAS["D2"]
    assert served == _d2_catalog() or all(served.get(k) == v for k, v in _d2_catalog().items())


@pytest.mark.parametrize("sheet,name,formula,desc", list(_entries()))
def test_cited_symbols_are_used_by_that_sheet(sheet, name, formula, desc):
    symbols = _CAMEL_RE.findall(desc)
    missing = [s for s in symbols if not _used_in(sheet, s)]
    assert not missing, f"{sheet}「{name}」引用的 {missing} 不在该表页面代码里"


def test_pinned_formulas_still_match_code():
    """算式改了而目录没跟着改 ⇒ 红（逐条报出是哪个文件哪个函数的哪个片段丢了）。"""
    problems = []
    for rel_path, symbol, frags in FORMULA_PIN:
        block = _definition_block(rel_path, symbol)
        for frag in frags:
            if frag not in block:
                problems.append(f"{rel_path}::{symbol} 的实现不含「{frag}」（算式变了，目录要跟着改）")
    assert not problems, "\n".join(problems)


def test_every_pinned_symbol_is_cited_by_some_catalog_entry():
    """钉住的符号必须真被目录条目引用，否则是失效登记（钉了个没人看的函数）。"""
    cited_desc = " ".join(desc for _s, _n, _f, desc in _entries())
    stale = [f"{rel}::{sym}" for rel, sym, _frags in FORMULA_PIN
             if not re.search(rf"\b{re.escape(sym)}\b", cited_desc)]
    assert not stale, f"这些钉住的符号没有被任何目录条目引用（失效登记）：{stale}"


def test_every_sheet_has_entries_or_is_declared_without_computation():
    index_vue = _read(WP / "d2/D2TabIndex.vue")
    block = index_vue[index_vue.index("const indexRows"):index_vue.index("function hasJsonRows")]
    sheets = set(re.findall(r"code:\s*'([^']+)'", block))
    assert len(sheets) == 16, sheets
    assert all(target in _d2_catalog() for target in D2_SHARED_SHEETS.values())
    uncovered = sheets - set(_d2_catalog()) - set(D2_NO_COMPUTATION_SHEETS) - set(D2_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not set(_d2_catalog()) & set(D2_NO_COMPUTATION_SHEETS)
    assert set(SHEET_TAB) == sheets


@pytest.mark.parametrize("sheet", sorted(D2_NO_COMPUTATION_SHEETS))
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


def test_ghost_functions_are_not_cited_anywhere_in_d2_catalog():
    for sheet, name, formula, desc in _entries():
        for g in GHOST_FUNCTIONS:
            assert g not in desc and g not in formula, f"{sheet}「{name}」引用了不存在的 {g}"