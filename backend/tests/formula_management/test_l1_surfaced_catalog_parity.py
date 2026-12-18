# -*- coding: utf-8 -*-
"""L1 短期借款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l1_formula_instance.resolve_l1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L1 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l1_formula_instance import resolve_l1_sheet_code
from app.services.formula_hub.l1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
#: 🔴 useL1FormulaEngine.ts 在 src/composables（非 components/workpaper/composables，L3 同名文件才有两份）
SHARED = frozenset({REPO / "audit-platform/frontend/src/composables/useL1FormulaEngine.ts",})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L1A': 'shared/CycleTabProcedure.vue',
    'L1-1': 'l1/core/L1TabAdjudication.vue',
    'L1-2': 'l1/core/L1TabDetail.vue',
    'L1-3': 'l1/core/L1TabAdjustment.vue',
    'L1-4': 'l1/inspection/L1TabCreditCheck.vue',
    'L1-5': 'l1/interest/L1TabInterestCalc.vue',
    'L1-7': 'l1/inspection/L1TabOverdueCheck.vue',
    'L1-8': 'l1/inspection/L1TabPledgeCheck.vue',
    '附注上市': 'l1/core/L1TabDisclosureListed.vue',
    '附注国企': 'l1/core/L1TabDisclosureSoe.vue',
}
HOST = 'GtL1ShortTermLoans.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L1 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L1_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L1_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L1', 'L1-6', 'L1-9'})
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
    return roster_keys(_read(COMPOSABLES / "l1FormulaSheets.ts"), "L1_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L1_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l1FormulaSheets.ts")
    start = text.index("{", text.index("L1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L1_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L1 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L1 已钉 19/19），覆盖率回铁律 1.00。
_ADJ1 = "audit-platform/frontend/src/composables/useL1Adjudication.ts"
_XS1 = "audit-platform/frontend/src/composables/useL1CrossSheet.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L1-1 审定表 ──
    "l1-1.begin-audited": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "cat.beginUnadjusted + cat.beginAje + cat.beginRje", None),
        ("未审数 +", "cat.endUnadjusted + cat.endAje + cat.endRje", None),
    ],
    "l1-1.total-audited-amount": [
        ("Σ 各分类期末审定数", "total.value.endAudited", None),
    ],
    "l1-1.unadj-change": [
        ("期末未审 − 期初未审", "cat.endUnadjusted - cat.beginUnadjusted", None),
        ("期末审定 − 期初审定", "endAudited - beginAudited", None),
    ],
    "l1-1.rate": [
        ("变动额 ÷ 期初基数", "return change / base", None),
    ],
    # 真算式在宿主 useL1CrossSheet（页面是 inject 挂点，元数据 file 指向页面组件）
    "l1-1.adjudication-vs-detail": [
        ("审定表期末未审合计", "adjTotal += cat.endUnadjusted", ("adjudicationVsDetail", _XS1)),
        ("明细表期末余额合计", "detailTotal += row.endBalance", ("adjudicationVsDetail", _XS1)),
    ],
    # ── L1-2 明细表 ──
    "l1-2.liability-end-balance": [
        ("期初 + 贷方发生(借入) − 借方发生(归还)", "return beginning + credit - debit", None),
    ],
    "l1-2.total-end-balance": [
        ("Σ 各行期末余额", "calcSubtotal(computedRows.value.map(r => r.endBalance))", None),
    ],
    # ── L1-3 调整分录 ──
    "l1-3.current-balance": [
        ("Σ 借方金额 = Σ 贷方金额", "totalDebit - totalCredit", None),
    ],
    "l1-3.aje-net-amount": [
        ("科目 2001", "ajeEntries.value.filter(e => e.accountCode === '2001')", None),
        ("贷方 − 借方", "return credit - debit", None),
    ],
    # ── L1-4 征信核对 ──
    "l1-4.credit-diff": [
        ("征信倒轧余额 − 账面借款余额", "return creditBalance - bookBalance", None),
    ],
    "l1-4.credit-vs-detail": [
        ("Σ 征信倒轧余额", "creditTotal += row.creditBalance", None),
    ],
    # ── L1-5 利息测算 ──
    "l1-5.interest": [
        ("本金 × 年利率 × 计息天数 ÷ 365", "return principal * annualRate * days / YEAR_DAYS", None),
    ],
    "l1-5.interest-days": [
        ("=365→365", "if (diffDays === YEAR_DAYS) return YEAR_DAYS", None),
        ("+1", "return diffDays + 1", None),
    ],
    "l1-5.interest-diff": [
        ("测算利息 − 账载利息", "return calculated - booked", None),
    ],
    # ── L1-7 逾期检查 ──
    "l1-7.use-l1-overdue-check": [
        ("报告期截止日 − 借款到期日", "calcOverdueDays(dueDate, reportDate.value)", None),
    ],
    "l1-7.overdue-level": [
        ("<30天", "computedOverdueDays < OVERDUE_LOW_DAYS", None),
        ("30~90天", "computedOverdueDays <= OVERDUE_MEDIUM_DAYS", None),
    ],
    "l1-7.total-overdue-amount": [
        ("Σ 逾期行 逾期金额", "computedRows.value.filter(r => r.isOverdue).map(r => r.overdueAmount)", None),
    ],
    # ── L1-8 担保检查 ──
    "l1-8.pledge-ratio": [
        ("抵质押贷款额 ÷ 资产账面净值 × 100", "return (guaranteedLoan / assetNetValue) * 100", None),
    ],
    "l1-8.use-l1-pledge-check": [
        ("担保比例 > 100%", "computedPledgeRatio > RATIO_WARNING_THRESHOLD", None),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L1", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
