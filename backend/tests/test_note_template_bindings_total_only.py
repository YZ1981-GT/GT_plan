"""附注生成 binding 的单写入方与缺码策略守卫。"""

from __future__ import annotations

import json
from pathlib import Path


_DATA = Path(__file__).resolve().parents[1] / "data" / "note_template_bindings.json"
_TOTAL_ONLY = {
    "应付职工薪酬": {"2211"},
    "应付职工薪酬列示": {"2211"},
    "资本公积": {"4002"},
    "盈余公积": {"4101"},
}
_ZERO_TABLES = {
    "油气资产",
    "外币货币性项目",
    "筹资活动产生的各项负债的变动情况",
    "现金和现金等价物的构成",
    "资产负债表中的列报项目和相关信息",
}


def _cells():
    payload = json.loads(_DATA.read_text(encoding="utf-8"))
    for section, section_binding in payload["bindings"].items():
        for table in section_binding.get("tables", []):
            table_name = str(table.get("table_name") or "").strip()
            for label, row in table.get("rows", {}).items():
                for key, cell in (row.get("binding") or {}).items():
                    yield section, table_name, label, key, cell


def test_total_only_tables_have_no_automatic_detail_binding():
    expected_tables = {
        ("八、40", "应付职工薪酬列示"),
        ("八、60", "资本公积"),
        ("八、62", "盈余公积"),
        ("五、40", "应付职工薪酬"),
        ("五、55", "资本公积"),
        ("五、59", "盈余公积"),
    }
    seen_tables = set()
    violations = []
    for section, table, label, key, cell in _cells():
        if table in _TOTAL_ONLY:
            seen_tables.add((section, table))
        if (
            table in _TOTAL_ONLY
            and set(cell.get("account_codes") or []) == _TOTAL_ONLY[table]
            and cell.get("source") != "manual"
        ):
            violations.append((section, table, label, key, cell.get("source")))
    assert seen_tables == expected_tables
    assert violations == []


def test_missing_zero_policy_is_limited_to_optional_business_tables():
    policy_cells = [item for item in _cells() if item[-1].get("missing_policy") == "zero"]
    assert policy_cells, "生成产物必须包含显式缺码归零策略"
    assert {item[1] for item in policy_cells} == _ZERO_TABLES
    assert all(item[-1].get("source") == "trial_balance" for item in policy_cells)
