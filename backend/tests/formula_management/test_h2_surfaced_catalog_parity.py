"""H2 在建工程公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h2_formula_instance.resolve_h2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H2 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h2_formula_instance import resolve_h2_sheet_code
from app.services.formula_hub.h2_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H2_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH2FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H2-1': 'h2/core/H2TabAdjudication.vue',
    'H2-2': 'h2/core/H2TabDetail.vue',
    'H2-5': 'h2/inspection/H2TabTransferCheck.vue',
    'H2-8': 'h2/inspection/H2TabAdditionCheck.vue',
    'H2-9': 'h2/inspection/H2TabDecreaseCheck.vue',
    'H2-10': 'h2/interest/H2TabInterestCapNoBorrow.vue',
    'H2-11': 'h2/interest/H2TabInterestCapWithBorrow.vue',
    'H2-15': 'h2/impairment/H2TabImpairment.vue',
    '附注上市': 'h2/core/H2TabDisclosureListed.vue',
    '附注国企': 'h2/core/H2TabDisclosureSoe.vue',
}
HOST = 'GtH2ConstructionInProgress.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H2 无计算的表 → 理由（已迁 subject_guard_registry.H2_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H2_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H2 / 程序表 H2A；H2-3 / H2-4 / H2-6 / H2-7 无元数据覆盖，H2-12~H2-14 监盘三件套与 H2-16 / H2-17 检查表不进公式中心清单）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H2', 'H2-12', 'H2-13', 'H2-14', 'H2-16', 'H2-17', 'H2-3', 'H2-4', 'H2-6', 'H2-7', 'H2A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h2FormulaSheets.ts"), "H2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h2FormulaSheets.ts")
    start = text.index("{", text.index("H2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H2_SHEET_LABEL_MAP"))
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
    subject="H2",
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
    'h2-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return unadj + ajeOrAdj + rje', None),
    ],
    'h2-1.net-rows': [
        ('在建工程原值 − 减值准备', 'const impairByName = new Map<string, H2AdjudicationRow>()', None),
    ],
    'h2-1.change-rate-threshold': [
        ('期末审定 − 期初审定 /(期末−期初) ÷ 期初', 'const EMPTY_NOTES: H2QualitativeNotes = {', None),
    ],
    'h2-1.net-identity-diff': [
        ('净值 − (原值审定 − 减值审定)', 'const expected =', None),
    ],
    'h2-1.triangle-errors': [
        ('期末 − (期初 + 增加 − 转固 − 减少)', 'const h2Rows = _parseH22Rows()', None),
    ],
    'h2-1.tb-compare-rows': [
        ('审定合计 − 试算平衡表数(1604 在建工程 / 1605 工程物资)', 'const cipAudited = costTotalRow.value.endAudited', None),
    ],
    'h2-1.detail-diff': [
        ('H2-1 审定合计 − H2-2 明细期末合计', '() => costTotalRow.value.endAudited - (h22Totals.value.endAudited || 0),', None),
    ],
    'h2-1.transfer-diff': [
        ('H2-1 转固合计 − H2-5 转固检查合计', 'const h22 = h22Totals.value.transfer', None),
    ],
    'h2-2.cip-end-balance': [
        ('期初 + 本期增加 − 转固 − 其他减少', 'return begin + increase - decrease - transfer', None),
    ],
    'h2-2.end-audited': [
        ('期末未审 + 账项调整', 'row.increaseTotal =', None),
    ],
    'h2-2.capitalized-interest-end': [
        ('期初资本化利息 + 本期资本化利息', 'row.increaseTotal =', None),
    ],
    'h2-2.completion-rate': [
        ('累计投入 ÷ 预算总投资 × 100%', 'if (budget === 0) return null', None),
    ],
    'h2-2.subtotal': [
        ('Σ 各项目行', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h2-2.cross-validation-h1': [
        ('H2-2 期末合计 − H2-1 审定合计', 'h1Total: number', None),
    ],
    'h2-5.net-value': [
        ('转固资产原值 − 减值准备', 'row.cipNet = row.cipOriginal - row.impairment', None),
    ],
    'h2-5.transfer-condition': [
        ('实体建造完成/主要支出发生/试运行正常等五条件', 'return conditions.every(c => c === true)', None),
    ],
    'h2-5.overdue-days': [
        ('资产负债表日 − 达到预定可使用状态日', 'const actual = new Date(actualDate)', None),
    ],
    'h2-5.h1-transfer-reconcile': [
        ('H2 转固金额 − H1 固定资产本期在建工程转入入账', 'buildH2H1TransferReconcile(transferTotal.value, h1RecordedTotal.value),', None),
    ],
    'h2-8.coverage-rate': [
        ('已检查金额 ÷ 本期增加合计 × 100%', 'if (v == null || Number.isNaN(Number(v))) return true', None),
    ],
    'h2-8.needs': [
        ('缺合同/发票/验收单/付款凭证 → 异常', "isIneffective(conc) ||", None),
    ],
    'h2-9.coverage-rate': [
        ('样本金额 ÷ 本期减少合计 × 100%', 'const pop = samplingParams.value.populationAmount', None),
    ],
    'h2-9.settlement-aje': [
        ('决算差异分录 借 1601 固定资产 / 贷 1604 在建工程', '}): Array<{', None),
    ],
    'h2-10.monthly-weighted-exp-chain': [
        ('半月平均法：Σ(每笔支出 × 占用月数/期间月数)', 'deductSpecialLoan = false,', None),
    ],
    'h2-10.cap-rate-from-actual-interest': [
        ('所占用一般借款利息 ÷ 一般借款本金加权平均', 'let interestSum = 0', None),
    ],
    'h2-10.general-loan-supp': [
        ('累计资产支出加权平均超过专门借款部分 × 加权资本化率', 'if (excessWeightedExp <= 0 || generalCapRate === 0) return 0', None),
    ],
    'h2-10.total-cap-with-borrow': [
        ('专门借款资本化 + 一般借款资本化', 'return specialCap + generalSupp', None),
    ],
    'h2-10.cap-diff-rate': [
        ('(测算资本化 − 账面资本化) ÷ 账面资本化', 'if (Math.abs(totalCap) < 1e-9) return null', None),
    ],
    'h2-10.exceeds-interest-ceiling': [
        ('累计资本化利息 ≤ 当期实际发生利息', 'capAmountNoBorrow.value > totalInterestNoBorrow.value + 0.005,', None),
    ],
    'h2-11.special-loan-cap': [
        ('MAX(0, 专门借款当期利息 − 闲置资金存款收益/投资收益)', 'return Math.max(0, interest - idleIncome)', None),
    ],
    'h2-11.excess-weighted-exp': [
        ('累计资产支出加权平均 − 专门借款本金', 'return Math.max(0, weightedExp - specialLoanAmount)', None),
    ],
    'h2-15.recoverable-amount': [
        ('MAX(公允价值减处置费用净额, 预计未来现金流量现值)', "if (row.hasSign === '否') {", None),
    ],
    'h2-15.recalc-calc-row': [
        ('MAX(账面价值 − 可收回金额, 0)', "if (row.hasSign === '否') {", None),
    ],
    'h2-15.supplement-rows': [
        ('MAX(应计提 − 已计提, 0)', 'calcRows.value.filter(r => r.periodAdjustment > 0.005),', None),
    ],
    'h2-15.cost-of-equity': [
        ('CAPM + 税后 WACC + 税前还原', 'return rf + beta * (rm - rf)', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H2 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H2 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
