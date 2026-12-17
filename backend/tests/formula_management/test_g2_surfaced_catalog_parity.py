# -*- coding: utf-8 -*-
"""G2 应收利息公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G2 的数据表。

科目专有判据：
- 页签解析 ``g2_formula_instance.resolve_g2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G2 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G2_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.g2_formula_instance import resolve_g2_sheet_code
from app.services.formula_hub.g2_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G2_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG2IntRecFormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G2A': 'shared/CycleTabProcedure.vue',
    'G2-1': 'g2-interest-receivable/G2TabAdjudication.vue',
    'G2-2': 'g2-interest-receivable/G2TabDetail.vue',
    'G2-3': 'g2-interest-receivable/G2TabBadDebtDetail.vue',
    'G2-4': 'g2-interest-receivable/G2TabAdjustment.vue',
    'G2-5': 'g2-interest-receivable/G2TabInterestCalc.vue',
    'G2-6': 'g2-interest-receivable/G2TabOverdueCheck.vue',
    'G2-7': 'g2-interest-receivable/G2TabBadDebtDetail.vue',
    'G2-ECL': 'g2-interest-receivable/G2TabECLCalc.vue',
    'G2-8': 'g2-interest-receivable/G2TabVoucherCheck.vue',
    '附注上市': 'g2-interest-receivable/G2TabDisclosureListed.vue',
    '附注国企': 'g2-interest-receivable/G2TabDisclosureSOE.vue',
}
HOST = 'GtG2InterestReceivable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G2 无计算的表 → 理由（已迁 subject_guard_registry.G2_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G2_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G2",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g2-1.audited-amount': [('未审数 + 账项调整', 'if (ead < 0 || pd < 0 || lgd < 0) return 0', None)],
    'g2-1.change-amount': [('期末审定 − 期初审定；变动额 ÷ 期初审定', 'return current - prior', None)],
    'g2-1.has-variance-highlight': [('净值审定合计 − 试算平衡表数(1132)', 'const hasVarianceHighlight: ComputedRef<boolean> = computed(', None)],
    'g2-1.leaf-keys-for-section': [('Σ 该 section 叶子（单项/组合）', 'return G2_ADJ_METHODS.map((m) => `${section}-${m.key}`)', None)],
    'g2-1.net-value': [('原值小计 − 坏账准备小计', 'const byKey = new Map<string, G2AdjudicationRow>()', None)],
    'g2-2.accrued-days': [('截止日 − 起始日', 'const diff = end.getTime() - start.getTime()', None)],
    'g2-2.debit-balance': [('期初 + 借方 − 贷方', 'return opening + debit - credit', None)],
    'g2-2.interest365': [('面值 × 利率% ÷ 100 × 天数 ÷ 365', 'if (principal < 0 || days < 0) return 0', None)],
    'g2-2.net-receivable': [('应计利息 − 已收利息', 'return accrued - received', None)],
    'g2-3.ecl-difference': [('应计提 − 账面坏账准备', 'return expectedProvision - bookBalance', None)],
    'g2-3.expected-provision': [('审定余额 × 损失率', 'return balance * lossRate', None)],
    'g2-4.is-debit-credit-balanced': [('Σ 借方金额 = Σ 贷方金额', 'const d = debits.reduce((s, v) => s + v, 0)', None)],
    'g2-5.interest365': [('面值 × 利率% ÷ 100 × 天数 ÷ 365', 'if (principal < 0 || days < 0) return 0', None)],
    'g2-7.determine-stage': [('已减值→阶段3；信用风险显著增加→阶段2；否则→阶段1', 'const d = debits.reduce((s, v) => s + v, 0)', None)],
    'g2-7.ecl': [('EAD × PD × LGD', 'if (ead < 0 || pd < 0 || lgd < 0) return 0', None)],
    'g2-7.ecl-variance': [('测算 ECL − 企业计提', 'return calculatedECL - companyProvision', None)],
    'g2-7.overdue-days': [('MAX(0, 当前日 − 约定到期日)', 'return days !== null && days > 0 ? days : 0', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset({'G2-ECL'})
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '完整Excel'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'G2-ECL', '附注国企'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g2FormulaSheets.ts"), "G2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g2FormulaSheets.ts")
    start = text.index("{", text.index("G2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G2_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*(?:'([^']+)'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 完整Excel / 参考材料等不挂公式的分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_g2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为，不回自己键）：
    - G2-ECL：默认名「坏账准备测算（预期信用损失）G2-ECL」无 G2-数字 编码形态，宿主 extractG2SheetCode 同样返回空串
    - 附注国企：默认名「附注披露信息（国有企业）」不中「附注.*(国企|国有)」正则（前端同款），落附注兜底解析成附注上市
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_g2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 G2 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
