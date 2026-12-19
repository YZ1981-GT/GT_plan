"""I1 无形资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`（波次 5 装配）；本文件只留科目数据表与科目专有判据。

科目专有判据：
- 页签解析 ``i1_formula_instance.resolve_i1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 值绑定只登记键清单夹具 ``backend/tests/fixtures/value_source_keys/i1.txt`` 内的条目（宁缺勿造，写入方 ``checklist_i_sources`` 真库现扫）。I1-4 政策检查的静态定义表条目钉 CAS 依据行（同 D5 静态定义先例）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i1_formula_instance import resolve_i1_sheet_code
from app.services.formula_hub.i1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import I1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI1FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I1-1': 'i1/core/I1TabAdjudication.vue',
    'I1-2': 'i1/core/I1TabDetail.vue',
    'I1-3': 'i1/core/I1TabAdjustment.vue',
    'I1-4': 'i1/inspection/I1TabPolicyCheck.vue',
    'I1-5': 'i1/inspection/I1TabAdditionCheck.vue',
    'I1-6': 'i1/inspection/I1TabDisposalCheck.vue',
    'I1-7': 'i1/inspection/I1TabUsefulLifeCheck.vue',
    'I1-8': 'i1/inspection/I1TabTitleCheck.vue',
    'I1-9': 'i1/amortization/I1TabAmortizationAlloc.vue',
    'I1-10': 'i1/amortization/I1TabAmortizationNoImpair.vue',
    'I1-11': 'i1/amortization/I1TabAmortizationWithImpair.vue',
    'I1-12': 'i1/impairment/I1TabImpairmentTest.vue',
    'I1-13': 'i1/impairment/I1TabRecoverableTest.vue',
    '附注上市': 'i1/core/I1TabDisclosureListed.vue',
    '附注国企': 'i1/core/I1TabDisclosureSoe.vue',
'I1A': 'shared/CycleTabProcedure.vue',
}
HOST = 'GtI1IntangibleAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I1 无计算的表 → 理由（已迁 subject_guard_registry.I1_NO_COMPUTATION；
#: 波次 5.3：程序表 I1A 宿主用 CycleTabProcedure 渲染，闭包无共享引擎引用）
NO_COMPUTATION: dict[str, str] = I1_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

# 引擎文件（多个符号共用，路径常量）
_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useI1AmortizationEngine.ts"
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/useI1Adjudication.ts"
_CROSS = "audit-platform/frontend/src/components/workpaper/composables/useI1CrossSheet.ts"
_ADDMODEL = "audit-platform/frontend/src/components/workpaper/composables/i1AdditionCheckModel.ts"
_DISC = "audit-platform/frontend/src/components/workpaper/composables/useI1Disclosure.ts"
_IMPAIR = "audit-platform/frontend/src/components/workpaper/composables/useI1Impairment.ts"
_ALLOC = "audit-platform/frontend/src/components/workpaper/composables/useI1AmortizationAlloc.ts"
_DISPOSAL = "audit-platform/frontend/src/components/workpaper/composables/useI1DisposalCheck.ts"
_TITLE = "audit-platform/frontend/src/components/workpaper/composables/useI1TitleCheck.ts"
_LIFE = "audit-platform/frontend/src/components/workpaper/composables/useI1UsefulLifeCheck.ts"
_ADDITION = "audit-platform/frontend/src/components/workpaper/composables/useI1AdditionCheck.ts"
_POLICY = "audit-platform/frontend/src/components/workpaper/composables/useI1PolicyCheck.ts"

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── I1-1 审定表 ──
    "i1-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return unadj + aje + rje", None),
    ],
    "i1-1.asset-end-balance": [
        ("期初余额 + 本期增加 − 本期减少", "return begin + debit - credit", None),
    ],
    "i1-1.contra-end-balance": [
        ("期初余额 + 增加(贷方) − 减少(借方)", "return begin + credit - debit", None),
    ],
    "i1-1.subtotal": [
        ("Σ 区块内明细行各列", "return arr.reduce((a, b) => a + b, 0)", None),
    ],
    "i1-1.net-value": [
        ("原值小计审定 − 累计摊销小计审定 − 减值准备小计审定", "return cost - accAmort - impairment", None),
    ],
    "i1-1.net-rows": [
        ("期末净值审定 − 期初净值", "const changeAmount = endNet - beginNet", None),
        # changeAmount 在文件里出现 2 次（分类行与合计行），变异跳过、核对判据仍过；
        # 追加合计行定位片段（唯一）保证覆盖有效性
        ("期末净值审定 − 期初净值", "const beginNet = calcSubtotal(detail.map((r) => r.beginNet))", None),
    ],
    "i1-1.change-rate": [
        ("(期末净值 − 期初净值) ÷ 期初净值 × 100", "return (current - prior) / prior * 100", None),
    ],
    "i1-1.triangle-reconciliation": [
        ("期末 − (期初 + 增加 − 减少) = 0", "return end - (begin + increase - decrease)", None),
    ],
    "i1-1.difference-rows": [
        ("各区块审定小计 − 试算平衡表数(1701/1702/1703)", "difference: costAudited - tb.unadjusted1701", None),
    ],
    "i1-1.cross-validation": [
        ("原值/摊销/减值小计审定 − I1-2 明细各科目期末合计", "const costDiff = costSubtotal.value.audited - costFromDetail", None),
    ],
    # ── I1-2 明细表 ──
    "i1-2.detail-totals": [
        ("Σ 各行 costEnd", "cost += _getNum(row.costEnd)", None),
    ],
    "i1-2.detail-totals-2": [
        ("Σ 各行 accAmortEnd", "accAmort += _getNum(row.accAmortEnd)", None),
    ],
    "i1-2.detail-totals-3": [
        ("Σ 各行 impairmentEnd", "impairment += _getNum(row.impairmentEnd)", None),
    ],
    "i1-2.net-value": [
        ("原值 − 累计摊销 − 减值准备", "return cost - accAmort - impairment", None),
    ],
    # ── I1-3 调整分录 ──
    "i1-3.is-balanced": [
        ("Σ 借方金额 = Σ 贷方金额（容差 0.01）", "return Math.abs(totalDebit - totalCredit) < 0.01", None),
    ],
    # ── I1-4 政策检查（静态定义表，钉 CAS 依据条目）──
    "i1-4.cas-check-defs": [
        ("五维判断均为「是」→政策适当；任一「否」→需关注", "casRef: 'CAS6§11-15：判断寿命有限或不确定；有限者估计期限或产量等；不确定者每期末复核。',", None),
    ],
    "i1-4.use-i1-policy-check": [
        ("本单位政策 vs 同行业 ≤4 家对标公司政策", "const saved = map.get(`I1-4-${d.key}`)", None),
    ],
    # ── I1-5 增加检查 ──
    "i1-5.summary": [
        ("检查合计(样本) ÷ 本期发生额(总体) × 100", "summarizeI1Addition(rows.value, periodTotal.value, traceRows.value)", None),
        ("检查合计(样本)", "coverageRate: calcI1AdditionCoverage(checkedTotal, periodTotal)", ("summarizeI1Addition", _ADDMODEL)),
    ],
    "i1-5.coverage-low": [
        ("检查比例 < 告警阈值(默认 20%) ∧ 本期发生额>0", "summary.value.coverageRate < coverageThreshold.value", None),
        ("本期发生额>0", "summary.value.periodTotal > 0", None),
    ],
    "i1-5.i1-trace-amount-diff": [
        ("来源金额 − 账面金额", "return Math.round(((Number(sourceAmount) || 0) - (Number(bookAmount) || 0)) * 100) / 100", None),
    ],
    # ── I1-6 处置检查 ──
    "i1-6.i1-disposal-net": [
        ("原值 − 累计摊销 − 减值准备", "return calcNetValue(_n(cost), _n(accAmort), _n(impairment))", None),
    ],
    "i1-6.i1-disposal-gain-loss": [
        ("清理收入 − 清理费用 − 账面净值", "return _n(income) - _n(disposalCost) - _n(netBookValue)", None),
    ],
    # ── I1-7 使用寿命 ──
    "i1-7.remaining-years": [
        ("原始寿命月数 ÷ 12 − 已用年限；不确定返回 null", "return row.usefulLifeMonths / 12 - (row.usedYears || 0)", None),
    ],
    "i1-7.is-indefinite-row": [
        ("isIndefinite='Y' ∨ 使用寿命月数=0 → 不确定", "return row.isIndefinite === 'Y' || row.usefulLifeMonths === 0", None),
    ],
    # ── I1-8 权证检查 ──
    "i1-8.i1-title-net-book": [
        ("原值 − 累计摊销 − 减值准备", "return calcNetValue(_getNum(cost), _getNum(accAmort), _getNum(impairment))", None),
    ],
    "i1-8.classify-i1-title-expiry": [
        ("无日期→none；已过期→expired；≤365 天→near；否则 ok", "if (ms <= EXPIRY_WARN_DAYS * 86400000) return 'near'", None),
        ("已过期→expired", "if (ms < 0) return 'expired'", None),
    ],
    # ── I1-9 摊销分配 ──
    "i1-9.i1-row-alloc-sum": [
        ("生产成本 + 管理费用 + 销售费用 + 制造费用 + 研发费用 + 其他", "_getNum(row.productionCost) +", None),
    ],
    "i1-9.is-i1-row-balanced": [
        ("|分配合计 − 摊销总额| < 容差", "return Math.abs(calcI1RowAllocSum(row) - _getNum(row.totalAmort)) < TOLERANCE", None),
    ],
    "i1-9.i1-row-remainder": [
        ("摊销总额 − 分配合计", "return _getNum(row.totalAmort) - calcI1RowAllocSum(row)", None),
    ],
    # ── I1-10 直线法摊销 ──
    "i1-10.straight-line-amort": [
        ("(原值 − 残值) ÷ 使用寿命月数", "return (cost - salvage) / usefulLifeMonths", None),
    ],
    "i1-10.remaining-life-amort": [
        ("(原值 − 残值 − 累计摊销) ÷ 剩余月数", "return (cost - salvage - accAmort - impairment) / remainingMonths",
         ("calcRemainingLifeAmort", _ENGINE)),  # 同形两函数（remaining-life / amort-with-impairment），按符号定位
    ],
    "i1-10.full-amort-date": [
        ("开始日 + 使用寿命月数", "const end = new Date(start.getFullYear(), start.getMonth() + lifeMonths, start.getDate() - 1)", None),
    ],
    # ── I1-11 减值后摊销 ──
    "i1-11.amort-with-impairment": [
        ("(原值 − 残值 − 累计摊销 − 减值准备) ÷ 剩余月数", "return (cost - salvage - accAmort - impairment) / remainingMonths",
         ("calcAmortWithImpairment", _ENGINE)),
    ],
    # ── I1-12 减值测试 ──
    "i1-12.recompute-i1-impairment-row": [
        ("原值 − 累计摊销", "const bookValue = _getNum(row.bookValue) || calcI1ImpairmentBookValue(cost, accAmort)", None),
    ],
    "i1-12.recoverable-amount": [
        ("MAX(公允价值净额③, DCF现值④)", "return Math.max(fairValueLessDisposal, valueInUse)", None),
    ],
    "i1-12.impairment-amount": [
        ("MAX(账面价值② − 可收回金额⑤, 0)", "return Math.max(_getNum(bookValue) - _getNum(recoverableAmount), 0)",
         ("calcI1RequiredImpairment", _IMPAIR)),
    ],
    "i1-12.impairment-amount-2": [
        ("MAX(应计提⑥ − 已入账⑦, 0)", "return Math.max(_getNum(required) - _getNum(alreadyProvided), 0)",
         ("calcI1ImpairmentSupplement", _IMPAIR)),
    ],
    # ── I1-13 公允价值 / DCF ──
    "i1-13.dcf-present-value": [
        ("Σ 预测期现金流 ÷ (1+折现率)^t", "pv += cashFlows[i] / Math.pow(1 + discountRate, i + 1)", None),
    ],
    "i1-13.terminal-value": [
        ("永续现金流 ÷ (折现率 − 增长率)", "return perpetuityCF / (discountRate - growthRate)", None),
    ],
    "i1-13.recoverable-amount": [
        ("MAX(公允价值净额, 使用价值DCF)", "return Math.max(fairValueLessDisposal, valueInUse)", None),
    ],
    # ── 附注（两版勾稽各钉各的 builder 调用行）──
    "note-listed.cross-check": [
        ("附注变动表期末 − I1-1 审定数", "buildI1ListedCrossCheck(movement.value, categories.value, readI1AdjAudited(allResponses.value))", None),
    ],
    "note-soe.cross-check": [
        # Soe 版调用行在 useI1SoeDisclosure 的 80 行窗口外（JSDoc 头挤占）⇒ 在 builder 定义块钉差额算式
        ("附注期末 − I1-1 审定数", "const costDiff = discCost - num(adj.cost)",
         ("buildI1SoeCrossCheck", "audit-platform/frontend/src/components/workpaper/composables/i1DisclosureEnhance.ts")),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I1 不挂公式（程序表 I1A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I1'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i1FormulaSheets.ts"), "I1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I1_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i1FormulaSheets.ts")
    start = text.index("{", text.index("I1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I1_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_i1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I1 默认页签名全部带编码形态或附注关键词（审定表取「审定表I1」）⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_bindings_only_use_fixture_keys():
    """值绑定只登记键清单夹具内的条目（宁缺勿造：键清单 = 写入方 ``checklist_i_sources`` 真库现扫）；
    BINDINGS 的 item 必须都在键清单里（波次 2.1 起绑定与写入方同批）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    key_items = {k.split(":")[0] for k in keys}
    rogue = [b for b in BINDINGS if b.item not in key_items]
    assert not rogue, f"绑定的条目不在键清单夹具里：{[(b.meta_id, b.item) for b in rogue]}"


#: 科目专有的 roster 用例改名，避免与 standard_suite 的同名用例冲突（suite 版断言等价）
test_local_roster_matches_host_dispatch_keys = test_roster_matches_host_dispatch_keys
del test_roster_matches_host_dispatch_keys


globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="I1", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
