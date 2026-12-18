"""H10 资产处置收益公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h10.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h10_formula_instance.resolve_h10_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H10 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h10_formula_instance import resolve_h10_sheet_code
from app.services.formula_hub.h10_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H10_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH10FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H10-1': 'h10/core/H10TabAdjudication.vue',
    'H10-2': 'h10/core/H10TabDetail.vue',
    'H10-3': 'h10/core/H10TabAdjustment.vue',
    'H10-4': 'h10/inspection/H10TabCheck.vue',
    '附注上市': 'h10/core/H10TabDisclosureBase.vue',
    '附注国企': 'h10/core/H10TabDisclosureBase.vue',
}
HOST = 'GtH10AssetDisposalIncome.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H10 无计算的表 → 理由（已迁 subject_guard_registry.H10_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H10_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H10 / 程序表 H10A）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H10A', '底稿目录'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h10FormulaSheets.ts"), "H10_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h10FormulaSheets.ts")
    start = text.index("{", text.index("H10_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h10SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H10_SHEET_LABEL_MAP"))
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
    subject="H10",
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
    'h10-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)', None),
    ],
    'h10-1.income-statement-net': [
        ('贷方发生额 − 借方发生额（6115 贷方科目）', 'return parseNum(creditOccurrence) - parseNum(debitOccurrence)', None),
    ],
    'h10-1.change-amount': [
        ('本期审定数 − 上期审定数', 'return currentAudited - priorAudited', None),
    ],
    'h10-1.change-rate': [
        ('(本期审定数 − 上期审定数) ÷ |上期审定数|，上期为0时不计算；|变动率|>20%高亮并要求填写原因分析', 'if (priorAudited === 0) return null', None),
    ],
    'h10-1.variance': [
        ('审定合计 − 试算平衡表数(6115)，差异>0.01高亮', 'const detailMismatch = computed(() =>', None),
    ],
    'h10-1.detail-cross-validation': [
        ('H10-1审定合计 − H10-2明细处置损益合计，差异>0.01告警', 'if (!hasDetailData.value || !detailMismatch.value) return null', None),
    ],
    'h10-1.h10-vs-h6': [
        ('H10-1固定资产处置审定数 − H6固定资产清理净损益，差异>0.01告警', "const h10FixedAssetTotal = readAdjRowAmount(storeRaw.value, 'fixed_asset_disposal')", None),
    ],
    'h10-1.source-wp-mismatches': [
        ('按来源底稿(H1/H2/H5/H6/H7/H8/I1/DR/NM)分类：H10-2明细汇总 − H10-1对应审定分项，差异>0.01告警', "const detailRows = safeParseArray(opts.allResponses.value.get('H10-detail-rows')?.remark)", None),
    ],
    'h10-2.net-book-value': [
        ('原值 − 累计折旧 − 减值准备', 'return parseNum(cost) - parseNum(accDep) - parseNum(impairment)', None),
    ],
    'h10-2.disposal-gain-loss': [
        ('处置收入 − 净账面价值 − 处置费用 − 相关税费', 'return parseNum(income) - parseNum(netValue) - parseNum(expenses) - parseNum(tax)', None),
    ],
    'h10-2.gain-loss-rate': [
        ('处置损益 ÷ 原值 × 100，原值为0或非有限数时不计算', 'const gl = parseNum(gainLoss)', None),
    ],
    'h10-2.stats-summary': [
        ('各处置明细行处置收入合计、处置损益合计（含盈利/亏损笔数统计）', 'const list = rows.value', None),
    ],
    'h10-3.is-debit-credit-balanced': [
        ('Σ借方调整金额 = Σ贷方调整金额（差异<0.01）', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None),
    ],
    'h10-3.apply-adjustment-writeback': [
        ('调整分录金额回写H10-1对应处置分项(默认fixed_asset_disposal)的账项调整(AJE)/重分类调整(RJE)', 'if (opts.isReadonly.value) return', None),
    ],
    'h10-4.sample-ratio': [
        ('已挂凭证索引检查行数(或抽凭样本数) ÷ H10-2明细总体行数，低于20%告警', 'const pop = detailPopulation.value', None),
    ],
    'h10-4.compliance-rate': [
        ('合规检查行数 ÷ 检查行总数', 'if (!rows.value.length) return 1', None),
    ],
    'h10-4.is-non-compliant': [
        ('任一核对项(审批流程/评估依据/定价合理性/税务处理/会计期间/收入确认/费用归集/关联方)为不合规 → 该行不合规', "return CHECK_FIELDS.some((f) => row[f] === 'non_compliant')", None),
    ],
    'note.trial-net': [
        ('试运行销售收入 − 试运行销售成本，回写披露主表「试运行销售损益」行（本期/上期）', 'return {', None),
    ],
    'note.change-amount': [
        ('本期金额 − 上期金额；(本期 − 上期) ÷ |上期金额|', 'return currentAudited - priorAudited', None),
    ],
    'note.subtotal': [
        ('各披露分项本期/上期金额之和（合计始终按全量行）', 'return values.reduce((s, v) => s + parseNum(v), 0)', None),
    ],
    'note.reconcile-diff': [
        ('披露主表本期合计 − H10-1审定数，四舍五入至0.01', 'if (adjudicatedAmount.value == null) return null', None),
    ],
    'note.soe-non-recurring-diff': [
        ('本期合计 − 非经常性损益合计，四舍五入至0.01', "if (variant !== 'soe') return null", None),
    ],
    'note.reconcile-diff-2': [
        ('披露主表本期合计 − H10-1审定数', 'if (adjudicatedAmount.value == null) return null', None),
    ],
    'note.subtotal-2': [
        ('各披露分项本期/上期/非经常性损益金额之和', 'return values.reduce((s, v) => s + parseNum(v), 0)', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h10_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H10 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h10_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h10_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H10 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h10.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
