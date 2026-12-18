# -*- coding: utf-8 -*-
"""G1 交易性金融资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G1 的数据表。

科目专有判据：
- 页签解析 ``g1_formula_instance.resolve_g1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G1 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G1_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g1_formula_instance import resolve_g1_sheet_code
from app.services.formula_hub.g1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG1TraFinFormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G1A': 'shared/CycleTabProcedure.vue',
    'G1-1': 'g1-trading-financial-assets/core/G1TabAdjudication.vue',
    'G1-2': 'g1-trading-financial-assets/core/G1TabDetail.vue',
    'G1-3': 'g1-trading-financial-assets/core/G1TabAdjustment.vue',
    'G1-4': 'g1-trading-financial-assets/inspection/G1TabInventory.vue',
    'G1-5': 'g1-trading-financial-assets/inspection/G1TabIncomeCalc.vue',
    'G1-6': 'g1-trading-financial-assets/valuation/G1TabFairValueTest.vue',
    'G1-7': 'g1-trading-financial-assets/valuation/G1TabLevel3Reconciliation.vue',
    'G1-8': 'g1-trading-financial-assets/classification/G1TabBusinessModel.vue',
    'G1-9': 'g1-trading-financial-assets/classification/G1TabClassification.vue',
    'G1-10': 'g1-trading-financial-assets/classification/G1TabContractCashflow.vue',
    'G1-11': 'g1-trading-financial-assets/inspection/G1TabSecuritiesCount.vue',
    'G1-12': 'g1-trading-financial-assets/inspection/G1TabCountReconciliation.vue',
    'G1-13': 'g1-trading-financial-assets/inspection/G1TabVoucherCheck.vue',
    'G1-14': 'g1-trading-financial-assets/inspection/G1TabDerivativeCheck.vue',
    '附注上市': 'g1-trading-financial-assets/core/G1TabDisclosureListed.vue',
    '附注国企': 'g1-trading-financial-assets/core/G1TabDisclosureSOE.vue',
}
HOST = 'GtG1TradingFinancialAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G1 无计算的表 → 理由（已迁 subject_guard_registry.G1_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G1_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G1",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    # G1-9（分类检查）/G1-14（衍生工具核查）页面闭包仅引用 parseNum 做数值清洗（转 number），
    # 无派生公式——spec g-cycle 波次 1 修订：纯清洗工具不作为「无计算」证伪命中。
    no_computation_tool_symbols=frozenset({'parseNum'}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g1-1.audited-amount': [('未审数 + 账项调整(AJE)', 'const q = quantity < 0 ? 0 : quantity', None)],
    'g1-1.carrying-merge': [('投资成本审定 + 累计公允价值变动审定（同分类同品种）', 'debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void', None)],
    'g1-1.change-amount': [('期末审定 − 期初审定', 'return current - prior', None)],
    'g1-1.change-rate': [('(期末审定 − 期初审定) ÷ 期初审定', "export function calcChangeRate(prior: number, current: number): number | '' | 'N/A' {", None)],
    'g1-1.leaf-keys-for-class': [('Σ 各品种叶子（成本/FV/账面各分类小计与总小计）', 'return G1_ADJ_ASSETS.map((a) => `${section}-${classKey}-${a.key}`)', None)],
    'g1-1.over': [('carrying 小计 − 减:超过一年到期的部分', 'return G1_ADJUDICATION_ITEMS.map((d) => byKey.get(d.rowKey)!).filter(Boolean)', None)],
    'g1-1.trial-balance-diff': [('账面余额合计（审定） − 试算平衡表数', '() => totalRow.value.closingAudited - trialBalanceAmount.value,', None)],
    'g1-2.closing-quantity': [('期初 + 买入 − 卖出（不为负）', 'const v = opening + buy - sell', None)],
    'g1-3.voucher-balance-check': [('Σ 借方金额 = Σ 贷方金额', 'Math.abs(balanceDiff.value) < BALANCE_TOLERANCE', None)],
    'g1-4.inventory-diff': [('账面结存 − 库存 − 外部证据', 'return {\n    diffQuantity: bookQty - stockQty - ext.quanti', None)],
    'g1-5.accrued-days': [('截止日 − 起始日（日历日差）', 'const diff = end.getTime() - start.getTime()', None)],
    'g1-5.interest-by-basis': [('本金 × 年化利率% ÷ 100 × 天数 ÷ 基数(365/360)', 'if (principal < 0 || days < 0 || basis <= 0) return 0', None)],
    'g1-5.realized-gain': [('(处置对价 − 成本) − 交易费用', 'return proceeds - cost', None)],
    'g1-6.fair-value': [('数量 × 单位公允价值（数量<0 记 0）', 'const q = quantity < 0 ? 0 : quantity', None)],
    'g1-6.level1-diff': [('数量 × 活跃市场报价 − 账面价值', 'return calcFairValue(quantity, quote) - bookValue', None)],
    'g1-7.level3-closing': [('期初 + 转入 − 转出 + 公允变动 + 投资收益 + 买入 + 发行 − 卖出 − 结算', '+ parseNum(r.investmentIncome)\n    + parseNum(r.purchase)', None)],
    'g1-11.count-diff': [('盘点实存 − 账面数量', 'return counted - booked', None)],
    'g1-11.count-total': [('单位面值 × 盘点数量（保留 2 位）', 'return Math.round(parseNum(faceValue) * parseNum(quantity) * 100) / 100', ('calcCountTotal', 'audit-platform/frontend/src/components/workpaper/composables/useG1SecuritiesCount.ts'))],
    'g1-12.face-total': [('单位面值 × 数量（保留 2 位）', 'return Math.round(parseNum(faceValue) * parseNum(quantity) * 100) / 100', None)],
    'g1-12.reconciliation': [('盘点日实存 − 增加 + 减少', 'return countDayBalance - increase + decrease', None)],
    'g1-13.inspection-ratio': [('样本金额 ÷ 总体金额（总体为 0 不算，避免除零）', 'return parseNum(sampleAmount) / pop', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '完整Excel'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g1FormulaSheets.ts"), "G1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
)))


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g1FormulaSheets.ts")
    start = text.index("{", text.index("G1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G1_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*(?:'([^']+)'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_g1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g1_sheet_code(label) for key, label in labels.items()
             if resolve_g1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G1 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        pytest.skip("键清单夹具待任务 3.5 真库现扫刷新后填充")
        return
    for b in BINDINGS:
        assert any(ln.startswith(f"{b.item}:{b.row}:{b.field}") for ln in keys), \
            f"{b.meta_id} 绑定的键 {b.item}:{b.row}:{b.field} 不在键清单夹具"
