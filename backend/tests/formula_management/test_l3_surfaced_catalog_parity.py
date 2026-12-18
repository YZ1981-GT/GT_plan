# -*- coding: utf-8 -*-
"""L3 长期借款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l3.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l3_formula_instance.resolve_l3_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L3 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l3_formula_instance import resolve_l3_sheet_code
from app.services.formula_hub.l3_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L3_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
#: 🔴 指 canonical 实现文件（src/composables 同名文件只是 re-export barrel，`export {}` 块正则匹配不到导出 ⇒ 指它会让证伪判据空转）
SHARED = frozenset({COMPOSABLES / "useL3FormulaEngine.ts",})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L3A': 'shared/CycleTabProcedure.vue',
    'L3-1': 'l3/core/L3TabAdjudication.vue',
    'L3-2': 'l3/core/L3TabDetail.vue',
    'L3-3': 'l3/core/L3TabAdjustment.vue',
    'L3-4': 'l3/inspection/L3TabCreditCheck.vue',
    'L3-5': 'l3/interest/L3TabInterestCalc.vue',
    'L3-8': 'l3/inspection/L3TabPledgeCheck.vue',
    'L3-9': 'l3/inspection/L3TabLtLoanCheck.vue',
    '附注上市': 'l3/core/L3TabDisclosureListed.vue',
    '附注国企': 'l3/core/L3TabDisclosureSoe.vue',
}
HOST = 'GtL3LongTermLoans.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L3 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L3_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L3_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L3', 'L3-6', 'L3-7'})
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
    return roster_keys(_read(COMPOSABLES / "l3FormulaSheets.ts"), "L3_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L3_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l3FormulaSheets.ts")
    start = text.index("{", text.index("L3_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l3SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L3_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l3_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L3 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l3_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l3_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L3 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l3.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L3 已钉 18/18），覆盖率回铁律 1.00。
_ADJ3 = "audit-platform/frontend/src/composables/useL3Adjudication.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L3-1 审定表 ──
    "l3-1.begin-audited": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "beginUnadjusted + beginAje + beginRje", None),
    ],
    "l3-1.use-l3-adjudication": [
        ("审定数 − 减：一年内到期的长期借款", "endDisclosed: endAudited - endCurrent", ("buildRow", _ADJ3)),
    ],
    "l3-1.subtotal": [
        # 元数据 symbol=calcSubtotal（共享引擎同式实现）；L3-1 页面用 buildTotalRow 内联求和
        # （cited_exempt 已登记跨表数据链形态），PIN 钉共享实现本身。
        ("Σ 各分类（质押/抵押/保证/信用）", "total += a", None),
    ],
    "l3-1.unadj-change": [
        ("期末−期初", "const unadjChange = endUnadjusted - beginUnadjusted", None),
        ("变动额÷期初基数", "return change / base", ("calcRate", _ADJ3)),
    ],
    "l3-1.adjudication-vs-detail": [
        ("审定表期末合计 − 明细表期末余额合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None),
        ("明细表期末余额合计", "detailTotal += parseNum(row.endBalance)", None),
    ],
    # ── L3-2 明细表 ──
    "l3-2.liability-end-balance": [
        ("期初 + 贷方发生(借入) − 借方发生(归还)", "return beginning + credit - debit", None),
    ],
    # ── L3-3 调整分录 / 重分类 ──
    "l3-3.use-l3-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "totalDebit - totalCredit", None),
    ],
    "l3-3.current-portion": [
        ("到期日 ≤ 报告日+1年 → 全额重分类；否则 0", "if (dueMs <= oneYearLaterMs)", None),
    ],
    "l3-3.build-reclass-entry": [
        ("借：长期借款(2501)", "account: '长期借款'", None),
        ("贷：一年内到期的非流动负债", "account: '一年内到期的非流动负债'", None),
    ],
    # ── L3-4 征信核对 ──
    "l3-4.credit-diff": [
        ("征信余额 − 账面借款余额", "return creditBalance - bookBalance", None),
    ],
    "l3-4.credit-vs-detail": [
        ("Σ 征信余额 − Σ 明细期末余额", "const diff = parseFloat((creditTotal - detailTotal).toFixed(2))", None),
    ],
    # ── L3-5 利息测算 ──
    "l3-5.interest": [
        ("本金 × 年利率 × 计息天数 ÷ 365", "return principal * annualRate * days / YEAR_DAYS", None),
    ],
    "l3-5.interest-days": [
        ("起算=max(报告起始,借款起始)", "const startMs = Math.max(reportStartMs, loanStartMs)", None),
        ("截止=min(借款到期,报告截止)", "const endMs = Math.min(loanEndMs, reportEndMs)", None),
        ("=365→365 否则+1", "return diffDays + 1", None),
    ],
    "l3-5.interest-diff": [
        ("测算利息 − 账载利息", "return estimated - booked", None),
    ],
    # ── L3-8 担保检查 ──
    "l3-8.pledge-ratio": [
        ("担保借款额 ÷ 资产账面价值 × 100", "return (guaranteedLoan / bookValue) * 100", None),
    ],
    # ── L3-9 凭证检查 ──
    "l3-9.checked-debit-total": [
        ("Σ 凭证检查行 借方/贷方金额", "rows.value.reduce((s, r) => s + r.debitAmount, 0)", None),
    ],
    "l3-9.debit-check-ratio": [
        ("检查合计 ÷ 本期发生额", "return base === 0 ? 0 : checkedDebitTotal.value / base", None),
    ],
    # ── 附注（L3-1 披露分类表）──
    "note.classification-rows-2": [
        ("小计 − 减：一年内到期(Σ currentPortion)", "endAmount: subEnd - curEnd", None),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L3", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    cited_exempt=frozenset({
        # l3-1.subtotal：L3-1 页面用 buildTotalRow 内联求和（Σ 各分类行），不引用共享 calcSubtotal；
        # calcSubtotal 同式实现于 useL3FormulaEngine 供检查表页复用——符号在闭包外属数据链形态
        # 非缺陷（l-cycle 波次 5.2 现核，与 l5 三条同型）。
        "l3-1.subtotal",
    }),
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
