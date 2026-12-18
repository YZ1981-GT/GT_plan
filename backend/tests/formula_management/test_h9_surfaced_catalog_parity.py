"""H9 租赁负债公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h9.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h9_formula_instance.resolve_h9_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H9 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h9_formula_instance import resolve_h9_sheet_code
from app.services.formula_hub.h9_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management.subject_guard_registry import H9_NO_COMPUTATION
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH9FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H9-1': 'h9/core/H9TabAdjudication.vue',
    'H9-2': 'h9/core/H9TabDetail.vue',
    'H9-3': 'h9/core/H9TabFinanceCost.vue',
    'H9摊销表': 'h9/amortization/H9TabAmortization.vue',
    'H9-6': 'h9/inspection/H9TabRelatedParty.vue',
    '附注上市': 'h9/core/H9TabDisclosureListed.vue',
    '附注国企': 'h9/core/H9TabDisclosureSoe.vue',
}
HOST = 'GtH9LeaseLiabilities.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H9 无计算的表 → 理由（已迁 subject_guard_registry.H9_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = H9_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H9 / 程序表 H9A；H9-4 调整分录不进公式中心清单）。
#: 「摊销表」是宿主的纯前端计算视图分发键，公式清单里叫「H9摊销表」（同一页签，两侧键名不同）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H9', 'H9-4', 'H9A', '摊销表'})
#: 清单侧多出的等价键（宿主分发键「摊销表」在清单里带科目前缀，两侧一一对应）。
_EXTRA_ROSTER_KEYS: frozenset[str] = frozenset({'H9摊销表'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'H9摊销表'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h9FormulaSheets.ts"), "H9_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键，补清单侧等价键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS | _EXTRA_ROSTER_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h9FormulaSheets.ts")
    start = text.index("{", text.index("H9_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h9SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H9_SHEET_LABEL_MAP"))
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
    subject="H9",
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
    'h9-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return unadj + aje + rje', None),
    ],
    'h9-1.liability-end-balance': [
        ('期初余额 + 贷方发生额(增加) − 借方发生额(减少)（负债贷方科目2205）', 'return begin + credit - debit', None),
    ],
    'h9-1.contra-liability-end-balance': [
        ('期初余额 + 借方发生额(增加) − 贷方发生额(摊销确认减少)（负债备抵借方科目1802）', 'return begin + debit - credit', None),
    ],
    'h9-1.net-liability': [
        ('租赁负债原值审定合计 − 未确认融资费用审定合计（附注披露金额）', 'return liability - unearnedFinanceCost', None),
    ],
    'h9-1.fs-amount': [
        ('审定数 − 减一年内到期重分类', 'return audited - reclassification', None),
    ],
    'h9-1.change-amount': [
        ('本期期末报表数 − 期初报表数', 'return endFs - beginFs', None),
    ],
    'h9-1.change-rate': [
        ('变动额 ÷ 期初报表数（期初为0特殊处理，>30%高亮）', 'if (beginFs === 0 && changeAmt === 0) return 0', None),
    ],
    'h9-1.subtotal': [
        ('各区块(租赁负债原值/未确认融资费用)各列求和', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h9-1.publish-adjudicated': [
        ('审定合计回写试算平衡表：租赁负债(2205) + 未确认融资费用(1802)', "wpCode: 'H9',", None),
    ],
    'h9-1.adjudication-vs-detail': [
        ('H9-1 审定合计 − H9-2 明细审定合计，|差额|≤1元 视为一致', 'const map = allResponses.value', None),
    ],
    'h9-1.h9-vs-h8-linkage': [
        ('H9 租赁负债初始确认 ≈ H8 使用权资产初始计量 − 初始直接费用 + 租赁激励，|差额|≤1元', 'const map = allResponses.value', None),
    ],
    'h9-1.amortization-vs-adjudication': [
        ('摊销表本期利息合计 − H9-1 审定表本期利息费用，|差额|≤1元', 'const map = allResponses.value', None),
    ],
    'h9-2.liability-end-balance': [
        ('期初余额 − 本期偿还(借方减少) + 本期利息(贷方增加)（负债贷方 E=B−C+D）', 'return begin + credit - debit', None),
    ],
    'h9-2.use-h9-detail': [
        ('期初余额 + 期初AJE（I=B+F）', 'wpId: Ref<string>', None),
    ],
    'h9-2.use-h9-detail-2': [
        ('本期偿还 + 偿还AJE（J=C+G）', 'wpId: Ref<string>', None),
    ],
    'h9-2.use-h9-detail-3': [
        ('本期利息 + 利息AJE（K=D+H）', 'wpId: Ref<string>', None),
    ],
    'h9-2.liability-end-balance-2': [
        ('审定期初 − 审定偿还 + 审定利息（L=I−J+K）', 'return begin + credit - debit', None),
    ],
    'h9-2.use-h9-detail-4': [
        ('审定期末 − 重分类（N=L−M）', 'wpId: Ref<string>', None),
    ],
    'h9-2.maturity-buckets-sum': [
        ('1年以内 + 1–2年 + 2–3年 + 3年以上，应等于最终审定（±1元容差）', 'within1Y: number,', None),
    ],
    'h9-2.apply-h8-termination-to-h92-rows': [
        ('按合同号匹配 H8-12 终止事件，标记终止并结清审定期末负债归零', "const cn = String(payload.contractNo || '').trim()", None),
    ],
    'h9-3.contra-liability-end-balance': [
        ('期初余额 + 本期增加(借方) − 本期确认(贷方转利息费用)（借方备抵 E=B+C−D）', 'return begin + debit - credit', None),
    ],
    'h9-3.use-h9-finance-cost-2': [
        ('本期增加 + 期初AJE + 增加AJE（K=C+F+H）', 'wpId: Ref<string>', None),
    ],
    'h9-3.use-h9-finance-cost-3': [
        ('本期确认 + 确认AJE + 其他AJE（L=D+G+I）', 'wpId: Ref<string>', None),
    ],
    'h9-3.contra-liability-end-balance-2': [
        ('审定期初 + 审定增加 − 审定确认（M=J+K−L）', 'return begin + debit - credit', None),
    ],
    'h9-3.use-h9-finance-cost-4': [
        ('审定期末 − 重分类（O=M−N）', 'wpId: Ref<string>', None),
    ],
    'h9-x.interest': [
        ('期初余额 × 实际利率(增量借款利率，CAS21实际利率法)', 'return beginBalance * rate', None),
    ],
    'h9-x.principal': [
        ('每期租金付款额 − 利息费用', 'return payment - interest', None),
    ],
    'h9-x.end-balance': [
        ('期初余额 − 本金偿还（等价 期初 + 利息 − 付款）', 'return beginBalance - principal', None),
    ],
    'h9-x.ibr': [
        ('市场基准利率 + 信用利差 + 期限调整（CAS21 §15）', 'return marketRate + creditSpread + termAdjust', None),
    ],
    'h9-x.present-value': [
        ('Σ(各期付款额ᵢ ÷ (1+折现率)^ᵢ)（CAS21 §14 最低租赁付款额按增量借款利率折现）', 'if (payments.length === 0) return 0', None),
    ],
    'h9-x.annuity-pv': [
        ('每期付款 × (1 − (1+折现率)^−期数) ÷ 折现率', 'if (periods <= 0) return 0', None),
    ],
    'h9-x.subtotal': [
        ('全期利息合计 = Σ各期利息；本期利息 = 前min(12,期数)期利息之和(年报口径)', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h9-x.validate-schedule': [
        ('最后一期期末余额应≈0（|尾差|<1元视为有效）', 'if (schedule.length === 0) {', None),
    ],
    'h9-6.price-diff-rate': [
        ('价差率(%) = (实际租金 − 市场租金) ÷ 市场租金 × 100（评估关联方租赁定价公允性）', 'if (market === 0) return 0', None),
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
    """页签清单每个默认页签名经后端 ``resolve_h9_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为）：「H9摊销表」清单键带科目前缀，默认名「摊销表」解析回宿主的分发键「摊销表」（宿主同款行为，解析器不产出带前缀键）。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h9_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h9_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H9 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h9.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
