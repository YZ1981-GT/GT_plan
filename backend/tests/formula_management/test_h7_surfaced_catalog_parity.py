"""H7 生产性生物资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h7.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h7_formula_instance.resolve_h7_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H7 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h7_formula_instance import resolve_h7_sheet_code
from app.services.formula_hub.h7_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H7_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH7FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    # H7-1 / H7-2 是双计量模式共用分发键：宿主 defineAsyncComponent 动态 import 不进静态闭包，
    # 成本/公允两版组件都要进页面闭包（spec h-cycle-formula-second-tier-closure 波次 5）
    'H7-1': ('h7/core/H7TabAdjudicationCost.vue', 'h7/core/H7TabAdjudicationFair.vue'),
    'H7-2': ('h7/core/H7TabDetailCost.vue', 'h7/core/H7TabDetailFair.vue'),
    'H7-11': 'h7/depreciation/H7TabDepreciationNoImpair.vue',
    'H7-14': 'h7/inspection/H7TabTransferReview.vue',
}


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
HOST = 'GtH7BiologicalAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H7 无计算的表 → 理由（已迁 subject_guard_registry.H7_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H7_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H7 / 程序表 H7A；H7-3~H7-10 检查与监盘表、H7-12 / H7-13 折旧分配与公允复核、H7-15~H7-17 减值与检查表不进公式中心清单）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H7', 'H7-10', 'H7-12', 'H7-13', 'H7-15', 'H7-16', 'H7-17', 'H7-3', 'H7-4', 'H7-5', 'H7-6', 'H7-7', 'H7-8', 'H7-9', 'H7A', '附注上市', '附注国企'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h7FormulaSheets.ts"), "H7_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h7FormulaSheets.ts")
    start = text.index("{", text.index("H7_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h7SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H7_SHEET_LABEL_MAP"))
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
    subject="H7",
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
    'h7-1.audited-amount': [
        ('审定数 = 未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'function auditedOf(r: AdjRow): number { return num(r.unadjusted) + num(r.aje) + num(r.rje) }', ('auditedOf', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabAdjudicationCost.vue')),
    ],
    'h7-1.asset-end-balance': [
        ('原值期末余额 = 期初 + 借方发生 - 贷方发生（1621借方/资产类）', 'function assetEnd(r: AdjRow): number { return num(r.begin) + num(r.debit) - num(r.credit) }', ('assetEnd', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabAdjudicationCost.vue')),
    ],
    'h7-1.contra-end-balance': [
        ('累计折旧期末余额 = 期初 + 贷方发生 - 借方发生（累计折旧贷方/备抵类）', 'function contraEnd(r: AdjRow): number { return num(r.begin) + num(r.credit) - num(r.debit) }', ('contraEnd', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabAdjudicationCost.vue')),
    ],
    'h7-1.net-value': [
        ('净值 = 原值 - 累计折旧 - 减值准备', 'auditedOf(origRow.value) - (contraEnd(depRow.value) + num(depRow.value.aje)) - (contraEnd(impRow.value) + num(impRow.value.aje))', ('netValueAudited', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabAdjudicationCost.vue')),
    ],
    'h7-1.fair-end-balance': [
        ('公允模式期末余额 = 期初 + 增加 - 减少 + 公允价值变动（公允价值计量模式审定表）', 'function fairEnd(r: FairRow): number { return num(r.begin) + num(r.increase) - num(r.decrease) + num(r.fvChange) }', ('fairEnd', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabAdjudicationFair.vue')),
    ],
    'h7-14.change-rate': [
        ('变动率(%) = (本期审定 - 上期) / 上期 × 100（上期为0时取0）', 'return calcChangeRate(Number(r.currentOutput) || 0, Number(r.priorOutput) || 0)', ('changeRate', 'audit-platform/frontend/src/components/workpaper/h7/production/H7TabProductionRecord.vue')),
    ],
    'h7-2.adjudication-vs-detail': [
        ('H7-1 审定表原值合计（H7-1-cost-total）应与 H7-2 明细表期末合计（H7-2-cost-total）一致，|差额|<0.01', 'const audited = num(adj.unadjusted) + num(adj.aje) + num(adj.rje)', ('crossDiff', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabDetailCost.vue')),
    ],
    'h7-1.depreciation-vs-adjudication': [
        ('H7-11 折旧测算本期计提合计（H7-11-dep-total）应与 H7-1 审定表累计折旧本期贷方发生（H7-1-dep-credit）一致，|差额|<0.01', 'calcStraightLine(num(r.cost), num(r.salvageRatePct) / 100, num(r.usefulLife))', ('annualDep', 'audit-platform/frontend/src/components/workpaper/h7/depreciation/H7TabDepreciationNoImpair.vue')),
    ],
    'h7-2.net-value': [
        ('净值 = 原值 - 累计折旧 - 减值准备', 'return costEnd(r) - num(r.accDep) - num(r.impairment)', ('netValue', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabDetailCost.vue')),
    ],
    'h7-2.subtotal': [
        ('合计 = 各明细行金额之和（Σ）', 'rows.value.reduce((s, r) => s + num(r.costBegin), 0)', ('subtotalRow', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabDetailCost.vue')),
    ],
    'h7-2.fair-end-balance': [
        ('公允模式期末余额 = 期初 + 增加 - 减少 + 公允价值变动（公允价值计量模式明细表）', 'return num(r.fvBegin) + num(r.increase) - num(r.decrease) + num(r.fvChange)', ('fvEnd', 'audit-platform/frontend/src/components/workpaper/h7/core/H7TabDetailFair.vue')),
    ],
    'h7-11.straight-line': [
        ('年折旧额 = 原值 × (1 - 预计残值率) / 预计使用寿命(年)', 'if (usefulLife <= 0) return 0', None),
    ],
    'h7-11.monthly-dep': [
        ('月折旧额 = 年折旧额 / 12', 'return annualDep / 12', None),
    ],
    'h7-11.acc-dep': [
        ('累计折旧 = 月折旧额 × 已使用月数', 'return monthlyDep * months', None),
    ],
    'h7-11.dep-after-impairment': [
        ('减值后年折旧额 = 减值后净值 × (1 - 预计残值率) / 剩余使用寿命(年)', 'if (remainLife <= 0) return 0', None),
    ],
    'h7-14.transfer-diff': [
        ('互转差额 = 转出金额 - 转入金额（应为0，差额≠0时红色高亮提示异常）', 'return transferOut - transferIn', None),
    ],
    'h7-14.transfer-diff-check': [
        ('H7-14 转出金额合计（H7-14-transfer-out-total）应与转入金额合计（H7-14-transfer-in-total）一致，|差额|<0.01', 'rows.value.filter((r) => diff(r) !== 0).length', ('diffCount', 'audit-platform/frontend/src/components/workpaper/h7/inspection/H7TabTransferReview.vue')),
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
    """页签清单每个默认页签名经后端 ``resolve_h7_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H7 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h7_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h7_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H7 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h7.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
