# -*- coding: utf-8 -*-
"""D0 函证域「不入公式目录」豁免守卫（观察项 O1 落地，2026-12-12）。

背景：D0 函证 9 编码走 ``confirmation-*`` 组件族（confirmation-v1 / html_data，checklist_responses
为空），不进 D1~D7 的公式目录与 checklist 值来源链路——这是**架构分工**而非遗漏。此前该事实
只存在于 memory 与历史报告里（「三处都不提」的悬空状态），本文件把它钉成两条可证伪判据：

1. **componentType 声明 = overrides 实际**：``D0_CONFIRMATION_EXEMPTION`` 列的组件族必须与
   ``wp_code_overrides.json`` 一致（函证域改组件族时声明必须跟着改，防止声明过期）；
2. **D0 编码不得混入 D 循环目录**：豁免声明的编码不得出现在 D1~D7 任何目录键 /
   ``NO_COMPUTATION_SHEETS`` / ``CYCLE_SHEET_FORMULAS``（防将来误挂目录条目）；
3. **覆盖完整性**：wp_index 里实际存在的 D0 编码（现查真库口径的静态镜像：overrides 全集）
   必须全部在声明里——新增 D0-9 之类新函证页时守卫打红，逼着声明更新；
4. **数据格式证伪**：D0 编码的 componentType 必须是 ``confirmation-`` 前缀（若某页改回
   checklist 形态，此处打红，届时应把它移出豁免、进对应循环目录）。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import (
    CATALOG,
    D0_CONFIRMATION_EXEMPTION,
    D2_NO_COMPUTATION_SHEETS,
    D3_NO_COMPUTATION_SHEETS,
    D4_NO_COMPUTATION_SHEETS,
    D5_NO_COMPUTATION_SHEETS,
    D6_NO_COMPUTATION_SHEETS,
    D7_NO_COMPUTATION_SHEETS,
)
from app.routers.wp_surfaced_d1 import D1_NO_COMPUTATION_SHEETS
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS

REPO = Path(__file__).resolve().parents[3]
OVERRIDES_PATH = REPO / "backend" / "app" / "data" / "wp_code_overrides.json"


def _overrides() -> dict[str, str]:
    data = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    return {k.strip().upper(): v for k, v in data.items() if isinstance(v, str)}


def _d_catalog_sheets() -> set[str]:
    sheets: set[str] = set()
    for _base, sheet_map in CATALOG.items():
        sheets |= set(sheet_map)
    return sheets


def test_exemption_matches_overrides_component_types():
    """声明里的 componentType 必须与 wp_code_overrides.json 实际一致（防声明过期）。"""
    overrides = _overrides()
    mismatched = {
        code: (declared, overrides.get(code.strip().upper()))
        for code, declared in D0_CONFIRMATION_EXEMPTION.items()
        if overrides.get(code.strip().upper()) != declared
    }
    assert not mismatched, f"豁免声明与 overrides 实际 componentType 不一致：{mismatched}"


def test_d0_codes_absent_from_d_cycle_catalogs():
    """D0 编码不得混入 D1~D7 目录键 / NO_COMPUTATION / CYCLE_SHEET_FORMULAS（防误挂）。"""
    codes = set(D0_CONFIRMATION_EXEMPTION)
    for base, sheet_map in CATALOG.items():
        clash = codes & set(sheet_map)
        assert not clash, f"D0 编码误入 {base} 目录：{sorted(clash)}"
    for name, no_comp in (
        ("D1", D1_NO_COMPUTATION_SHEETS), ("D2", D2_NO_COMPUTATION_SHEETS),
        ("D3", D3_NO_COMPUTATION_SHEETS), ("D4", D4_NO_COMPUTATION_SHEETS),
        ("D5", D5_NO_COMPUTATION_SHEETS), ("D6", D6_NO_COMPUTATION_SHEETS),
        ("D7", D7_NO_COMPUTATION_SHEETS),
    ):
        clash = codes & set(no_comp)
        assert not clash, f"D0 编码误登 {name} 无计算表：{sorted(clash)}"
    for base, sheet_map in CYCLE_SHEET_FORMULAS.items():
        if base.startswith("D"):
            clash = codes & set(sheet_map)
            assert not clash, f"D0 编码误入公式管理服务目录 {base}：{sorted(clash)}"


def test_exemption_covers_all_d0_codes_in_overrides():
    """overrides 里所有 D0 编码必须都在豁免声明里（新增函证页须同步声明）。"""
    overrides = _overrides()
    d0_codes = {k for k in overrides if k == "D0" or k.startswith("D0-")}
    missing = d0_codes - {c.strip().upper() for c in D0_CONFIRMATION_EXEMPTION}
    assert not missing, f"overrides 里有 D0 编码未进豁免声明（新增函证页须更新 D0_CONFIRMATION_EXEMPTION）：{sorted(missing)}"


@pytest.mark.parametrize("code", sorted(D0_CONFIRMATION_EXEMPTION))
def test_d0_component_type_is_confirmation_family(code):
    """豁免的每个编码必须仍是 confirmation- 组件族；改回 checklist 形态时应移出豁免、进目录。"""
    declared = D0_CONFIRMATION_EXEMPTION[code]
    assert declared.startswith("confirmation-"), (
        f"{code} 的组件族 {declared} 不再是 confirmation-* —— D0 架构分工已变化，"
        "请把它移出 D0_CONFIRMATION_EXEMPTION 并挂进对应循环的公式目录")


def test_exemption_documented_reason_present():
    """声明模块注释里必须有架构分工理由（防后人把它当可随意删除的死代码）。"""
    source = (REPO / "backend" / "app" / "routers" / "wp_surfaced_d.py").read_text(encoding="utf-8")
    for needle in ("confirmation-v1", "checklist_responses", "架构分工"):
        assert needle in source, f"wp_surfaced_d.py 豁免注释缺少理由关键词：{needle}"
