# -*- coding: utf-8 -*-
"""N5 所得税费用公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/n5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``n5_formula_instance.resolve_n5_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 N5 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.n5_formula_instance import resolve_n5_sheet_code
from app.services.formula_hub.n5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
#: 宿主 dispatch 现扫（2026-12-19，spec mn 5.2）：N5A 程序表 → OnlyOffice 兜底；
#: N5-6 税收优惠在 benefit/、N5-8 递延核对在 calc/（按前端真实目录修正）。
SHEET_TAB = {
    'N5A': 'GtOnlyOfficeSheet.vue',
    'N5-1': 'n5/core/N5TabAdjudication.vue',
    'N5-4': 'n5/calc/N5TabCurrentTaxCalc.vue',
    'N5-5': 'n5/calc/N5TabTaxAdjustment.vue',
    'N5-6': 'n5/benefit/N5TabTaxBenefit.vue',
    'N5-6-1': 'n5/benefit/N5TabRdSuperDeduction.vue',
    'N5-8': 'n5/calc/N5TabDeferredReconcile.vue',
}
HOST = 'GtN5IncomeTaxExpense.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: N5 无计算的表 → 理由（registry N5_NO_COMPUTATION；N5A 程序表 OnlyOffice 兜底，无 HTML 计算页）
NO_COMPUTATION: dict[str, str] = {
    'N5A': '审计程序表：只记录程序执行状态与结论，无数值计算',
}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'N3A', 'N5', 'N5-2', 'N5-3', 'N5-6-2', 'N5-7', '底稿目录', '附注(上市)', '附注(国企)'})
#: 无宿主字面量、需守卫侧补进分发键集合的特例键。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（两侧同剔，不放宽断言）。
_ROSTER_ONLY: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset()

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "n5FormulaSheets.ts"), "N5_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``N5_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "n5FormulaSheets.ts")
    start = text.index("{", text.index("N5_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "n5SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("N5_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_n5_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    N5 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_n5_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_n5_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 N5 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/n5.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3：standard_suite 接线 ──────────
# PIN 十五科共用 pins_mn.py（候选逐条人工读前端钉片段，全钉，覆盖率铁律 1.00）。
from tests.formula_management.pins_mn import FORMULA_PIN_N5
from tests.formula_management.subject_guard_suite import SuiteData, standard_suite

#: 判据 1 豁免（cited_exempt）：跨表数据链条目 / 纯状态说明条目，符号判据不适用（理由见各条注释）。
CITED_EXEMPT: frozenset[str] = frozenset({
    # n5-1 两条「同步到审定表」：实现于共享 CrossSheet 引擎、结果写 checklist_responses
    # 由审定表侧消费，N5-1 页面闭包无取数符号（数据链形态，照 l-cycle cited_exempt 先例）
    'n5-1.sync-current-tax-to-adjudication',
    'n5-1.sync-deferred-expense-to-adjudication',
    # n5-4 会计利润：说明性条目，公式文字引用的利润表科目不在 N5-4 页面闭包
    'n5-4.accounting-profit',
    # n5-6 优惠合计：行求和由 OnlyOffice 内公式完成，页面无求和符号
    'n5-6.total',
    # n5-x：I6/I2 联动条目（跨科目取数），符号在 I 循环页面
    'n5-x.set-from-i6-i2',
})

SUITE_CFG = sk.SubjectGuardConfig(
    subject="N5", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
    no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
    declaration_file=None, alias_imports=True,
    cited_exempt=CITED_EXEMPT,
)

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN_N5, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt={}, pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=REPO / "backend/tests/fixtures/value_source_keys/n5.txt",
)))


# 本地用例与 suite 同名（suite 亦生成 roster↔宿主比对），保持本地校验改名单挂。
def test_local_roster_matches_host_dispatch_keys():
    assert _roster() == _host_dispatch_keys(), (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - _host_dispatch_keys())}，"
        f"宿主多 {sorted(_host_dispatch_keys() - _roster())}")
