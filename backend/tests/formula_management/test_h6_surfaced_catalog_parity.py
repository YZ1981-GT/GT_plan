"""H6 固定资产清理公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h6.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h6_formula_instance.resolve_h6_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H6 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h6_formula_instance import resolve_h6_sheet_code
from app.services.formula_hub.h6_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H6_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH6FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H6-1': 'h6/core/H6TabAdjudication.vue',
    'H6-2': 'h6/core/H6TabDetail.vue',
    'H6-3': 'h6/core/H6TabAdjustment.vue',
    'H6-4': 'h6/inspection/H6TabCheck.vue',
    '附注上市': 'h6/core/H6TabDisclosureListed.vue',
    '附注国企': 'h6/core/H6TabDisclosureSoe.vue',
}
HOST = 'GtH6AssetDisposalClearing.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H6 无计算的表 → 理由（已迁 subject_guard_registry.H6_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H6_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H6 / 程序表 H6A）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H6', 'H6A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h6FormulaSheets.ts"), "H6_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h6FormulaSheets.ts")
    start = text.index("{", text.index("H6_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h6SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H6_SHEET_LABEL_MAP"))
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
    subject="H6",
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
    'h6-1.audited-amount': [
        ('期初/期末审定 = 对应未审数 + 账项调整（AJE）', 'return unadj + aje + rje', None),
    ],
    'h6-1.apply-formulas': [
        ('变动额 = 期末审定数 − 期初审定数', 'row.beginAudited = calcAuditedAmount(row.beginUnadjusted, row.beginAdjustment, 0)', None),
    ],
    'h6-1.h6-change-rate': [
        ('变动率 = 变动额 ÷ |期初审定|×100%；期初=0且变动=0→0，期初=0且变动≠0→±100%', 'if (beginAudited === 0 && change === 0) return 0', None),
    ],
    'h6-1.subtotal': [
        ('合计 = Σ各清理项目（期初/期末未审、账项调整、审定）', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h6-1.disposal-gain-loss': [
        ('清理净损益 = 处置收入 − 净值 − 清理费用 − 税费（优先取自 H6-2 合计）', 'return income - netValue - expenses - tax', None),
    ],
    'h6-1.is-transit-balance-zero': [
        ('1606 为过渡科目，期末审定余额应为 0（|余额|<0.01 判清理完毕）', 'return endBalance === 0', None),
    ],
    'h6-1.adjudication-vs-detail': [
        ('H6-1 清理净损益 应等于 H6-2 明细净损益合计（差额<0.01 视为一致）', "const adjGainLoss = _getResponseNum(allResponses.value, 'H6-1-disposal-gain-loss')", None),
    ],
    'h6-1.h10-cross-check': [
        ('H6 清理净损益 应等于 H10 资产处置损益（差额<0.01 视为一致）', 'const h6GL = disposalGainLoss.value', None),
    ],
    'h6-1.fs-compare-rows': [
        ('差异 = (固定资产净值审定 + 固定资产清理审定合计) − 报表数', 'const fs = fsReconcile.value', None),
    ],
    'h6-1.publish-to-tb': [
        ('期末审定合计回写试算平衡表科目1606（借方/资产类过渡科目）', 'if (publishing.value || params.isReadonly?.value) return', None),
    ],
    'h6-2.net-book-value': [
        ('净值 = 原值 − 累计折旧 − 减值准备', 'return cost - accDep - impairment', None),
    ],
    'h6-2.disposal-gain-loss': [
        ('清理净损益 = 处置收入 − 净值 − 清理费用 − 税费', 'return income - netValue - expenses - tax', None),
    ],
    'h6-2.h62-end-unadjusted': [
        ('未审期末 = 期初 + 本期增加 − 本期减少', 'return begin + increase - decrease', None),
    ],
    'h6-2.h62-begin-audited': [
        ('审定期初 = 期初未审 + 期初调整', 'return beginUnadj + beginAdj', None),
    ],
    'h6-2.h62-end-adjustment': [
        ('期末账项调整 = 期初调整 + 账项增加 − 账项减少', 'return beginAdj + ajeInc - ajeDec', None),
    ],
    'h6-2.h62-end-audited': [
        ('审定期末 = 审定期初 + 审定增加 − 审定减少（审定增减=未审增减+账项增减）', 'return beginAudited + increaseAudited - decreaseAudited', None),
    ],
    'h6-2.subtotal': [
        ('合计 = Σ各清理项目（原值/折旧/减值/净值/收入/费用/税费/净损益/余额各列）', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h6-2.is-clearing-over-one-year': [
        ('转入清理起始日至资产负债表日已超过1年 → 关注未结转进展并披露', 'const s = startDate?.trim()', None),
    ],
    'h6-2.detail-row-warnings': [
        ('状态非「已结转」→ 过渡科目1606仍有余额风险提示', 'row: Pick<', None),
    ],
    'h6-3.h63-adjustment-sync': [
        ('账项调整净额 = Σ(借方 − 贷方)（类别=账项调整/其他，科目1606）', "const resp = allResponses.value.get('H6-3-rows')", None),
    ],
    'h6-3.h63-adjustment-sync-2': [
        ('报表(重分类)调整净额 = Σ(借方 − 贷方)（类别=报表调整/RJE，科目1606）', "const resp = allResponses.value.get('H6-3-rows')", None),
    ],
    'h6-4.recalc-h6-check-row': [
        ('净值 = 原值 − 累计折旧 − 减值准备', 'row.netValue = calcNetBookValue(', None),
    ],
    'h6-4.recalc-h6-check-row-2': [
        ('清理净损益 = 清理收入 − 清理费用 − 净值', 'row.netValue = calcNetBookValue(', None),
    ],
    'h6-4.coverage-rate': [
        ('检查比例 = 样本净值合计 ÷ H6-2本期减少净值合计 ×100%', 'const warnings: string[] = []', None),
    ],
    'h6-4.subtotal': [
        ('合计 = Σ样本各列（原值/净值/费用/收入/净损益/转营业外/转处置收益/期末余额）', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h6-4.is-transfer-mismatch': [
        ('已结转样本：|转营业外| + |转处置收益| 应约等于 |清理净损益|（容差0.5）', 'const gl = Math.abs(_num(row.clearingGainLoss))', None),
    ],
    'h6-4.h10-gain-loss-diff': [
        ('差额 = 检查表转处置收益合计 − H10处置损益取数（差额>0.5 提示核对）', 'h10 == null ? null : toDisposalGainTotal - h10', None),
    ],
    'note.cross-warnings': [
        ('清理明细期末合计 应等于 H6-1 审定期末（差额>0 告警）', 'const warns: string[] = []', None),
    ],
    'note.cross-warnings-2': [
        ('1606期末未清零 → 附注需披露清理项目及超1年进展', 'const warns: string[] = []', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h6_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H6 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h6_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h6_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H6 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h6.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
