# -*- coding: utf-8 -*-
"""E1 货币资金公式元数据 parity 守卫（2026-12-19 F-3 补齐：E1 此前无 parity 守卫）。

条目来自 ``backend/data/formula_meta/e1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 E1 的数据表。

科目专有判据：
- E1-27 / E1-28 IPO 通用表无 ``currentSheet === 'X'`` 字面量（走 ``E1TabIpoSpecial`` 按
  ``ipoSheetCode`` 判定）⇒ 用 ``_EXTRA_HOST_KEYS`` 补进宿主分发键集合；
- 共享库 E1 值来源现扫 6 键（少而薄，来自统一刷新），夹具非空 ⇒ 反向覆盖断言生效。

「无计算」登记在 :mod:`subject_guard_registry`（``E1_NO_COMPUTATION``，13 表）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.e1_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import E1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useE1FormulaEngine.ts",
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；E1-7/E1-8 共用 CashCount；E1-21/E1-22 共用 CutoffTest）
SHEET_TAB = {
    "E1A": "shared/CycleTabProcedure.vue",
    "E1-1": "e1/E1TabAdjudication.vue",
    "E1-2": "e1/E1TabCashDetail.vue",
    "E1-3": "e1/E1TabBankDetail.vue",
    "E1-4": "e1/E1TabDigitalCurrency.vue",
    "E1-5": "e1/E1TabAdjustment.vue",
    "E1-6": "e1/E1TabReconciliation.vue",
    "E1-7": "e1/E1TabCashCount.vue",
    "E1-8": "e1/E1TabCashCount.vue",
    "E1-9": "e1/E1TabCertificateCount.vue",
    "E1-10": "e1/E1TabAccountList.vue",
    "E1-11": "e1/E1TabAccountCommitment.vue",
    "E1-14": "e1/E1TabAnalysis.vue",
    "E1-15": "e1/E1TabInterestAnalysis.vue",
    "E1-18": "e1/E1TabCreditReport.vue",
    "E1-19": "e1/E1TabCreditCheck.vue",
    "E1-20": "e1/E1TabAccruedInterest.vue",
    "E1-21": "e1/E1TabCutoffTest.vue",
    "E1-22": "e1/E1TabCutoffTest.vue",
    "E1-23": "e1/E1TabLargeCheck.vue",
    "E1-26": "e1/E1TabCashTxnAnalysis.vue",
    "E1-27": "e1/E1TabIpoSpecial.vue",
    "E1-28": "e1/E1TabIpoSpecial.vue",
    "E1-29": "e1/E1TabBankAccountAnalysis.vue",
    "E1-30": "e1/E1TabDepositInterestDaily.vue",
    "E1-31": "e1/E1TabBankFlowReconcile.vue",
    "E1-32": "e1/E1TabKeyPersonFlow.vue",
    "附注上市": "e1/E1TabDisclosure.vue",
    "附注国企": "e1/E1TabDisclosure.vue",
    "E26A": "shared/CycleTabProcedure.vue",
}
HOST = "GtE1MonetaryFund.vue"
CROSS_TABLE_CONTAINERS = frozenset({
    HOST,
    # useE1Adjudication 是审定表共享 composable，几乎每张明细表都 import 它（闭包带入），
    # 其 calcAudited/calcChange 等审定计算不属于这些明细表 ⇒ 按跨表容器排除（非绕过：
    # 各明细表自身无 @formula 标签，判据 1 的 cited_symbol 仍逐条查它们自己的实现）。
    "composables/useE1Adjudication.ts",
    # useE1CashCount 是 E1-7/8/9 三变体共用的行管理 composable（rmb/fx/cert）；其中
    # calcCountDiff/calcFxConvert/sumField 只在 rmb/fx 盘点分支执行，cert（E1-9 存单）变体的行
    # recalc 走 default 透传无数值派生 ⇒ 排除。页面自身引用计算函数仍会红（证伪能力保留）。
    "composables/useE1CashCount.ts",
})
#: E1 无计算的表 → 理由（已迁 subject_guard_registry.E1_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = {
    **E1_NO_COMPUTATION,
    # 2026-12-19 F-3 补齐时现扫发现：以下三表 roster 在册、e1.json 无条目、闭包亦无 @formula 标签与
    # 共享引擎数值派生（附注两版共用 E1TabDisclosure 纯展示组件；E1-26 现金流交易分析页为逐笔登记）⇒ 补登记。
    "E1-26": "现金流交易分析：逐笔登记与分类，无页面聚合公式",
    "附注上市": "货币资金附注（上市模板）：纯展示组件，条目挂在披露同步链路而非本页",
    "附注国企": "货币资金附注（国企模板）：同上",
}
#: 附注两版共用 E1TabDisclosure 同一组件（条目各挂各键，组件共用不是条目共用）
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="E1",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    no_computation_tool_symbols=frozenset({"serializeRows", "parseNum"}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。过渡期未打钉（同 F1），逐条豁免待后续批次补。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {}

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")

#: 宿主 currentSheet 字面量中不挂公式的分发键（E26A 程序表在 roster；E1A 同）
_HOST_ONLY_KEYS: frozenset[str] = frozenset()
#: E1-27/E1-28 走 E1TabIpoSpecial 按 ipoSheetCode 判定，无 currentSheet 字面量 ⇒ 补进分发键
_EXTRA_HOST_KEYS: frozenset[str] = frozenset({"E1-27", "E1-28"})


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "e1FormulaSheets.ts"), "E1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


#: 未钉 PIN 候选的过渡豁免（pin_min=0.0 只关比例判据，逐条硬判据仍在 ⇒ 逐条豁免并注明理由）
PIN_EXEMPT: dict[str, str] = {}
for _e in sk.load_meta("E1"):
    if _e["id"] in sk.pin_candidates([_e]) and _e["id"] not in FORMULA_PIN:
        PIN_EXEMPT[_e["id"]] = "F-3 补齐批（2026-12-19）未打钉：逐条 PIN 待后续批次按公式口径补"

#: 键清单夹具（E1 值来源现扫 6 键）：非空 ⇒ 反向覆盖断言生效
KEYS_FIXTURE = REPO / "backend/tests/fixtures/value_source_keys/e1.txt"

globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=KEYS_FIXTURE if KEYS_FIXTURE.is_file() else None,
    pin_min=0.0,
)))
