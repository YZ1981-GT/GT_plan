"""H4 工程物资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；已接 :func:`subject_guard_suite.standard_suite`（spec h-cycle-formula-second-tier-closure
波次 5），本文件只留 H4 数据表（页签清单 / PIN / 绑定）与科目专有判据。

科目专有判据：
- 页签解析 ``h4_formula_instance.resolve_h4_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H4 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h4_formula_instance import resolve_h4_sheet_code
from app.services.formula_hub.h4_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H4_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH4FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H4-1': 'h4/core/H4TabAdjudication.vue',
    'H4-2': 'h4/core/H4TabDetail.vue',
    'H4-3': 'h4/core/H4TabAdjustment.vue',
    'H4-4': 'h4/inspection/H4TabAdditionCheck.vue',
    'H4-5': 'h4/inspection/H4TabDisposalCheck.vue',
    'H4-7': 'h4/impairment/H4TabImpairment.vue',
    'H4-8': 'h4/impairment/H4TabRecoverable.vue',
    '附注上市': 'h4/core/H4TabDisclosureListed.vue',
    '附注国企': 'h4/core/H4TabDisclosureSoe.vue',
}
HOST = 'GtH4EngineeringMaterials.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H4 无计算的表 → 理由（已迁 subject_guard_registry.H4_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H4_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H4 / 程序表 H4A；H4-6A / H4-6 / H4-6B 监盘三件套与 H4-9 关联交易不进公式中心清单）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H4', 'H4-6', 'H4-6A', 'H4-6B', 'H4-9', 'H4A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h4FormulaSheets.ts"), "H4_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h4FormulaSheets.ts")
    start = text.index("{", text.index("H4_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h4SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H4_SHEET_LABEL_MAP"))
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
    subject="H4",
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
    'h4-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return unadj + aje + rje', None),
    ],
    'h4-1.asset-end-balance': [
        ('期初余额 + 借方发生 − 贷方发生', 'return begin + debit - credit', None),
    ],
    'h4-1.net-value': [
        ('工程物资原值审定 − 减值准备审定', 'const endUnadj = (o?.endUnadjusted ?? 0) - (i?.endUnadjusted ?? 0)', None),
    ],
    'h4-1.h4-change-rate': [
        ('期末审定 − 期初审定 /(期末−期初) ÷ 期初', 'if (beginAudited === 0 && change === 0) return 0', None),
    ],
    'h4-1.net-identity-check': [
        ('净值 − (原值审定 − 减值审定)', 'wpId: Ref<string>', None),
    ],
    'h4-1.tb-check': [
        ('审定合计 − 试算平衡表数(1605)', 'const unadjustedVsTbDiff = computed(', None),
    ],
    'h4-1.report-check': [
        ('(工程物资净值 + 在建工程) − 报表数', 'const emEnd = netTotalRow.value.endAudited', None),
    ],
    'h4-1.adjudication-vs-detail': [
        ('H4-1 审定合计 − H4-2 明细期末合计', 'const adjTotal = adjudicationTotals.value.adjudicatedTotal', None),
    ],
    'h4-2.asset-end-balance': [
        ('期初 + 本期入库(借) − 本期减少(贷)', 'return begin + debit - credit', None),
    ],
    'h4-2.increase-decrease-subtotal': [
        ('Σ 本期入库 / Σ 本期减少', 'const increaseSubtotal = row.purchaseAmount + row.otherIncrease', None),
    ],
    'h4-2.unit-price': [
        ('金额 ÷ 数量（数量为 0 防除零返 0）', 'const qty = Number(quantity) || 0', None),
    ],
    'h4-2.net-value': [
        ('原值 − 减值准备', 'return (Number(originalCost) || 0) - (Number(impairment) || 0)', None),
    ],
    'h4-2.audited-end': [
        ('审定期初 + 审定入库 − 审定减少', 'const increaseSubtotal = row.purchaseAmount + row.otherIncrease', None),
    ],
    'h4-2.net-value-check': [
        ('明细净值合计 − 审定净值', 'const increaseSubtotal = row.purchaseAmount + row.otherIncrease', None),
    ],
    'h4-2.category-subtotals': [
        ('按类别 Σ 各明细行', 'const map = new Map<string, H4CategorySubtotal>()', None),
    ],
    'h4-3.adjustment-net': [
        ('借方调整金额 − 贷方调整金额（减值段取反）', 'const detailRows = computed<H4DetailRowRaw[]>(() => {', None),
    ],
    'h4-4.coverage-rate': [
        ('已检查金额 ÷ 本期增加合计 × 100%', 'if (population <= 0) return 0', None),
    ],
    'h4-4.invoice-diff': [
        ('|账面金额 − 发票金额| > 阈值', 'return Math.round((_num(row.amount) - _num(row.invoiceAmount)) * 100) / 100', None),
    ],
    'h4-4.increase-reconcile': [
        ('样本增加合计 − H4-2 借方发生', 'rows: H4AdditionCheckRow[],', None),
    ],
    'h4-5.disposal-net-pl': [
        ('原值 − 减值 / 处置收入 − 净值 − 费用', "const method = normalizeDisposalMethod(row.disposalMethod || row.reason || '')", None),
    ],
    'h4-5.coverage-rate': [
        ('样本减少金额 ÷ 本期减少合计 × 100%', 'if (population <= 0) return 0', None),
    ],
    'h4-5.decrease-reconcile': [
        ('样本减少合计 − H4-2 贷方发生', 'rows: H4DisposalCheckRow[],', None),
    ],
    'h4-7.recoverable-amount': [
        ('MAX(公允价值减处置费用净额③, 预计未来现金流量现值④)', 'return Math.max(Number(fairValueNet) || 0, Number(pvCashFlows) || 0)', None),
    ],
    'h4-7.required-provision': [
        ('MAX(账面价值② − 可收回金额⑤, 0)', 'return Math.max((Number(bookValue) || 0) - (Number(recoverableAmount) || 0), 0)', None),
    ],
    'h4-7.top-up-provision': [
        ('MAX(应计提⑥ − 已计提⑦, 0)', '}): Array<Record<string, any>> {', None),
    ],
    'h4-7.impairment-reconcile': [
        ('H4-7 应计提合计 − H4-1 减值审定', "if (row.hasSign === '否') {", None),
    ],
    'h4-8.fair-value-net': [
        ('公允价值(优先级取值) − 处置费用', 'wpId: Ref<string>', None),
    ],
    'h4-8.cost-of-equity': [
        ('CAPM + WACC + 税前还原', 'const total = totalDebt + totalEquity', None),
    ],
    'h4-8.recoverable-amount': [
        ('MAX(公允净额, DCF 总现值)', 'return Math.max(Number(fairValueNet) || 0, Number(pvCashFlows) || 0)', None),
    ],
    'h4-8.implicit-impairment': [
        ('MAX(账面 − 可收回, 0)', 'wpId: Ref<string>', None),
    ],
    'h4-8.recoverable-sync-check': [
        ('H4-8 可收回 − H4-7 ⑤可收回', 'h47: { fairValueNet: number; pvCashFlows: number; recoverableAmount: number; hasSign: string },', None),
    ],
    'h4-note.net-value': [
        ('原值 − 减值准备', 'const g = h4ListedMaterialsGross(rows)', None),
    ],
    'h4-note.disclosure-reconcile': [
        ('附注合计 − H4-1 审定合计', 'noteText.value = opts.disclosure.significantNoteDraft.value', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h4_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H4 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h4_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h4_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H4 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h4.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
