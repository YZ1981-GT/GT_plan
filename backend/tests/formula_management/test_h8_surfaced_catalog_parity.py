"""H8 使用权资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h8.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h8_formula_instance.resolve_h8_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H8 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h8_formula_instance import resolve_h8_sheet_code
from app.services.formula_hub.h8_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H8_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH8FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H8-1': 'h8/core/H8TabAdjudication.vue',
    'H8-2': 'h8/core/H8TabDetail.vue',
    'H8-3': 'h8/core/H8TabAdjustment.vue',
    'H8-4': 'h8/lease-judgment/H8TabLeaseIdentification.vue',
    'H8-5': 'h8/lease-judgment/H8TabLeaseTerm.vue',
    'H8-6': 'h8/measurement/H8TabMeasurementAnnual.vue',
    'H8-7': 'h8/lease-judgment/H8TabLeaseModification.vue',
    'H8-8': 'h8/depreciation/H8TabDepreciationNoImpair.vue',
    'H8-9': 'h8/depreciation/H8TabDepreciationAlloc.vue',
    'H8-10': 'h8/impairment/H8TabImpairment.vue',
    'H8-11': 'h8/impairment/H8TabRecoverable.vue',
    'H8-12': 'h8/inspection/H8TabDisposalCheck.vue',
    'H8-13': 'h8/inspection/H8TabSimplifiedCheck.vue',
    'H8↔H9联动': 'h8/core/H8TabDetail.vue',
    '附注上市': 'h8/core/H8TabDisclosureListed.vue',
    '附注国企': 'h8/core/H8TabDisclosureSoe.vue',
}
HOST = 'GtH8RightOfUseAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H8 无计算的表 → 理由（已迁 subject_guard_registry.H8_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H8_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H8 / 程序表 H8A；H8-14 关联交易不进公式中心清单）。
#: 清单多出的宿主自带联动核对页签（宿主模板没有对应 ``currentSheet`` 字面量——联动状态是顶部状态栏而非分发页签，
#: 旧目录同键，解析器与宿主一致返回空串 ⇒ 同时列 _NON_ROUNDTRIP_KEYS）。
_EXTRA_ROSTER_KEYS: frozenset[str] = frozenset({'H8↔H9联动'})
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H8', 'H8-14', 'H8A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'H8↔H9联动'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h8FormulaSheets.ts"), "H8_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS | _EXTRA_ROSTER_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h8FormulaSheets.ts")
    start = text.index("{", text.index("H8_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h8SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H8_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


# ── spec h-cycle-formula-second-tier-closure 波次 5：接 standard_suite（骨架判据全量启用）──
#: 共享计算模块：H 系页面直接调用各自 composable（引擎函数经页面侧模块转出口），
#: 没有「只在共享模块定义、页面不引用」的函数 ⇒ SHARED 为空（与 D1/D2 同形）。
SUITE_SHARED: frozenset[Path] = frozenset()

SUITE_CFG = sk.SubjectGuardConfig(
    subject="H8",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SUITE_SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'h8-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return safeNum(unadj) + safeNum(aje) + safeNum(rje)', None),
    ],
    'h8-1.asset-end-balance': [
        ('原值期初 + 借方发生额 − 贷方发生额（借方资产类1901）', 'return safeNum(begin) + safeNum(debit) - safeNum(credit)', None),
    ],
    'h8-1.contra-end-balance': [
        ('折旧期初 + 贷方发生额 − 借方发生额（贷方备抵类1902）', 'return safeNum(begin) + safeNum(credit) - safeNum(debit)', None),
    ],
    'h8-1.net-value': [
        ('使用权资产原值 − 累计折旧 − 减值准备', 'return safeNum(cost) - safeNum(accumulatedDepreciation) - safeNum(impairment)', None),
    ],
    'h8-1.change-amount': [
        ('期末审定数 − 期初审定数', 'return {', None),
    ],
    'h8-1.change-rate': [
        ('变动额 ÷ |期初审定数| × 100%（≥30%须说明）', 'const c = safeNum(change)', None),
    ],
    'h8-1.tb-diff-rows': [
        ('审定期末(1901使用权资产/1902累计折旧/1903减值准备) 与试算平衡表数核对，差额应为0', 'const tb = params.tbUnadjusted?.value ?? { cost: 0, dep: 0, impair: 0 }', None),
    ],
    'h8-1.adjudication-vs-detail': [
        ('H8-1 原值审定合计 与 H8-2 明细入账值合计 应一致', 'const adjTotal = adjudicationTotals.value.costAuditedTotal', None),
    ],
    'h8-2.initial-measurement': [
        ('租赁负债初始确认(H9) + 初始直接费用 − 租赁激励（CAS21第16条）', 'return safeNum(leaseLiability) + safeNum(directCost) - safeNum(incentive)', None),
    ],
    'h8-2.recalc-h8-detail-row': [
        ('原值期初 + (本期租入+重估调整+其他增) − (转租融资+转让待售+其他减)', 'const costIncUnadj = row.costIncLease + row.costIncReval + row.costIncOther', None),
    ],
    'h8-2.recalc-h8-detail-row-2': [
        ('期初审定=期初未审+期初调整；期末审定=期初审定+审定增−审定减', 'const costIncUnadj = row.costIncLease + row.costIncReval + row.costIncOther', None),
    ],
    'h8-2.contra-end-balance': [
        ('折旧期初 + (本期计提+其他增) − (转租融资+转让待售+其他减)（备抵）', 'return safeNum(begin) + safeNum(credit) - safeNum(debit)', None),
    ],
    'h8-2.contra-end-balance-2': [
        ('减值期初 + 计提 − 处置转出（备抵，CAS8不得转回）', 'return safeNum(begin) + safeNum(credit) - safeNum(debit)', None),
    ],
    'h8-2.net-value': [
        ('原值 − 累计折旧 − 减值准备', 'return safeNum(cost) - safeNum(accumulatedDepreciation) - safeNum(impairment)', None),
    ],
    'h8-2.cross-validation': [
        ('H8-2 明细审定期末(原值/折旧/减值/净额) 与 H8-1 审定合计核对', 'const map = allResponses.value', None),
    ],
    'h8-3.h83-adjustment-sync': [
        ('H8-3 分录中 1901 借方合计 − 贷方合计（账项调整AJE）', "const resp = allResponses.value.get('H8-3-rows')", None),
    ],
    'h8-3.h83-adjustment-sync-2': [
        ('H8-3 分录中 1902 借方合计 − 贷方合计（账项调整AJE）', "const resp = allResponses.value.get('H8-3-rows')", None),
    ],
    'h8-3.h83-adjustment-sync-3': [
        ('H8-3 报表调整类(RJE) 1901/1902 借贷净额', "const resp = allResponses.value.get('H8-3-rows')", None),
    ],
    'h8-3.h83-adjustment-sync-4': [
        ('按 1901/1902 科目净额同步至 H8-1 期末账项/报表调整列', "const resp = allResponses.value.get('H8-3-rows')", None),
    ],
    'h8-4.identified-asset': [
        ('物理可区分=是 ∧ 供应方实质性替换权=否 → 已识别资产=是（F11）', "if (!physicallyDistinct || !supplierSubstantiveSubstitution) return ''", None),
    ],
    'h8-4.lease-identification-conclusion': [
        ('已识别资产=是 ∧ 主导使用权=是 ∧ 几乎全部经济利益=是 → 合同为租赁或包含租赁（C21）', "return '待填写三要素后自动判定'", None),
    ],
    'h8-4.split-conclusion': [
        ('可单独获利=是 ∧ 与其他资产非高度依赖=是 → 构成单独租赁（C27）', "if (!canBenefitSeparately || !notHighlyDependent) return '待填写分拆条件后自动判定'", None),
    ],
    'h8-4.combine-conclusion': [
        ('一揽子商业目的/对价相互依赖/合起来构成单独租赁 任一为是 → 合并为一份合同（C36）', "return '待填写合并条件后自动判定'", None),
    ],
    'h8-4.term-within12': [
        ('考虑续租后≤12月 ∧ 续签后≤12月(F41) ∧ 不含购买选择权 → 属于短期租赁（C45，CAS21第32条）', "if (!termWithRenewalWithin12 || !renewContractWithin12) return ''", None),
    ],
    'h8-4.low-value-conclusion': [
        ('全新价值较低(如≤4万) ∧ 未/不预期转租 → 属于低价值资产租赁（C54，CAS21第32条）', "if (!lowValueWhenNew || !noSubleaseExpected) return '待填写低价值条件后自动判定'", None),
    ],
    'h8-5.lease-term-months': [
        ('不可撤销期间 + 续租选择权期间(合理确定行使) + 终止选择权期间(合理确定不行使)（CAS21第14-17条）', 'H8LeaseTermRecord,', None),
    ],
    'h8-5.reassessment-conclusion': [
        ('重大改良/重大定制化/相关经营决策 任一为是 → 应当重新评估租赁期(C29)', "if (majorImprovement === '是' || majorCustomization === '是' || relatedBusinessDecision === '是') {", None),
    ],
    'h8-6.initial-measurement': [
        ('租赁负债初始确认(H9) + 初始直接费用 − 租赁激励（CAS21第16条）', 'return safeNum(leaseLiability) + safeNum(directCost) - safeNum(incentive)', None),
    ],
    'h8-6.build-h86-amort-schedule': [
        ('实际利率法：期初余额×折现率=利息，期末余额=期初+利息−付款额', 'const initial = Number(input.leaseLiabilityInitial) || 0', None),
    ],
    'h8-6.build-h86-amort-schedule-2': [
        ('按年计量：年利率、期数=ceil(月/12)、年付款=月租金×12；按月计量：月利率=年利率/12、期数=月数', 'const initial = Number(input.leaseLiabilityInitial) || 0', None),
    ],
    'h8-7.derive-modification-type': [
        ('扩大范围∧对价相当单独价格→单独租赁；减少范围→范围减少；否则→其他变更（CAS21第28-30条）', 'expandsScope: H8YesNo,', None),
    ],
    'h8-7.lease-payments-pv': [
        ('Σ(每期付款额 × 折现系数)；折现系数=1/(1+r)^n', 'payments: Array<{ amount: number; periods: number }>,', None),
    ],
    'h8-7.liability-adjustment': [
        ('变更后付款额现值 − 变更日账面租赁负债（CAS21第29条）', 'return safeNum(newLiabilityPV) - safeNum(carryingLiability)', None),
    ],
    'h8-7.scope-reduction': [
        ('终止部分租赁负债 − 终止部分使用权资产净值（按减少比例分摊）', 'const ratio = Math.min(1, Math.max(0, safeNum(reductionRatio)))', None),
    ],
    'h8-7.remeasurement': [
        ('旧使用权资产 + 调整额（CAS21第28条）', 'return safeNum(oldROU) + safeNum(adjustment)', None),
    ],
    'h8-8.monthly-depreciation': [
        ('(原值 − 预计净残值) ÷ 折旧期', 'if (usefulLifeYears <= 0) return 0', ('calcStraightLine', 'audit-platform/frontend/src/components/workpaper/composables/useH1DepreciationEngine.ts')),
    ],
    'h8-8.period-depreciation': [
        ('本期折旧=月折旧×本期计提月数；累计折旧按起止日期分段计算', 'const lifeMonths = Math.max(Math.round(input.usefulLifeYears * 12), 0)', ('calcStraightLineTest', 'audit-platform/frontend/src/components/workpaper/composables/useH1DepreciationEngine.ts')),
    ],
    'h8-8.impairment-depreciation': [
        ('减值日前按原月折旧、减值日后按(账面−残值)÷剩余折旧期重算', 'const lifeMonths = base.usefulLifeMonths', ('calcWithImpairmentTest', 'audit-platform/frontend/src/components/workpaper/composables/useH1DepreciationEngine.ts')),
    ],
    'h8-8.h81-dep-reconcile': [
        ('H8-8 本期折旧合计 与 H8-1 累计折旧本期计提(贷方发生额) 核对', 'const provision = Number(_getRaw(H81_DEP_PROVISION_KEY)) || 0', None),
    ],
    'h8-9.allocation-total': [
        ('各费用项目(生产成本/制造费用/销售费用/管理费用/研发费用/其他)分配额求和', "const summary = _getResponseNum(allResponses.value, 'H8-9-alloc-total')", None),
    ],
    'h8-9.allocation-vs-depreciation': [
        ('H8-9 费用分配合计 应等于 H8-8 本期折旧合计(累计折旧贷方→费用借方闭环)', 'return _checkMatch(allocationTotal.value - depreciationTotal.value)', None),
    ],
    'h8-10.impairment-book-value': [
        ('使用权资产原值 − 累计折旧(不含减值准备)', 'return safeNum(cost) - safeNum(accumulatedDepreciation)', None),
    ],
    'h8-10.required-impairment': [
        ('max(账面价值② − 可收回金额⑤, 0)；无迹象为0', 'hasIndication = true,', None),
    ],
    'h8-10.impairment-supplement': [
        ('max(应计提⑥ − 已计提⑦, 0)（CAS8减值一经确认不得转回）', 'return Math.max(safeNum(required) - safeNum(alreadyProvided), 0)', None),
    ],
    'h8-10.impairment-over-provision': [
        ('max(已计提⑦ − 应计提⑥, 0)（仅提示调查，不得转回）', 'return Math.max(safeNum(alreadyProvided) - safeNum(required), 0)', None),
    ],
    'h8-10.reconcile-with-k11': [
        ('H8-10 本期补提⑧ 与 K11 资产减值损失(使用权资产行)核对', 'const h10Supplement = supplementTotal.value', None),
    ],
    'h8-10.validate-h8-impairment-prep': [
        ('有减值迹象行须填迹象说明且索引号含 H8-11，否则告警', 'const messages: string[] = []', None),
    ],
    'h8-11.resolve-h8-fair-value': [
        ('公允价值(销售协议价/活跃市场价/估计价) − 处置费用合计', 'return resolveFairValue(toH4FvShape(fv))', None),
    ],
    'h8-11.cost-of-equity': [
        ('无风险利率 + β×(市场收益率 − 无风险利率)', 'return rf + beta * (rm - rf)', ('calcCostOfEquity', 'audit-platform/frontend/src/components/workpaper/composables/h4RecoverableModel.ts')),
    ],
    'h8-11.wacc-after-tax': [
        ('(权益/(债务+权益))×Ke + (债务/(债务+权益))×Kd×(1−税率)', 'const total = totalDebt + totalEquity', ('calcWaccAfterTax', 'audit-platform/frontend/src/components/workpaper/composables/h4RecoverableModel.ts')),
    ],
    'h8-11.total-pv': [
        ('Σ(净现金流量 × 折现系数) + 终值现值', 'const recoverableAmount: ComputedRef<number> = computed(() =>', None),
    ],
    'h8-11.sync-checks': [
        ('H8-11 可收回金额 与 H8-10 各行可收回金额⑤核对', 'const map = options.allResponses.value', None),
    ],
    'h8-12.termination-gain-loss': [
        ('终止时点租赁负债余额 − 使用权资产净值（结果>0为收益，<0为损失）', 'return safeNum(liabilityBalance) - safeNum(rouNetValue)', None),
    ],
    'note.disclosure-auto-fill': [
        ('使用权资产原值 − 累计折旧 − 减值准备', 'const adj = adjudicationTotals.value', None),
    ],
    'note.recompute-derived-layers': [
        ('各层期末 = 期初 + 增加 − 减少（减值层由 H8-10 权威覆盖）', 'const byLayer = new Map(layers.map((l) => [l.layer, l]))', None),
    ],
    'h8-x.h8-vs-h9-linkage': [
        ('使用权资产初始计量 = 租赁负债初始确认(H9) + 初始直接费用 − 租赁激励（±1元容差，CAS21核心）', 'const h8Initial = h8InitialMeasurement.value', None),
    ],
    'h8-x.build-h8-h9-contract-variance': [
        ('逐合同：H8 入账值 − (H9 初始负债 + 直接费用 − 激励)，差额>1元列示', 'h8Rows: Array<Record<string, any>>,', None),
    ],
}

PIN_EXEMPT: dict[str, str] = {}

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_min=0.99, host_sheet_keys=_host_dispatch_keys(), read=_read,
)))



def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 程序表 / 无元数据覆盖的检查表等分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_h8_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为）：「H8↔H9联动」是宿主自带联动核对页签（无物理 sheet，页签名即键本身，解析器与宿主一致返回空串）。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h8_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h8_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H8 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h8.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
