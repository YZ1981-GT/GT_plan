"""I2 开发支出公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`（波次 5 装配）；本文件只留科目数据表与科目专有判据。

科目专有判据：
- 页签解析 ``i2_formula_instance.resolve_i2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 值绑定只登记键清单夹具 ``backend/tests/fixtures/value_source_keys/i2.txt`` 内的条目（宁缺勿造，写入方 ``checklist_i_sources`` 真库现扫）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i2_formula_instance import resolve_i2_sheet_code
from app.services.formula_hub.i2_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import I2_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI2FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I2-1': 'i2/core/I2TabAdjudication.vue',
    'I2-2': 'i2/core/I2TabDetail.vue',
    'I2-3': 'i2/core/I2TabAdjustment.vue',
    'I2-4': 'i2/inspection/I2TabPolicyCheck.vue',
    'I2-5': 'i2/core/I2TabAnalysis.vue',
    'I2-6': 'i2/inspection/I2TabCapitalization.vue',
    'I2-7': 'i2/inspection/I2TabProjectDetail.vue',
    'I2-8': 'i2/inspection/I2TabMaterialCheck.vue',
    'I2-11': 'i2/inspection/I2TabOutsourceCheck.vue',
    'I2-12': 'i2/inspection/I2TabTargetedCheck.vue',
    'I2-13': 'i2/cutoff/I2TabCutoffForward.vue',
    'I2-14': 'i2/cutoff/I2TabCutoffBackward.vue',
    'I2-15': 'i2/impairment/I2TabImpairment.vue',
    'I2-16': 'i2/impairment/I2TabRecoverable.vue',
    '附注上市': 'i2/core/I2TabDisclosureListed.vue',
    '附注国企': 'i2/core/I2TabDisclosureSoe.vue',
'I2A': 'shared/CycleTabProcedure.vue',
}
HOST = 'GtI2DevelopmentExpenditure.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I2 无计算的表 → 理由（已迁 subject_guard_registry.I2_NO_COMPUTATION；
#: 波次 5.3：程序表 I2A 宿主用 CycleTabProcedure 渲染，闭包无共享引擎引用）
NO_COMPUTATION: dict[str, str] = I2_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useI2FormulaEngine.ts"
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/i2AdjudicationModel.ts"
_ADJC = "audit-platform/frontend/src/components/workpaper/composables/useI2Adjudication.ts"
_XS = "audit-platform/frontend/src/components/workpaper/composables/useI2CrossSheet.ts"
_DET = "audit-platform/frontend/src/components/workpaper/composables/useI2Detail.ts"
_POL = "audit-platform/frontend/src/components/workpaper/composables/useI2PolicyCheck.ts"
_CAP_E = "audit-platform/frontend/src/components/workpaper/composables/useI2CapitalizationEngine.ts"
_PDM = "audit-platform/frontend/src/components/workpaper/composables/i2ProjectDetailModel.ts"
_UPD = "audit-platform/frontend/src/components/workpaper/composables/useI2ProjectDetail.ts"
_MAT = "audit-platform/frontend/src/components/workpaper/composables/i2MaterialCheckModel.ts"
_OUT = "audit-platform/frontend/src/components/workpaper/composables/i2OutsourceCheckModel.ts"
_TGT = "audit-platform/frontend/src/components/workpaper/composables/i2TargetedCheckModel.ts"
_IMP = "audit-platform/frontend/src/components/workpaper/composables/i2ImpairmentModel.ts"
_IMP2 = "audit-platform/frontend/src/components/workpaper/composables/useI2Impairment.ts"
_CYC = "audit-platform/frontend/src/components/workpaper/composables/useCycleCutoff.ts"
_DIS = "audit-platform/frontend/src/components/workpaper/composables/useI2Disclosure.ts"

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── I2-1 审定表 ──
    "i2-1.recalc-i2-adjudication-row": [
        # 80 行定义块窗口够不到旧格式换算行（在 normalizeI2AdjudicationRow）⇒ 按真实算式所在符号定位
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "row.endAudited = calcEndAudited(row.endUnadj, row.endAdj)", None),
        ("账项调整(AJE) + 重分类调整(RJE)", "endAdj = _num(raw.aje) + _num(raw.rje)",
         ("normalizeI2AdjudicationRow", _ADJ)),
    ],
    "i2-1.asset-end-balance": [
        ("期末审定 = 期末未审 + 期末账项调整(AJE+RJE)", "return _round2(_num(unadj) + _num(adj))",
         ("calcEndAudited", _ADJ)),
    ],
    "i2-1.summarize-i2-adjudication": [
        ("Σ 各项目行", "const endAdj = _round2(data.reduce((s, r) => s + r.endAdj, 0))", None),
    ],
    "i2-1.tb-diff": [
        ("期末审定合计 − 试算平衡表数", "return Math.round((summary.value.endAudited - tbAudited) * 100) / 100", None),
    ],
    "i2-1.detail-totals": [
        ("审定表期末余额合计 − I2-2 资本化期末合计", "capitalized += _getNum(", None),
    ],
    # ── I2-2 明细表 ──
    "i2-2.recalc-i2-detail-row": [
        ("材料投入 + 人工投入 + 折旧投入 + 其他投入", "row.totalCurrent = calcSubtotal([", None),
    ],
    "i2-2.asset-end-balance": [
        ("资本化期初 + 本期资本化增加 − 本期资本化减少", "return begin + debit - credit", None),
    ],
    "i2-2.detail-totals": [
        ("Σ 各行 capitalizedEnd", "capitalized += _getNum(", None),
    ],
    "i2-2.detail-totals-2": [
        ("Σ 各行 transferToIntangible", "transferred += _getNum(", None),
    ],
    # ── I2-3 调整分录 ──
    "i2-3.debit-credit-balance": [
        ("Σ 借方合计 = Σ 贷方合计（容差 0.01）", "Math.abs(balanceDiff.value) < BALANCE_TOLERANCE", None),
    ],
    # ── I2-4 政策检查 ──
    "i2-4.cas-items": [
        ("CAS 段落 + 询问 + 流程 + 同行对标 + 合理性判断", "casItems.value = normalizeCasItems(casRaw)", None),
    ],
    # ── I2-5 实质性分析 ──
    "i2-5.change-rate": [
        ("(本期 − 上期) ÷ 上期", "return (current - prior) / prior", None),
    ],
    # ── I2-6 资本化认定 ──
    "i2-6.evaluate-capitalization": [
        ("五条件(技术可行性/完成意图/使用出售方式/经济利益/支出可计量)同时为「是」→可资本化",
         "if (missing.length === 0) {", None),
    ],
    # ── I2-7 项目滚动明细 ──
    "i2-7.serialize-i2-project-detail-row": [
        ("期初 + 本期增加 − 本期减少 = 期末（资本化/费用化各项）",
         "out[k] = _round2(_num(begin[k]) + _num(increase[k]) - _num(decrease[k]))",
         ("calcEndingBlock", _PDM)),  # 定义块窗口被 JSDoc 挤占，按真实算式所在符号定位
    ],
    "i2-7.cross-validate-i22-diff": [
        ("I2-7 本期资本化增加合计 − I2-2 totalInvestment",
         "return Math.round((local - i22Total) * 100) / 100", None),
    ],
    # ── I2-8 / I2-11 / I2-12 检查覆盖率 ──
    "i2-8.sample-meta": [
        ("检查合计(样本) ÷ 本期发生额(总体)",
         "coverageRate = Math.round((checkedTotal / periodTotal) * 10000) / 100",
         ("summarizeI2Material", _MAT)),
    ],
    "i2-11.sample-meta": [
        ("检查合计(样本) ÷ 委外总体",
         "coverageRate = Math.round((checkedTotal / periodTotal) * 10000) / 100",
         ("summarizeI2Outsource", _OUT)),
    ],
    "i2-12.linked-cap-total": [
        ("检查合计(样本) ÷ 本期资本化增加(总体) × 100",
         "coverageRate = Math.round((checkedDebitTotal / periodTotal) * 10000) / 100",
         ("summarizeI2Targeted", _TGT)),
    ],
    # ── I2-13 截止测试 ──
    "i2-13.is-cutoff-period-crossing": [
        ("单据日与记账日分居资产负债表日两侧 → 跨期",
         "return cls === 'book-before-doc-after' || cls === 'doc-before-book-after'", None),
    ],
    "i2-13.date-diff-days": [
        ("|记账日 − 单据日|", "const diffMs = Math.abs(a - b)", None),
    ],
    # ── I2-15 减值测试 ──
    "i2-15.recompute-i2-impairment-row": [
        ("MAX(公允价值净额③, DCF现值④)",
         "return Math.max(_getNum(fairValueLessDisposal), _getNum(dcfValue))",
         ("calcI2ImpairmentRecoverable", _IMP)),
    ],
    "i2-15.impairment-valid": [
        ("MAX(账面② − 可收回⑤, 0)", "return Math.max(_getNum(bookValue) - _getNum(recoverableAmount), 0)",
         ("calcI2RequiredImpairment", _IMP)),
    ],
    "i2-15.publish-impairment-to-parent": [
        ("应计提⑥ − 已入账⑦",
         "if (r.difference > 0.005) s.totalSupplement += r.difference",
         ("summarizeI2Impairment", _IMP)),
    ],
    # ── I2-16 可收回金额测试 ──
    "i2-16.link-recoverable-to-impairment": [
        ("MAX(公允价值净额, 使用价值DCF)", "row.dcfValue = src.valueInUse", None),
    ],
    # ── 附注 ──
    "note.nature-vs-movement-diff": [
        ("性质表资本化合计 − 滚动表内部开发增加",
         "return Math.round((natureSummary.value.currentCapitalized - movementSummary.value.increaseInternal) * 100) / 100",
         None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I2 / I2-9 人员认定与 I2-10 工时检查无元数据覆盖（程序表 I2A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I2', 'I2-10', 'I2-9'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i2FormulaSheets.ts"), "I2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I2_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i2FormulaSheets.ts")
    start = text.index("{", text.index("I2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I2_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 程序表 / 无元数据覆盖的分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_i2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I2 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_bindings_only_use_fixture_keys():
    """值绑定只登记键清单夹具内的条目（宁缺勿造：键清单 = 写入方 ``checklist_i_sources`` 真库现扫）；
    BINDINGS 的 item 必须都在键清单里（波次 2.1 起绑定与写入方同批）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    key_items = {k.split(":")[0] for k in keys}
    rogue = [b for b in BINDINGS if b.item not in key_items]
    assert not rogue, f"绑定的条目不在键清单夹具里：{[(b.meta_id, b.item) for b in rogue]}"


#: 科目专有的 roster 用例改名，避免与 standard_suite 的同名用例冲突（suite 版断言等价）
test_local_roster_matches_host_dispatch_keys = test_roster_matches_host_dispatch_keys
del test_roster_matches_host_dispatch_keys


globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="I2", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
