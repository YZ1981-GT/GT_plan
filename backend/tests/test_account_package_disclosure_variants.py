"""科目工作包的附注披露 sheet 上市 / 国企成对登记（backend/data/account_package_registry.json）。

工作包登记了 sheets 时，底稿页签只按登记表出（wp_render_config 用 pkg_sheets 顶替分类）。D2 原先只登记了
「附注披露信息(上市公司)」⇒ 国企项目的 D2 底稿看不到国企披露页签，进来默认是上市版、校对附注读 五、5 直接 404。
"""
from __future__ import annotations

import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "data" / "account_package_registry.json"


def _packages() -> list[dict]:
    data = json.loads(REGISTRY.read_bytes())
    items = data.get("packages") if isinstance(data, dict) else data
    return [p for p in items or [] if isinstance(p, dict)]


def test_disclosure_sheets_are_registered_in_listed_soe_pairs() -> None:
    unpaired = {}
    for p in _packages():
        names = [s["sheet_name"] for s in p.get("sheets") or [] if s.get("sheet_type") == "disclosure"]
        listed = [n for n in names if "上市" in n]
        soe = [n for n in names if "国企" in n]
        if len(listed) != len(soe):
            unpaired[p.get("account_package_id")] = names
    assert unpaired == {}, f"附注披露 sheet 上市 / 国企没有成对登记：{unpaired}"


def test_d2_registers_both_disclosure_sheets() -> None:
    d2 = next(p for p in _packages() if p.get("primary_wp_code") == "D2")
    names = {s["sheet_name"] for s in d2["sheets"] if s.get("sheet_type") == "disclosure"}
    assert names == {"附注披露信息(上市公司)", "附注披露信息(国企)"}
