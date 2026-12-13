# -*- coding: utf-8 -*-
"""F2 存货公式目录 parity 守卫（承接 D1~D7 同范式，先落地最小两条判据）。

背景：F2 前端计算最重（100+ composable），后端目录 45 条只有人工登记、没有任何守卫，
D2-7 / D3-3-1 已两次实证「目录引用已删除函数 / 幽灵函数」漂移。

判据：
1. 符号存在：目录说明里的驼峰标识符必须在 F2 前端源码（composables / f2 / f2-special）里有定义或引用。
2. 目录 sheet 不空：F2 每个 sheet 至少有一条目录条目，且分类只用三种。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_f import CATALOG

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"

F2_CATALOG = CATALOG["F2"]

_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")

#: 目录说明里出现、但不是代码符号的驼峰词（宿主 provide 的跨表对象等）。新增须写明理由。
NON_SYMBOL_WORDS: dict[str, str] = {
    "crossSheet": "宿主 provide 的跨表取数对象，不是函数定义",
}


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


@lru_cache(maxsize=1)
def _f2_corpus() -> str:
    """F2 前端源码合集（排除测试）：useF2* / f2* 文件 + f2、f2-special 两个目录。"""
    texts: list[str] = []
    for path in WP.rglob("*"):
        if path.suffix not in (".ts", ".vue") or "__tests__" in path.parts:
            continue
        rel = path.relative_to(WP).parts
        name = path.name
        if rel[0] in ("f2", "f2-special") or name.startswith(("useF2", "f2", "F2")):
            texts.append(_read(path))
    assert texts, "没找到任何 F2 前端源码，路径假设失效"
    return "\n".join(texts)


def _entries():
    for sheet, items in F2_CATALOG.items():
        for name, formula, category, desc, source in items:
            yield sheet, name, formula, category, desc, source


@pytest.mark.parametrize("sheet,name,formula,category,desc,source", list(_entries()))
def test_cited_symbols_exist_in_f2_source(sheet, name, formula, category, desc, source):
    corpus = _f2_corpus()
    missing = [
        s for s in _CAMEL_RE.findall(desc)
        if s not in NON_SYMBOL_WORDS and not re.search(rf"\b{re.escape(s)}\b", corpus)
    ]
    assert not missing, f"F2 {sheet}「{name}」引用的 {missing} 在 F2 前端源码里找不到（幽灵函数？）"


def test_every_f2_sheet_has_entries_with_valid_category():
    assert F2_CATALOG, "F2 目录为空"
    for sheet, items in F2_CATALOG.items():
        assert items, f"F2 {sheet} 没有任何目录条目"
        bad = [n for n, _f, c, *_ in items if c not in {"取数", "计算", "logic_check"}]
        assert not bad, f"F2 {sheet} 条目分类不在三种之内：{bad}"


def test_non_symbol_words_are_still_cited():
    cited = {s for *_ , desc, _src in _entries() for s in _CAMEL_RE.findall(desc)}
    stale = set(NON_SYMBOL_WORDS) - cited
    assert not stale, f"NON_SYMBOL_WORDS 里的 {sorted(stale)} 已不在目录中（失效登记）"


# ── 判据 3：算式钉住（目录文字 = 代码实现）────────────────────────────────────
COMP = WP / "composables"

#: (目录条目名, 目录公式/说明必含片段, 代码文件, 符号, 代码实现必含片段)。
#: 规范化后比较（去空白、÷→/、−→-、×→*）；代码片段取函数实现，不取注释。
FORMULA_PIN: list[tuple[str, str, str, str, str]] = [
    ("可变现净值（NRV）", "预计售价 − 至完工成本 − 销售费用 − 相关税费", "useF2InvValFormulaEngine.ts", "calcNRV",
     "return sellingPrice - completionCost - sellingExpense - tax"),
    ("应计提跌价准备", "MAX(0, 账面成本 − 可变现净值)", "useF2InvValFormulaEngine.ts", "calcImpairmentProvision",
     "return Math.max(0, bookCost - nrv)"),
    ("加权平均单价", "(期初金额 + 入库金额) ÷ (期初数量 + 入库数量)", "useF2InvValFormulaEngine.ts", "calcWeightedAvgPrice",
     "return (openingAmt + inboundAmt) / totalQty"),
    ("标准成本", "标准单价 × 标准数量", "useF2InvValFormulaEngine.ts", "calcStandardCost",
     "return stdPrice * stdQty"),
    ("分摊比率", "分摊基础 ÷ 分摊基础合计 × 100%", "useF2InvValFormulaEngine.ts", "calcAllocationRatio",
     "return (itemBase / totalBase) * 100"),
    ("期末在产品", "期初 + 本期投入 − 本期转出", "useF2ProductionCostFormulas.ts", "calcProductionPeriodEnd",
     "return opening + input - transfer"),
    ("存货净额", "余额合计（审定） − 存货跌价准备", "useF2Adjudication.ts", "calcNetInventory",
     "return totalBalance - impairmentProvision"),
    ("净值", "原值审定数 − 跌价准备审定数", "useF2InvMaiFormulaEngine.ts", "calcNetValue",
     "return gross - impairment"),
    ("期末审定数（原值）", "期末未审数 + 账项调整", "useF2InvMaiFormulaEngine.ts", "calcAuditedEnd",
     "return opening + increase - decrease + adjustment"),
    # 🔴 2026-12-12 实证：目录曾写「容差 0.01」，代码默认 0.005（0.01 只用于发布分录时过滤不平衡的分录组）
    ("借贷平衡校验", "容差 0.005", "useF2InvMaiFormulaEngine.ts", "isDebitCreditBalanced",
     "tolerance = 0.005"),
]


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("×", "*"), ("＝", "=")):
        text = text.replace(a, b)
    return text


def _impl_block(file: str, symbol: str) -> str:
    """函数定义块（签名 + 实现，去注释），按符号名在文件里定位。"""
    text = _read(COMP / file)
    m = re.search(rf"export\s+function\s+{re.escape(symbol)}\b", text)
    assert m, f"{file} 里找不到 {symbol} 的定义"
    block = "\n".join(text[m.start():].split("\n")[:25])
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


@pytest.mark.parametrize("entry,cat_frag,file,symbol,code_frag", FORMULA_PIN)
def test_pinned_formula_matches_catalog_and_code(entry, cat_frag, file, symbol, code_frag):
    owners = [
        (sheet, f"{formula} {desc}")
        for sheet, name, formula, _c, desc, _s in _entries() if name == entry
    ]
    assert owners, f"FORMULA_PIN 的「{entry}」在 F2 目录里没有对应条目（失效登记）"
    assert _norm(code_frag) in _norm(_impl_block(file, symbol)), (
        f"{file} 的 {symbol} 实现不含「{code_frag}」（算式变了，目录要跟着改）")
    for sheet, text in owners:
        assert _norm(cat_frag) in _norm(text), f"F2 {sheet}「{entry}」目录文字不含「{cat_frag}」"
