"""公式管理刷新附注的复盘修复（spec disclosure-dynamic-rows-from-workpaper R11）。"""
from __future__ import annotations

import json
from pathlib import Path

from app.services.note_source_resolvers import resolver_miss_detail
from app.services.note_wp_mapping_service import summarize_blocked_writes

DATA = Path(__file__).resolve().parents[1] / "data" / "note_template_bindings.json"


def test_summary_splits_design_blocks_from_real_ones():
    blocked = [
        {"section": "八、1", "reason_code": "inactive_container"},
        {"section": "八、1", "reason_code": "inactive_container"},
        {"section": "八、5", "reason_code": "inactive_container"},
        {"section": "八、7", "reason_code": "pushed_cell"},
        {"section": "八、9", "reason_code": "unknown_entry"},
        {"section": "八、9", "reason_code": "unknown_entry"},
    ]
    s = summarize_blocked_writes(blocked)
    assert s["projection_covered_sections"] == ["八、1", "八、5"]
    assert s["needs_attention"] == {"pushed_cell": 1, "unknown_entry": 2}
    assert s["needs_attention_count"] == 3
    assert summarize_blocked_writes(None)["needs_attention_count"] == 0


def test_resolver_miss_detail_names_row_source_and_accounts():
    text = resolver_miss_detail("合同资产", {"source": "trial_balance", "account_codes": ["1141"]})
    assert "合同资产" in text and "trial_balance" in text and "1141" in text and "未声明缺码归零" in text
    zero = resolver_miss_detail("合同资产", {"source": "trial_balance", "account_codes": ["1141"], "missing_policy": "zero"})
    assert "未声明缺码归零" not in zero
    assert resolver_miss_detail("", {}) == ""


def test_other_noncurrent_assets_contract_asset_row_is_zero_when_account_absent():
    payload = json.loads(DATA.read_text(encoding="utf-8"))
    cells = []
    for section, sb in payload["bindings"].items():
        for table in sb.get("tables", []):
            if table.get("table_name") == "其他非流动资产":
                for label, row in table.get("rows", {}).items():
                    cell = (row.get("binding") or {}).get("closing_balance") or {}
                    if cell.get("source") == "trial_balance":
                        cells.append((section, label, cell.get("missing_policy")))
    assert cells, "防空转：其他非流动资产表应有取试算表的格"
    assert all(policy == "zero" for _, _, policy in cells), cells
