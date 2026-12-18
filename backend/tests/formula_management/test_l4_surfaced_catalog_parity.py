# -*- coding: utf-8 -*-
"""L4 应付债券公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l4_formula_instance.resolve_l4_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L4 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l4_formula_instance import resolve_l4_sheet_code
from app.services.formula_hub.l4_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L4_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L4A': 'shared/CycleTabProcedure.vue',
    'L4-1': 'l4/core/L4TabAdjudication.vue',
    'L4-2': 'l4/core/L4TabDetail.vue',
    'L4-5': 'l4/classification/L4TabEquityLiabCheck.vue',
    'L4-6': 'l4/measurement/L4TabInitialMeasure.vue',
    'L4-7': 'l4/measurement/L4TabSubsequentBullet.vue',
    'L4-8': 'l4/measurement/L4TabBookReconBullet.vue',
}
HOST = 'GtL4BondsPayable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L4 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L4_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L4_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L4', 'L4-3', 'L4-4', 'L4-9', '附注上市', '附注国企'})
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
    return roster_keys(_read(COMPOSABLES / "l4FormulaSheets.ts"), "L4_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L4_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l4FormulaSheets.ts")
    start = text.index("{", text.index("L4_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l4SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L4_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l4_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L4 默认页签名全部带编码形态 ⇒ 无非回环特例；附注键宿主有分发但元数据未覆盖（走 _HOST_ONLY_KEYS）。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l4_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l4_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L4 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l4.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L4 已钉），覆盖率回铁律 1.00。
_ADJ4 = "audit-platform/frontend/src/components/workpaper/composables/useL4Adjudication.ts"
_XS4 = "audit-platform/frontend/src/components/workpaper/composables/useL4CrossSheet.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L4-1 审定表（派生集中在 _derive）──
    "l4-1.begin-audited": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "const beginAudited = row.beginUnadjusted + row.beginAje + row.beginRje", ("_derive", _ADJ4)),
        ("未审数 +", "const endAudited = row.endUnadjusted + row.endAje + row.endRje", ("_derive", _ADJ4)),
    ],
    "l4-1.use-l4-adjudication": [
        ("审定数 − 减：一年内到期的应付债券", "endDisclosed: endAudited - row.endCurrent", ("_derive", _ADJ4)),
    ],
    "l4-1.build-subtotal": [
        ("Σ 该品种(成本+利息调整+应计利息)叶子", "leaves.reduce((s, r) => s + f(r), 0)", None),
    ],
    "l4-1.total-row": [
        ("Σ 全品种叶子", "const sum = (f: (r: L4AdjRow) => number) => all.reduce((s, r) => s + f(r), 0)", None),
    ],
    "l4-1.unadj-change": [
        ("期末−期初", "const unadjChange = row.endUnadjusted - row.beginUnadjusted", ("_derive", _ADJ4)),
        ("变动额÷期初基数", "return change / base", ("calcRate", _ADJ4)),
        ("期末−期初", "const auditedChange = endAudited - beginAudited", ("_derive", _ADJ4)),
    ],
    "l4-1.adjudication-vs-detail": [
        ("审定表合计 − 明细表(成本+利息调整+应计利息)期末合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))",
         ("adjudicationVsDetail", _XS4)),
        ("明细表(成本+利息调整+应计利息)期末合计",
         "detailTotal += endPrincipal + endInterestAdj + parseNum(row.endCostAccrued)",
         ("adjudicationVsDetail", _XS4)),
    ],
    # ── L4-2 明细表 ──
    "l4-2.liability-end-balance": [
        ("各分项期末=期初+贷−借", "return beginning + credit - debit", None),
    ],
    # ── L4-5 负债/权益分拆 ──
    "l4-5.liability-component": [
        ("Σ 未来现金流 ÷ (1+市场利率)^期数", "pv += cashFlows[i] / Math.pow(1 + marketRate, i + 1)",
         "calcLiabilityComponent"),
        ("Σ 未来现金流 ÷", "sum += cf", "calcLiabilityComponent"),
    ],
    "l4-5.equity-component": [
        ("发行总额 − 负债成分", "return totalProceeds - liabilityComponent", None),
    ],
    "l4-5.is-abnormal": [
        ("权益成分 < 0", "equity < 0", None),
    ],
    # ── L4-6 初始计量 ──
    "l4-6.initial-amount": [
        ("发行价格 − 交易费用", "return issuePrice - transactionCost", None),
    ],
    "l4-6.premium-discount": [
        ("初始入账金额 − 面值", "return initialAmount - faceValue", None),
    ],
    # ── L4-7 EIR 后续计量 ──
    "l4-6.solve-eir": [
        ("Σ 现金流现值 = 初始入账金额 的贴现率", "pv += cashFlows[i] / Math.pow(1 + rate, i + 1)", None),
    ],
    "l4-7.interest-expense": [
        ("期初摊余成本 × 实际利率(EIR)", "return amortizedCost * eir", None),
    ],
    "l4-7.end-amortized-cost-bullet": [
        ("期初 + 利息费用", "return begin + interestExpense", None),
    ],
    "l4-7.end-amortized-cost-installment": [
        ("期初 + 利息费用 − 票面利息", "return begin + interestExpense - couponPaid", None),
    ],
    "l4-7.validate-schedule": [
        ("|末期期末摊余成本 − 面值| < 1", "const tailDiff = lastRow.endCost - faceValue", None),
    ],
    # ── L4-8 账面核对（cited_exempt 跨表，仍为 PIN 候选）──
    "l4-8.book-recon-vs-subsequent": [
        ("L4-8 账面摊余成本 − L4-7 测算摊余成本", "const diff = parseFloat((bookCost - calcCost).toFixed(2))",
         ("bookReconVsSubsequent", _XS4)),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L4", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    cited_exempt=frozenset({
        # l4-8.book-recon-vs-subsequent：L4-8 页面用 bookRecon 区内计算（activeReconRows/
        # bookAmortizedCost），useL4CrossSheet.bookReconVsSubsequent 的结果写 checklist 键
        # L4-L4-8-book-amortized-cost 由推送消费——跨表数据链非缺陷（l-cycle 波次 5.2 现核）。
        "l4-8.book-recon-vs-subsequent",
    }),
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
