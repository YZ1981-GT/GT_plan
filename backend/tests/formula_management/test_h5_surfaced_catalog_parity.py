"""H5 油气资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h5_formula_instance.resolve_h5_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H5 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h5_formula_instance import resolve_h5_sheet_code
from app.services.formula_hub.h5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H5_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH5FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H5-1': 'h5/core/H5TabAdjudication.vue',
    'H5-2': 'h5/core/H5TabDetail.vue',
    'H5-6': 'h5/core/H5TabAnalysis.vue',
    'H5-12': 'h5/depletion/H5TabDepletionNoImpair.vue',
    'H5-13': 'h5/depletion/H5TabDepletionAlloc.vue',
    'H5-14': 'h5/impairment/H5TabImpairment.vue',
}
HOST = 'GtH5OilGasAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H5 无计算的表 → 理由（已迁 subject_guard_registry.H5_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H5_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H5 / 程序表 H5A；H5-3~H5-5 检查表、H5-7~H5-11 监盘 / 折耗分配检查、H5-15~H5-19 检查表不进公式中心清单）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H5', 'H5-10', 'H5-11', 'H5-15', 'H5-16', 'H5-17', 'H5-18', 'H5-19', 'H5-3', 'H5-4', 'H5-5', 'H5-7', 'H5-8', 'H5-9', 'H5A', '附注上市', '附注国企'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h5FormulaSheets.ts"), "H5_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h5FormulaSheets.ts")
    start = text.index("{", text.index("H5_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h5SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H5_SHEET_LABEL_MAP"))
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
    subject="H5",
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
    'h5-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return safe(unadj) + safe(aje) + safe(rje)', None),
    ],
    'h5-1.asset-end-balance': [
        ('期初余额 + 借方发生 − 贷方发生', 'return safe(begin) + safe(debit) - safe(credit)', None),
    ],
    'h5-1.contra-end-balance': [
        ('期初余额 + 贷方发生(计提) − 借方发生(转销)', 'return safe(begin) + safe(credit) - safe(debit)', None),
    ],
    'h5-1.net-value': [
        ('原值 − 累计折耗 − 减值准备', 'return safe(cost) - safe(accDepletion) - safe(impairment)', None),
    ],
    'h5-1.subtotal': [
        ('Σ 区块内明细行', 'if (!arr || arr.length === 0) return 0', None),
    ],
    'h5-1.triangle-check': [
        ('期末 − (期初 + 增加 − 减少)', 'return safe(end) - (safe(begin) + safe(increase) - safe(decrease))', None),
    ],
    'h5-1.adjudication-vs-detail': [
        ('H5-1 审定合计 − H5-2 明细期末合计', 'const costDiff = costSubtotal.value.audited - costFromDetail', None),
    ],
    'h5-2.asset-end-balance': [
        ('期初 + 本期增加 − 本期减少', 'return safe(begin) + safe(debit) - safe(credit)', None),
    ],
    'h5-2.contra-end-balance': [
        ('期初 + 本期计提 − 本期转回/转销', 'return safe(begin) + safe(credit) - safe(debit)', None),
    ],
    'h5-2.net-value': [
        ('原值 − 累计折耗 − 减值准备', 'return safe(cost) - safe(accDepletion) - safe(impairment)', None),
    ],
    'h5-2.subtotal': [
        ('Σ 各明细行', 'if (!arr || arr.length === 0) return 0', None),
    ],
    'h5-2.adjudication-vs-detail': [
        ('H5-2 期末合计 − H5-1 审定合计', 'costDiff: (subtotalRow.value.originalCostEnd ?? 0) - costFromAdj', None),
    ],
    'h5-6.change-rate': [
        ('(本期 − 上期) ÷ 上期 / 本期折耗 ÷ 原值', 'const p = safe(prior)', None),
    ],
    'h5-6.material-change-flag': [
        ('|变动率| > 30% → 异常项须说明', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h5-12.remaining-reserves': [
        ('预计总储量 − 累计产量', 'return safe(totalReserves) - safe(accProduction)', None),
    ],
    'h5-12.unit-depletion': [
        ('(原值 − 预计净残值) × 当期产量 ÷ 剩余可采储量', 'const r = safe(reserves)', None),
    ],
    'h5-12.depletion-after-impairment': [
        ('(减值后账面 − 残值) × 当期产量 ÷ 剩余可采储量', 'const rr = safe(remainReserves)', None),
    ],
    'h5-12.depletion-cap': [
        ('累计折耗 ≤ 原值 − 预计净残值', 'return safe(cost) - safe(salvage) - safe(accDepletion)', None),
    ],
    'h5-12.depletion-rate': [
        ('本期折耗 ÷ 原值 × 100%', 'const c = safe(cost)', None),
    ],
    'h5-12.subtotal': [
        ('Σ 各资产本期折耗', 'if (!arr || arr.length === 0) return 0', None),
    ],
    'h5-12.depletion-reconcile': [
        ('H5-12 本期折耗合计 − H5-1 累计折耗本期贷方发生',
         'const diff = totalCurrentDepletion.value - adjDepletionCredit', None),
    ],
    'h5-13.alloc-total': [
        ('Σ 各费用科目分配额', 'const total = totalCurrentDepletion.value', None),
    ],
    'h5-13.alloc-reconcile': [
        ('H5-13 分配合计 − H5-12 本期折耗合计', 'const total = totalCurrentDepletion.value', None),
    ],
    'h5-14.recoverable-amount': [
        ('MAX(公允价值减处置费用净额, 预计未来现金流量现值)', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h5-14.required-provision': [
        ('MAX(账面价值 − 可收回金额, 0)', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h5-14.top-up-provision': [
        ('MAX(应计提 − 已计提, 0)', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h5-14.impairment-reconcile': [
        ('H5-14 应计提 − H5-1 减值审定', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h5_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H5 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h5_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h5_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H5 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h5.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
