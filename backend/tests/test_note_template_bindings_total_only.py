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
    "其他非流动资产",
    "所有权和使用权受到限制的资产",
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
    # 子集而非相等：表里的明细若共用同一科目取数已改为手工（见下一条用例），这张表就不再有自动格可归零（油气资产）
    assert {item[1] for item in policy_cells} <= _ZERO_TABLES
    assert all(item[-1].get("source") == "trial_balance" for item in policy_cells)


def _generator():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "scripts" / "generate_note_template_bindings.py"
    spec = importlib.util.spec_from_file_location("_gen_note_template_bindings", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_table_shares_one_account_binding_across_detail_rows():
    """同一张表里多条明细行绑同一个试算表取数 = 每行都写科目余额、合计放大成行数倍（2026-12 实测投资性房地产 /
    无形资产 / 应交税费 / 受限货币资金）。生成器把这类格改为手工占位；产物里不得再有。"""
    gen = _generator()
    payload = json.loads(_DATA.read_text(encoding="utf-8"))
    offenders = []
    manualized = 0
    for section, section_binding in payload["bindings"].items():
        for table in section_binding.get("tables", []):
            groups = gen.shared_account_groups(table.get("rows") or {})
            offenders += [(section, table.get("table_name"), key[0], labels) for key, labels in groups.items()]
            for row in (table.get("rows") or {}).values():
                for cell in (row.get("binding") or {}).values():
                    manualized += cell.get("todo") == gen.SHARED_ACCOUNT_TODO
    assert offenders == [], offenders[:5]
    assert manualized > 0, "防空转：产物里应能看到被改为手工的共用科目格"


def test_shared_account_detector_flags_duplicates_and_spares_distinct_codes():
    gen = _generator()
    tb = lambda codes: {"source": "trial_balance", "field": "audited_amount", "account_codes": codes, "mode": "auto"}  # noqa: E731
    rows = {
        "房屋": {"row_type": "data", "binding": {"closing_balance": tb(["1521"])}},
        "土地": {"row_type": "data", "binding": {"closing_balance": tb(["1521"])}},
        "库存现金": {"row_type": "data", "binding": {"closing_balance": tb(["1001"])}},
        "合计": {"row_type": "total", "formula": "sum(detail)", "mode": "auto"},
    }
    groups = gen.shared_account_groups(rows)
    assert list(groups.values()) == [["房屋", "土地"]]
    gen._manualize_shared_account_rows(rows)
    assert rows["房屋"]["binding"]["closing_balance"]["source"] == "manual"
    assert rows["土地"]["binding"]["closing_balance"]["mode"] == "manual"
    assert rows["库存现金"]["binding"]["closing_balance"]["source"] == "trial_balance", "科目不同的明细行保持自动"
