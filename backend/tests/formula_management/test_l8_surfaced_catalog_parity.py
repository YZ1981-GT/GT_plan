# -*- coding: utf-8 -*-
"""L8 财务费用公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l8.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l8_formula_instance.resolve_l8_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L8 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l8_formula_instance import resolve_l8_sheet_code
from app.services.formula_hub.l8_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L8_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L8A': 'shared/CycleTabProcedure.vue',
    'L8-1': 'l8/core/L8TabAdjudication.vue',
    'L8-2': 'l8/core/L8TabDetail.vue',
    'L8-3': 'l8/core/L8TabAdjustment.vue',
    'L8-4': 'l8/interest/L8TabNonFinInterest.vue',
    'L8-5': 'l8/cutoff/L8TabCutoffTest.vue',
}
HOST = 'GtL8FinancialExpenses.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L8 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L8_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L8_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L8', 'L8-6', '附注上市', '附注国企'})
#: 无宿主字面量、需守卫侧补进分发键集合的特例键。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（两侧同剔，不放宽断言）。
_ROSTER_ONLY: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset()

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "l8FormulaSheets.ts"), "L8_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L8_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l8FormulaSheets.ts")
    start = text.index("{", text.index("L8_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l8SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L8_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 程序表 / 无元数据覆盖的分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_l8_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L8 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l8_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l8_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L8 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l8.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L8 已钉），覆盖率回铁律 1.00。
_ADJ8 = "audit-platform/frontend/src/components/workpaper/composables/useL8Adjudication.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L8-1 财务费用审定表 ──
    "l8-1.audited-amount": [
        ("未审数(本期发生额) + 账项调整(AJE) + 重分类调整(RJE)",
         "return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)", None),
    ],
    "l8-1.occurrence": [
        ("借方发生 − 贷方发生", "return parseNum(debitOccur) - parseNum(creditOccur)", None),
    ],
    "l8-1.total-row": [
        ("利息费用总额−利息资本化−利息收入+未确认融资费用−未实现融资收益+承兑贴息+汇兑损失−汇兑收益−汇兑资本化+手续费及其他",
         "currentAudited += row.sign * row.currentAudited", ("totalRow", _ADJ8)),
    ],
    "l8-1.change-amount": [
        ("本期审定 − 上期发生额", "return parseNum(current) - parseNum(prior)", None),
    ],
    "l8-1.change-rate": [
        ("(本期 − 上期) ÷ 上期 × 100", "return ((c - p) / p) * 100", None),
    ],
    "l8-1.validate-adjudication-vs-detail": [
        ("审定表本期审定合计 − 明细表净财务费用合计",
         "const d = parseNum(adjTotal) - parseNum(detailTotal)", None),
    ],
    # ── L8-2 明细表 ──
    "l8-2.subtotal": [
        ("Σ(1月 ~ 12月)", "total += parseNum(v)", None),
    ],
    "l8-2.audited-amount": [
        ("本期未审合计 + AJE + RJE", "const periodAudited = calcAuditedAmount(periodUnadjusted, row.aje, row.rje)",
         ("computeL8DetailRows", "audit-platform/frontend/src/components/workpaper/composables/useL8Detail.ts")),
    ],
    "l8-2.use-l8-detail": [
        ("本行本期审定 ÷ 合计行本期审定 × 100", "ratio: row.periodAudited === 0 || total === 0 ? 0 : row.periodAudited / total",
         "computeL8DetailRows"),
    ],
    "l8-2.net-finance-expense": [
        ("利息支出 − 利息收入 + 汇兑损益 + 手续费 + 其他",
         "return parseNum(interestExp) - parseNum(interestInc) + parseNum(fx) + parseNum(fee) + parseNum(other)", None),
    ],
    # ── L8-3 调整分录（借贷平衡在 _calcBalance 同型内联）──
    "l8-3.use-l8-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))",
         ("_calcBalance", "audit-platform/frontend/src/components/workpaper/composables/useL8Adjustment.ts")),
    ],
    # ── L8-4 利息测算 ──
    "l8-4.interest-days": [
        ("(还款日−借款日)=365→365", "return diffDays === 365 ? 365 : diffDays + 1", "calcInterestDays"),
        ("否则 (还款日−借款日)+1", "return diffDays === 365 ? 365 : diffDays + 1", "calcInterestDays"),
    ],
    "l8-4.accrued-interest": [
        ("年利率 × 本金 ÷ 365 × 计息天数", "return parseNum(annualRate) * parseNum(principal) / 365 * parseNum(days)",
         "calcAccruedInterest"),
    ],
    "l8-4.deductible-interest": [
        ("本金 × 同期金融机构基准利率 × 天数 ÷ 360",
         "return parseNum(principal) * parseNum(benchmarkRate) * parseNum(days) / 360", None),
    ],
    "l8-4.excess-interest": [
        ("账载利息 − 可扣除利息", "return parseNum(booked) - parseNum(deductible)", None),
    ],
    "l8-4.interest-diff": [
        ("L 循环测算利息合计 − 账面利息支出(L8-2)", "return parseNum(estimated) - parseNum(booked)",
         "calcInterestDiff"),
    ],
    # ── L8-5 截止测试 ──
    "l8-5.is-cross-period": [
        ("应归属期间 ≠ 实际入账期间 → 跨期", "return attr !== book", None),
    ],
    "l8-5.cross-period-total": [
        ("Σ 跨期条目金额", "total += parseNum(entry.amount)", None),
    ],
    "l8-5.cross-period-rate": [
        ("跨期笔数 ÷ 窗口内总笔数 × 100", "return (parseNum(crossCount) / total) * 100", None),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L8", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
