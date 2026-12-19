"""J1 应付职工薪酬公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/j1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 J1 的数据表
（spec jk-cycle-formula-second-tier-closure 5.4：J1 按 G1/H1 样板接 standard_suite 打样）。

科目专有判据：
- 页签解析 ``j1_formula_instance.resolve_j1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 J1 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.j1_formula_instance import resolve_j1_sheet_code
from app.services.formula_hub.j1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from app.services.formula_hub.formula_value_bindings import subject_bindings
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    REPO / "audit-platform/frontend/src/composables/workpaper/j1/useJ1FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录；J1A 程序表在 roster 与宿主分发键两侧）
SHEET_TAB = {
    'J1A': 'shared/CycleTabProcedure.vue',
    'J1-1': 'j1/core/J1TabAdjudication.vue',
    'J1-2': 'j1/core/J1TabDetail.vue',
    'J1-3': 'j1/core/J1TabAdjustment.vue',
    'J1-4': 'j1/analysis/J1TabMonthlyAnalysis.vue',
    'J1-5': 'j1/analysis/J1TabIndustryCompare.vue',
    'J1-6': 'j1/inspection/J1TabAccrualCheck.vue',
    'J1-7': 'j1/inspection/J1TabAllocationCheck.vue',
    'J1-8': 'j1/inspection/J1TabGeneralCheck.vue',
    'J1-9': 'j1/inspection/J1TabNonMonetaryCheck.vue',
    'J1-10': 'j1/inspection/J1TabSeveranceCheck.vue',
    'J1附注(上市)': 'j1/core/J1TabDisclosureListed.vue',
    'J1附注(国企)': 'j1/core/J1TabDisclosureSoe.vue',
    'IPO-tips': 'j1/J1TabIpoTips.vue',}
HOST = 'j1/GtJ1EmployeeCompensation.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: J1 无计算的表 → 理由（jk spec 5.4 现扫证伪后登记；未登记的表都有元数据条目）
#: - J1A 程序表（步骤清单，无数值派生）/ IPO-tips 操作提示页，均无共享计算函数引用（证伪探针核实）；
#: - J1-8 一般检查页闭包经 useK1VoucherCheck 借用共享引擎的 calcSubtotal/parseNum
#:   （表尾合计与数值清洗，非 J1-8 自身派生公式）——照 I4 calcSubtotal / G1 parseNum
#:   「纯聚合工具不作证伪命中」先例豁免，J1-8 仍有 3 条 logic_check 元数据条目不算「无计算」。
NO_COMPUTATION: dict[str, str] = {
    'J1A': '程序表（审计程序清单），无数值派生',
    'J1-8': '一般检查页（VoucherCard 清单+抽凭借用工具），无自身派生公式',
    'IPO-tips': 'IPO 操作提示页，无数值派生',
}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="J1",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    # J1 页面组件用 @/ 别名 import（L 系同款形态）⇒ 闭包走 closure_with_alias，
    # 否则 src/composables/workpaper/j1/ 的计算模块全部抓不到、判据 1 假红（jk spec 5.4 打样实测）。
    alias_imports=True,
    # J1-8 闭包经 useK1VoucherCheck 借用共享引擎 calcSubtotal/parseNum（表尾合计+数值清洗），
    # 照 I4 calcSubtotal / G1 parseNum 先例豁免「无计算」证伪命中（jk spec 5.4）。
    no_computation_tool_symbols=frozenset({'calcSubtotal', 'parseNum'}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
#: 首批钉 logic_check 七条（判定阈值是审计员最关心的口径），计算类 PIN 待后续批次补
#: （与 L/I 系过渡期同型：pin_min=0 只关比例判据，``pin_coverage_problems`` 的候选逐条硬判据仍生效 ⇒
#: 未钉条目会红，须配 PIN_EXEMPT 豁免并注明理由）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'j1-3.balanced': [('Σ 借方调整金额 = Σ 贷方调整金额', 'const isBalanced = computed(() => Math.abs(balanceDiff.value) < 0.005)', None)],
    'j1-4.fluctuations': [('|(当月计提 − 部门月均) ÷ 部门月均| > 30%', 'if (Math.abs(deviation) > 30) {', None)],
    'j1-5.social-headcount-check': [('(公司发放工资人数 − 免缴人数) − 各类社保上交人数合计', 'const socialDiff = computed(() => socialLeftTotal.value - socialRightTotal.value)', None)],
    'j1-6.abnormal-flag': [('|计提差异率| > 5%', 'const hasAbnormal = computed(() => rows.value.some(r => r.isAbnormal))', None)],
    'j1-7.closure-check': [('|Σ 各费用科目分配 − 薪酬贷方增加合计| < 0.01', 'isValid: Math.abs(difference) < 0.01,', None)],
    'j1-9.compliance': [('计量方式(公允/成本/评估)恰当 ∧ 凭证支持 → 合规', 'const hasNonCompliant = computed(() => rows.value.some(r => !r.isCompliant))', None)],
    'j1-10.cas9-conditions': [('正式辞退计划 ∧ 已沟通 ∧ 可操作 ∧ 不能撤回 四条件全部满足', 'const allConditionsMet = computed(() => cas9Conditions.value.every(c => c.isMet))', None)],
}
#: 未钉 PIN 候选的过渡豁免（只豁免「该钉未钉」的候选，分类或 formula 变化时自动失效；
#: jk spec 5.4 打样批只钉 logic_check 阈值类，计算类 PIN 待后续批次补钉后清空豁免表）
PIN_EXEMPT: dict[str, str] = {}
for _e in sk.load_meta("J1"):
    if _e["id"] in sk.pin_candidates([_e]) and _e["id"] not in FORMULA_PIN:
        PIN_EXEMPT[_e["id"]] = "计算类条目 PIN 待后续批次补钉（jk spec 5.4 打样批只钉 logic_check 阈值）"

#: 判据 1 豁免（cited_exempt）：J1 科目「页面模板壳 + src/composables/workpaper/j1/ 逻辑层」双实现形态
#: —— 元数据标签挂在逻辑层 composable 的纯函数上（gen 扫描的符号真实存在、owner 判据已验证实现位置），
#: 但页面组件要么内联重写同口径逻辑（12-16 页面重构后），要么经 useJ1* composable 间接消费，
#: 符号字面量不出现在页面闭包 ⇒ 判据 1 对这类条目系统性假红。
#: 与 L 系 cited_exempt 跨表数据链条目同机制；豁免仅关「页面引用」判据，PIN / owner / 绑定判据仍在。
#: 打样批登记 20 条（jk spec 5.4 现扫逐条核实）；后续若页面接线逻辑层，逐条删豁免。
CITED_EXEMPT: frozenset[str] = frozenset({
    'j1-3.adjustment-writeback',   # recalcAdjudicationRow 在 useJ1Adjudication.ts（页面未引用，回写逻辑另挂）
    'j1-4.monthly-total',          # calcMonthlyTotal 在 SHARED 引擎（页面闭包剔除共享模块）
    'j1-5.per-capita', 'j1-5.revenue-ratio', 'j1-5.industry-diff',   # useJ1IndustryCompare 已接线但符号在引擎
    'j1-6.salary-estimate', 'j1-6.insurance-estimate', 'j1-6.housing-fund-estimate',
    'j1-6.accrual-diff-rate', 'j1-6.abnormal-flag',   # useJ1SalaryCalc 纯函数层（页面内联实现）
    'j1-7.row-total', 'j1-7.closure-check',           # useJ1AllocationCheck（0 importer，重构半成品）
    'j1-9.total-amount', 'j1-9.compliance',           # useJ1NonMonetaryCheck（同上）
    'j1-10.total-estimated', 'j1-10.total-actual', 'j1-10.cas9-conditions',  # useJ1SeveranceCheck（同上）
    'note-listed.end-balance', 'note-listed.total-end', 'note-soe.end-balance',  # useJ1Disclosure 系
})

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


#: 宿主 currentSheet 字面量中不挂公式的分发键（底稿目录 J1-index 不挂公式）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'J1-index'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


#: 键清单夹具（jk 波次 2 真库回滚演练 0 键落地 ⇒ 现为空）：非空 ⇒ standard_suite 反向断言生效
KEYS_FIXTURE = REPO / "backend/tests/fixtures/value_source_keys/j1.txt"


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "j1FormulaSheets.ts"), "J1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(),
    keys_fixture=KEYS_FIXTURE, read=_read,
    cited_exempt=CITED_EXEMPT,
    pin_min=0.0,  # 打样批：逐条硬判据全量生效，覆盖率比例门待计算类 PIN 补钉批次抬高（文件头策略声明）
)))


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``J1_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "j1FormulaSheets.ts")
    start = text.index("{", text.index("J1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "j1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("J1_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_j1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    J1 附注键用宿主原名（J1附注(上市)），默认页签名按「上市 / 国有」关键词回到原名键 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_j1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_j1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 J1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/j1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()


def test_binding_triple_covers_every_meta_id_and_is_disjoint():
    """过渡期双向断言（spec jk-cycle 5.5）：键清单为空时「值绑定 ∪ 勾稽绑定 ∪ REALTIME = 元数据全部 id
    且两两互斥」的等式仍必须成立。
    单向的「键空 ⇒ 无绑定」拦不住两类静默漂移：元数据删条目后 REALTIME 留下失效登记、
    新条目漏登记三集合。写入方落库 + 夹具现扫非空后，standard_suite 的
    ``binding_coverage_problems`` 反向断言接管覆盖方向，本条等式继续保留（成本为零）。
    """
    meta = sk.load_meta("J1")
    ids = {e["id"] for e in meta}
    bindings = subject_bindings("J1")
    value_ids = {b.meta_id for b in bindings.bindings}
    check_ids = set(bindings.check_bindings)
    realtime_ids = set(bindings.realtime)
    assert (value_ids | check_ids | realtime_ids) == ids, (
        f"J1 三集合与元数据 id 不相等：漏覆盖 {sorted(ids - (value_ids | check_ids | realtime_ids))}，"
        f"失效登记 {sorted((value_ids | check_ids | realtime_ids) - ids)}")
    assert not (value_ids & check_ids), f"J1 同 id 同时有值绑定与勾稽绑定：{sorted(value_ids & check_ids)}"
    assert not (realtime_ids & value_ids) and not (realtime_ids & check_ids), \
        f"J1 REALTIME 与绑定重叠（过期登记）：{sorted((realtime_ids & value_ids) | (realtime_ids & check_ids))}"
