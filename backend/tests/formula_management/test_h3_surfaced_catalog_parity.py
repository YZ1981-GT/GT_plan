"""H3 投资性房地产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h3.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h3_formula_instance.resolve_h3_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H3 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h3_formula_instance import resolve_h3_sheet_code
from app.services.formula_hub.h3_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H3_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH3FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    # 成本/公允两版组件都要进页面闭包（spec h-cycle-formula-second-tier-closure 波次 5，同 H7 样板）
    'H3-1': ('h3/core/H3TabAdjudicationCost.vue', 'h3/core/H3TabAdjudicationFair.vue'),
    'H3-2': ('h3/core/H3TabDetailCost.vue', 'h3/core/H3TabDetailFair.vue'),
    'H3-3': 'h3/core/H3TabAdjustment.vue',
    'H3-6': 'h3/inspection/H3TabTransferReview.vue',
    'H3-7': 'h3/depreciation/H3TabDepreciationNoImpair.vue',
    'H3-8': 'h3/fairvalue/H3TabFairValueReview.vue',
    'H3-10': 'h3/impairment/H3TabImpairment.vue',
    'H3-11': 'h3/impairment/H3TabRecoverable.vue',
    'H3-14': 'h3/rental/H3TabRentalIncome.vue',
    '附注上市': 'h3/core/H3TabDisclosureListed.vue',
    '附注国企': 'h3/core/H3TabDisclosureSoe.vue',
}
HOST = 'GtH3InvestmentProperty.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H3 无计算的表 → 理由（已迁 subject_guard_registry.H3_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H3_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H3 / 程序表 H3A；H3-4 / H3-5 / H3-9 无元数据覆盖，H3-12 / H3-13 检查表不进公式中心清单）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H3', 'H3-12', 'H3-13', 'H3-4', 'H3-5', 'H3-9', 'H3A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


_ORIG_SHEET_FILES = sk.sheet_files


def _sheet_files(cfg: sk.SubjectGuardConfig, sheet: str) -> frozenset[Path]:
    """骨架 sheet_files 的双版本扩展：SHEET_TAB 值为元组时每个入口都算闭包。"""
    entries = cfg.sheet_tab[sheet]
    if isinstance(entries, str):
        return _ORIG_SHEET_FILES(cfg, sheet)
    files = set()
    for entry in entries:
        files |= sk.closure(cfg.workpaper_dir, entry) | sk.closure(cfg.workpaper_dir, cfg.host, 1)
    return frozenset(files)


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h3FormulaSheets.ts"), "H3_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h3FormulaSheets.ts")
    start = text.index("{", text.index("H3_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h3SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H3_SHEET_LABEL_MAP"))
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

sk.sheet_files = _sheet_files  # 双计量模式：sheet 闭包含成本/公允两版组件

SUITE_CFG = sk.SubjectGuardConfig(
    subject="H3",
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
    'h3-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return unadj + aje + rje', None),
    ],
    'h3-1.net-value': [
        ('投资性房地产原值 − 累计折旧 − 减值准备', 'originalTotal.value.endBalance - depTotal.value.endBalance - impairTotal.value.endBalance', None),
    ],
    'h3-6.row-net-value': [
        ('投资性房地产原值 − 累计折旧 − 减值准备', 'return original - accumulatedDepreciation - impairmentProvision', 'calcNetValue'),
    ],
    'h3-1.fair-end-balance': [
        ('期初 + 增加 − 减少 + 公允价值变动损益', 'return begin + increase - decrease + transfer + fairChange', None),
    ],
    'h3-1.change-analysis': [
        ('期末审定 − 期初审定 /(期末−期初) ÷ 期初', 'return endFair - beginFair', None),
    ],
    'h3-1.cost-triangle-check': [
        ('期末 − (期初 + 增加 − 减少)', 'return end - (begin + increase - decrease + transfer)', None),
    ],
    'h3-1.is-balanced': [
        ('Σ 借方 = Σ 贷方', 'const totalDebit = entries.reduce((sum, e) => sum + e.debit, 0)', None),
    ],
    'h3-1.load-tb-data': [
        ('审定合计 − 试算平衡表数(1503/1504/1505)', 'if (!projectId.value) return', None),
    ],
    'h3-1.cross-validation-diff': [
        ('H3-2 明细期末合计 − H3-1 审定合计', "const h31 = getValue('H3-1-cost-original-rows')", None),
    ],
    'h3-1.h38-reconcile': [
        ('H3-1 公允审定 − H3-8 公允价值复核合计', 'const raw = getValue(ITEM_H38_ROWS)', None),
    ],
    'h3-1.h31-dep-reconcile': [
        ('H3-1 累计折旧本期计提 − H3-7 折旧测算合计', 'const h31 = readStored(H31_COST_DEP_ROWS_KEY)', None),
    ],
    'h3-2.use-h3-detail-cost': [
        ('原值/折旧/减值各区块 期末 = 期初 + 增加 − 减少', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h3-2.fair-end-balance': [
        ('期初 + 增加 − 减少 + 公允价值变动', 'return begin + increase - decrease + transfer + fairChange', None),
    ],
    'h3-2.net-value': [
        ('原值 − 累计折旧 − 减值准备', 'const netValue = costEnd - depEnd - impEnd', None),
    ],
    'h3-2.subtotal': [
        ('Σ 各明细行', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h3-3.adjustment-sync': [
        ('借方调整金额 − 贷方调整金额（1503/1504/1505 按科目归集）', 'totalAje: _sumMap(b.ajeGross) + _sumMap(b.ajeAccumDep) + _sumMap(b.ajeImpairment)', None),
    ],
    'h3-3.is-balanced': [
        ('Σ 借方 = Σ 贷方', 'const totalDebit = entries.reduce((sum, e) => sum + e.debit, 0)', None),
    ],
    'h3-6.conversion-amount': [
        ('成本模式按账面价值结转；公允模式差额计入公允价值变动损益/其他综合收益', 'return applyConversionRatio(netValue, ratioPercent)', None),
    ],
    'h3-8.h38-reconcile': [
        ('H3-8 公允价值合计 − H3-1 公允审定', 'const h31Total = _sumH31FairAudited(getValue(ITEM_H31_FAIR_ROWS))', None),
    ],
    'h3-10.recoverable-amount': [
        ('MAX(公允价值减处置费用净额, 预计未来现金流量现值)', 'row.recoverableAmount = Math.max(Number(row.fairValueLessDisposal) || 0, Number(row.dcfValue) || 0)', None),
    ],
    'h3-10.required-provision': [
        ('MAX(账面价值 − 可收回金额, 0)', 'row.recoverableAmount = Math.max(Number(row.fairValueLessDisposal) || 0, Number(row.dcfValue) || 0)', None),
    ],
    'h3-10.dcf-sync-checks': [
        ('H3-10 ④DCF/⑤可收回 − H3-11 资产组测算值', "const groupByName = new Map(groups.value.map((g) => [(g.name || g.fvDisposal.assetName || '').trim(), g]))", None),
    ],
    'h3-10.k11-reconcile': [
        ('H3-10 本期补提 − K11 投资性房地产减值损失', 'h10Supplement: 0,', None),
    ],
    'h3-11.dcf-present-value': [
        ('Σ(现金流/(1+r)^t) + 终值现值；税后 WACC 折现', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h3-14.use-h3-rental-income': [
        ('租赁月数 × 月租金', 'allResponses: Ref<Map<string, ChecklistItem>>', None),
    ],
    'h3-14.d43-reconcile': [
        ('H3-14 已计租金 − D4-3 其他业务收入(投房租金)', 'const h3BookedTotal = contractSummary.value.bookedTotal', None),
    ],
    'h3-14.pl-reconcile': [
        ('H3-14 租金合计 − 试算平衡表 6051 其他业务收入', 'const h3BookedTotal = contractSummary.value.bookedTotal', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h3_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H3 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h3_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h3_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H3 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h3.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
