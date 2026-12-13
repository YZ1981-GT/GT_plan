# -*- coding: utf-8 -*-
"""D3 预收账款公式目录 parity 守卫（承接 D1/D2 同范式，2026-12-12 D3 巡检验证后补）。

背景：D3 巡检（tmp_d3_verify/REPORT.md）抓到三类与 D2-7 同型的缺陷，本守卫钉住它们不回来：
  - **幽灵条目**：D3-3「AJE/RJE 汇总回写审定表」引用 `adjustmentTotals`，而该 computed 早已从
    `useD3CrossSheet` 删除（零消费方 + 贷方科目取借方当增加，语义错误）；真实链路是后端
    `formula_hub/d3_adjustment_bringin` 把已审批调整带入 D3-2 客户行。目录写错比不写更糟。
  - **覆盖缺口**：D3-4 分析表有真实计算（分拆合计 / 差异行 / Top5 / 集中度警告）却无目录条目。
  - **注释与调用矛盾**：`calcEndBalance` 文档串写「O = H + N − M」，而唯一调用方
    `recalcRowFormulas` 实传期初未审（权威模板 O = E + N − M）。

四条判据（与 D2 版同构，判据设计吸取 D2 第一轮教训）：

1. **函数在用**：说明里的驼峰标识符必须在该表页面（Tab + import 闭包）里被引用；
   只在 D3 共享计算模块里「定义」而页面没引用的不算在用。
2. **算式钉住**：``FORMULA_PIN`` 每项按**文件 + 符号**精确定位，片段取函数**实现**（剔注释）。
   目录侧不钉具体文字 —— 同一函数被多张表引用、各表措辞本就不同，钉文字必然脆。
3. **表全覆盖**：``d3SheetLabels.ts`` 的 ``D3_INDEX_ROWS`` 里每张表都有条目，
   或登记在 ``D3_NO_COMPUTATION_SHEETS``。
4. **「无计算」可证伪**：其页面闭包不得引用 D3 共享计算模块的导出函数。
   另钉住「已删除的符号不得复活」（``REMOVED_SYMBOLS``）。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import CATALOG, D3_NO_COMPUTATION_SHEETS, D3_SHARED_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"

#: D3 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    WP / "composables/useD3FormulaEngine.ts",
    WP / "composables/templateChangeRate.ts",
    WP / "composables/natureAgingDiff.ts",
    WP / "composables/d3NatureCategories.ts",
}

#: sheet → 页面组件（GtD3PrepaidAccounts 按 currentSheet 分发）
SHEET_TAB = {
    "D3A": "d3/D3TabProcedure.vue",
    "D3-1": "d3/D3TabAdjudication.vue",
    "D3-2": "d3/D3TabDetail.vue",
    "D3-3": "d3/D3TabAdjustment.vue",
    "D3-4": "d3/D3TabAnalysis.vue",
    "D3-5": "d3/D3TabLongTerm.vue",
    "D3-6": "d3/D3TabRelatedParty.vue",
    "D3-7": "d3/D3TabVoucherCheck.vue",
    "附注上市": "d3/D3TabDisclosureListed.vue",
    "附注国企": "d3/D3TabDisclosureSoe.vue",
}
HOST = "GtD3PrepaidAccounts.vue"

#: 跨表容器：宿主与 crossSheet 被**每张**表共用，算进单表闭包会让「无计算」判据恒假
CROSS_TABLE_CONTAINERS = {HOST, "composables/useD3CrossSheet.ts"}

#: 算式钉：(所在文件相对 workpaper/ 的路径, 符号, 代码必含片段…)。
#: 同名符号在 D3 有多份定义时必须写文件（calcEndBalance 在 D3/D5/F1/F2… 各有一份）。
FORMULA_PIN: list[tuple[str, str, tuple[str, ...]]] = [
    # ── 共享引擎（useD3FormulaEngine）──
    ("composables/useD3FormulaEngine.ts", "calcAuditedAmount", ("return unadjusted + aje + rje",)),
    ("composables/useD3FormulaEngine.ts", "calcChangeAmount", ("return current - prior",)),
    ("composables/useD3FormulaEngine.ts", "calcSubtotal", ("values.reduce((sum, v) => sum + v, 0)",)),
    # 🔴 O 以期初未审 E 起算（不是期初审定 H）；目录 D3-2「期末余额(O)」钉的就是这条算式
    ("composables/useD3FormulaEngine.ts", "calcEndBalance", ("return priorUnadjusted + credit - debit",)),
    ("composables/useD3FormulaEngine.ts", "calcEndUnadjusted", ("return endBalance + entityReclass",)),
    ("composables/useD3FormulaEngine.ts", "calcEndAudited", ("return endUnadjusted + endAje + endRje",)),
    ("composables/useD3FormulaEngine.ts", "calcRelatedPartyEndBalance", ("return prior + credit - debit",)),
    ("composables/useD3FormulaEngine.ts", "isChangeRateExceeding", ("Math.abs(rate) > threshold",)),
    ("composables/useD3FormulaEngine.ts", "calcAnomalyRate", ("return (anomalyCount / totalChecked) * 100",)),
    ("composables/useD3FormulaEngine.ts", "aggregateByNature", ("result[key] += row[field]",)),
    ("composables/useD3FormulaEngine.ts", "aggregateAgingByKeys", ("current[k] += parseNum(row.agingAudited?.[k])",)),
    # ── D3-1 审定表 ──
    ("composables/useD3Adjudication.ts", "contractLiabilityWarning", ("crossSheet.natureAggregation.value['其他']",)),
    ("composables/natureAgingDiff.ts", "natureAgingDiffWarning", ("Math.abs(diff)",)),
    # ── D3-2 明细表 ──
    ("composables/useD3Detail.ts", "recalcRowFormulas", (
        "calcPriorAudited(row.priorUnadjusted, row.priorAdjustment, row.priorReclass)",
        "calcEndBalance(row.priorUnadjusted, row.credit, row.debit)",
        "calcEndUnadjusted(O, row.entityReclass)",
        "calcEndAudited(Q, row.endAje, row.endRje)",
    )),
    # ── D3-3 调整分录 ──
    ("composables/useD3Adjustment.ts", "checkBalance", (
        "const isBalanced = debitTotal === creditTotal",
    )),
    # ── D3-4 分析表 ──
    ("composables/useD3Analysis.ts", "computeTop5", (
        "const sorted = [...rows].sort((a, b) => b.endAudited - a.endAudited)",
        "const top5Raw = sorted.slice(0, 5)",
        "top5Total / totalEndAudited > 0.5",
    )),
    # ── D3-7 凭证检查 ──
    ("composables/useD3VoucherCheck.ts", "computeAnomalyRate", (
        "rows.filter(r => r.isAbnormal !== '' && r.isAbnormal !== null && r.isAbnormal !== undefined).length",
    )),
    ("composables/useD3VoucherCheck.ts", "shouldMarkCrossPeriod", ("return voucherDate < revenueDate",)),
    # ── 跨表容器（取数判据）──
    ("composables/useD3CrossSheet.ts", "longTermRows", ("overSum > 0",)),
    ("composables/useD3CrossSheet.ts", "relatedPartyRows", ("row.relationType !== '非关联方'",)),
    ("composables/useD3CrossSheet.ts", "postPeriodSettlementSync", ("byCustomer[name] = (byCustomer[name] || 0) + amount",)),
    ("composables/useD3CrossSheet.ts", "adjudicationForDisclosure", ("natureAggregation: natureAggregation.value",)),
]

#: 已删除的符号：目录不得再引用（复活即红）。adjustmentTotals 是本轮抓到的幽灵。
REMOVED_SYMBOLS = ("adjustmentTotals", "autoMarkCutoff")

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
    """指定文件里该函数 / computed 的定义块（剔注释，只留实现）。"""
    text = _read(WP / str(rel_path))
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    m = pat.search(text)
    assert m, f"{rel_path} 里找不到 {symbol} 的定义"
    head = text.rfind("/**", 0, m.start())
    start = head if head != -1 and m.start() - head < 3000 else m.start()
    block = "\n".join(text[start:].split("\n")[:80])
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _d3_catalog() -> dict[str, list]:
    return CATALOG["D3"]


def _entries():
    for sheet, entries in _d3_catalog().items():
        for name, formula, cat, desc, src in entries:
            yield sheet, name, formula, desc


def test_catalog_is_what_formula_manager_serves():
    served = CYCLE_SHEET_FORMULAS["D3"]
    assert served == _d3_catalog() or all(served.get(k) == v for k, v in _d3_catalog().items())


@pytest.mark.parametrize("sheet,name,formula,desc", list(_entries()))
def test_cited_symbols_are_used_by_that_sheet(sheet, name, formula, desc):
    symbols = _CAMEL_RE.findall(desc)
    missing = [s for s in symbols if not _used_in(sheet, s)]
    assert not missing, f"{sheet}「{name}」引用的 {missing} 不在该表页面代码里"


def test_pinned_formulas_still_match_code():
    """算式改了而目录没跟着改 ⇒ 红（逐条报出哪个文件哪个函数的哪个片段丢了）。"""
    problems = []
    for rel_path, symbol, frags in FORMULA_PIN:
        block = _definition_block(rel_path, symbol)
        for frag in frags:
            if frag not in block:
                problems.append(f"{rel_path}::{symbol} 的实现不含「{frag}」（算式变了，目录要跟着改）")
    assert not problems, "\n".join(problems)


def test_every_pinned_symbol_is_cited_by_some_catalog_entry():
    """钉住的符号必须真被目录条目引用，否则是失效登记（钉了个没人看的函数）。"""
    cited = " ".join(f"{d} {f}" for _s, _n, f, d in _entries())
    stale = [f"{rel}::{sym}" for rel, sym, _frags in FORMULA_PIN
             if not re.search(rf"\b{re.escape(sym)}\b", cited)]
    assert not stale, f"这些钉住的符号没有被任何目录条目引用（失效登记）：{stale}"


def test_every_sheet_has_entries_or_is_declared_without_computation():
    labels = _read(WP / "composables/d3SheetLabels.ts")
    block = labels[labels.index("D3_INDEX_ROWS"):labels.index("D3_PROC_INDEX_SHEET_MAP")]
    sheets = set(re.findall(r"code:\s*'([^']+)'", block))
    assert len(sheets) == 10, sheets
    assert all(target in _d3_catalog() for target in D3_SHARED_SHEETS.values())
    uncovered = sheets - set(_d3_catalog()) - set(D3_NO_COMPUTATION_SHEETS) - set(D3_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not set(_d3_catalog()) & set(D3_NO_COMPUTATION_SHEETS)
    assert set(SHEET_TAB) == sheets


@pytest.mark.parametrize("sheet", sorted(D3_NO_COMPUTATION_SHEETS))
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


@pytest.mark.parametrize("ghost", REMOVED_SYMBOLS)
def test_removed_symbols_are_not_cited_again(ghost):
    """已删除的符号（幽灵）不得再出现在 D3 目录里。"""
    for sheet, name, formula, desc in _entries():
        assert ghost not in desc and ghost not in formula, (
            f"{sheet}「{name}」引用了已删除的 {ghost}（目录与运行时脱节）")


def test_detail_end_balance_starts_from_unadjusted_not_audited():
    """D3-2 O 列以期初未审起算：目录文案、引擎形参、唯一调用方三者必须同口径。

    巡检抓到的形态是「目录写 E、引擎注释写 H」——注释错比没注释更误导，故钉住。
    """
    entry = next(e for e in _d3_catalog()["D3-2"] if e[0] == "期末余额(O)")
    assert "期初未审(E)" in entry[1], f"目录 D3-2「期末余额(O)」文案变了：{entry[1]}"
    engine = _read(WP / "composables/useD3FormulaEngine.ts")
    sig = engine[engine.index("export function calcEndBalance"):]
    assert "priorUnadjusted" in sig[:200], "calcEndBalance 形参不再是 priorUnadjusted（O 的起算口径变了）"
    caller = _definition_block("composables/useD3Detail.ts", "recalcRowFormulas")
    assert "calcEndBalance(row.priorUnadjusted" in caller, "recalcRowFormulas 不再以期初未审起算 O 列"