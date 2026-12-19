# -*- coding: utf-8 -*-
"""F1 预付账款公式元数据 parity 守卫（2026-12-19 F-3 补齐：F1 此前无 parity 守卫）。

条目来自 ``backend/data/formula_meta/f1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 F1 的数据表。

科目专有判据：
- 页签解析 ``f1_formula_instance`` 侧不设独立 resolver（宿主 currentSheet 直给编码键），
  回环用例改判「roster 键 ↔ 宿主 currentSheet 字面量」一一对应；
- 共享库 F1 值来源现扫 6934 键（【测试】安徽 + 重药安徽），夹具 ``value_source_keys/f1.txt``
  非空 ⇒ standard_suite 的反向覆盖断言生效。

「无计算」登记在 :mod:`subject_guard_registry`（``F1_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.f1_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import F1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useF1FormulaEngine.ts",
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；F1A 用循环共用程序表组件）
SHEET_TAB = {
    "F1A": "shared/CycleTabProcedure.vue",
    "F1-1": "f1/F1TabAdjudication.vue",
    "F1-2": "f1/F1TabDetail.vue",
    "F1-3": "f1/F1TabAdjustment.vue",
    "F1-4": "f1/F1TabAnalysis.vue",
    "F1-5": "f1/F1TabLongTerm.vue",
    "F1-6": "f1/F1TabRelatedParty.vue",
    "F1-7": "f1/F1TabComprehensiveCheck.vue",
    "附注上市": "f1/F1TabDisclosureListed.vue",
    "附注国企": "f1/F1TabDisclosureSoe.vue",
    "F1-CONF": "f1/F1TabConfirmationProcedure.vue",
}
HOST = "GtF1Prepayment.vue"
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: F1 无计算的表 → 理由（已迁 subject_guard_registry.F1_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = F1_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="F1",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
#: 过渡期（2026-12-19 F-3 补齐）：先不打钉，用 pin_min=0.0 + PIN_EXEMPT 全量豁免，
#: 与 L 系 / J1 打样批同型；后续批次按 LOGIC_CHECK 阈值类逐条补钉后清空豁免。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {}

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "f1FormulaSheets.ts"), "F1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主 currentSheet 字面量（F1 无宿主内部键：11 键全部挂公式）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))


#: 未钉 PIN 候选的过渡豁免（pin_min=0.0 只关比例判据，逐条硬判据仍在 ⇒ 逐条豁免并注明理由）
PIN_EXEMPT: dict[str, str] = {}
for _e in sk.load_meta("F1"):
    if _e["id"] in sk.pin_candidates([_e]) and _e["id"] not in FORMULA_PIN:
        PIN_EXEMPT[_e["id"]] = "F-3 补齐批（2026-12-19）未打钉：逐条 PIN 待后续批次按公式口径补"

#: 键清单夹具（F1 值来源现扫 6934 键，夹具由真库刷新生成）：非空 ⇒ 反向覆盖断言生效
KEYS_FIXTURE = REPO / "backend/tests/fixtures/value_source_keys/f1.txt"

globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=KEYS_FIXTURE if KEYS_FIXTURE.is_file() else None,
    pin_min=0.0,
)))
