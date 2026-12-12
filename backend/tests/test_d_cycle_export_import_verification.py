"""D 类底稿的渲染登记（wp_code_overrides.json ↔ wp_account_mapping.json ↔ component_capabilities.json）。

本文件原先（2026-07）断言 D 类走通用 d-form-table / audit-sheet、D0 走 confirmation-hub ——
之后 D1~D7 各自改成专属组件（d1-notes-receivable …）、D0 函证改为按 sheet 渲染（提交 807f1d098
「D0 函证底稿移除 confirmation-hub override，改 HTML 多 sheet 渲染」），旧断言 54 条长期红、不再守任何东西。
2026-12-11 按现行设计重写，守的仍是同一件事：每张 D 类底稿都有一个真实存在、两端都有的渲染类型。

判据：
  ① wp_account_mapping 里 49 条 D 类底稿除 D0 外都在 wp_code_overrides 登记（D0 不登记是有意的，见上）；
  ② 登记的类型都在 component_capabilities 里且 status=active，前端有组件；
  ③ D1~D7 的底稿（含审定表 D{n}-1）都走本科目的专属组件，D0-x 走 confirmation-* 函证组件；
  ④ 其他循环的函证枢纽 X0 仍是 confirmation-hub，D0 是唯一例外（防止有人照着 E0~L0 把 D0 加回去）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.services.wp_classification_service import _WP_CODE_OVERRIDE

_BACKEND = Path(__file__).resolve().parent.parent
_MAPPING_PATH = _BACKEND / "data" / "wp_account_mapping.json"
_CAPS_PATH = _BACKEND / "app" / "data" / "component_capabilities.json"
#: D 类各科目的专属组件
_DEDICATED = {"D1": "d1-notes-receivable", "D2": "d2-accounts-receivable", "D3": "d3-prepaid-accounts",
              "D4": "d4-operating-revenue", "D5": "d5-receivables-financing", "D6": "d6-contract-assets",
              "D7": "d7-contract-liabilities"}
#: 不在 wp_code_overrides 登记、按 sheet 分发的 D 类底稿
_NOT_OVERRIDDEN = {"D0"}


@pytest.fixture(scope="module")
def d_codes() -> list[str]:
    data = json.loads(_MAPPING_PATH.read_bytes())
    rows = data.get("mappings", data) if isinstance(data, dict) else data
    return [e["wp_code"] for e in rows if e.get("cycle") == "D"]


@pytest.fixture(scope="module")
def capabilities() -> dict:
    return json.loads(_CAPS_PATH.read_bytes())["components"]


def test_d_class_mapping_has_49_codes_all_starting_with_d(d_codes):
    assert len(d_codes) == 49 and all(c.startswith("D") for c in d_codes)


def test_every_d_code_except_d0_is_registered(d_codes):
    missing = [c for c in d_codes if c not in _WP_CODE_OVERRIDE and c not in _NOT_OVERRIDDEN]
    assert missing == [], f"D 类底稿没有登记渲染类型：{missing}"
    assert not (_NOT_OVERRIDDEN & set(_WP_CODE_OVERRIDE)), "D0 按 sheet 渲染，不应再登记整本类型"


def test_registered_types_exist_and_are_active_with_frontend_component(d_codes, capabilities):
    bad = {}
    for code in d_codes:
        ct = _WP_CODE_OVERRIDE.get(code)
        if ct is None:
            continue
        cap = capabilities.get(ct)
        if not cap or cap.get("status") != "active" or not cap.get("has_frontend_component"):
            bad[code] = ct
    assert bad == {}, f"登记的渲染类型不存在 / 未启用 / 前端没有组件：{bad}"


def test_d1_to_d7_use_their_dedicated_component_and_d0_sheets_use_confirmation(d_codes):
    for code in d_codes:
        if code in _NOT_OVERRIDDEN:
            continue
        head = re.match(r"D\d", code).group(0)
        ct = _WP_CODE_OVERRIDE[code]
        if head == "D0":
            assert ct.startswith("confirmation-"), (code, ct)
        else:
            assert ct == _DEDICATED[head], (code, ct)
    for n in range(1, 8):
        assert _WP_CODE_OVERRIDE[f"D{n}-1"] == _DEDICATED[f"D{n}"], f"审定表 D{n}-1"


def test_other_cycles_keep_confirmation_hub_d0_is_the_only_exception():
    hubs = {k for k, v in _WP_CODE_OVERRIDE.items() if v == "confirmation-hub"}
    assert {"E0", "F0", "G0", "H0", "K0", "L0"} <= hubs and "D0" not in hubs
