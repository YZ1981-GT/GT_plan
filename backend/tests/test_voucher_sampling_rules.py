"""一键抽凭科目规则：目录结构性规则守卫 + 默认值文件校验（spec voucher-sampling-subject-rules 任务 1）。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.services import voucher_sampling_rules as rules
from app.services.voucher_sampling_batch import BATCH_TARGETS as HOST_TARGETS
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS, target_by_item

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "backend" / "data"
WORKPAPER_SRC = REPO / "audit-platform" / "frontend" / "src" / "components" / "workpaper"

# 截止表：criteria 键、格式、默认取侧（账到单据 pre / 单据到账 post；L8-5 按期前 / 期后固定）
EXPECTED_CUTOFF = {
    "I2-13-rows": ("I2-13-sample-criteria", "cycle", "pre"),
    "I2-14-rows": ("I2-14-sample-criteria", "cycle", "post"),
    "I6-5-rows": ("I6-5-sample-criteria", "cycle", "pre"),
    "I6-6-rows": ("I6-6-sample-criteria", "cycle", "post"),
    "K8-6-rows": ("K8-6-criteria", "k8", "pre"),
    "K8-7-rows": ("K8-7-criteria", "k8", "post"),
    "L8-5-pre-period": ("L8-5-cutoff-window", "window", "pre"),
    "L8-5-post-period": ("L8-5-cutoff-window", "window", "post"),
    "D4-17-rows": ("D4-17-cutoff-window", "window", "pre"),
    "D4-18-rows": ("D4-18-cutoff-window", "window", "post"),
    # E1-21 / E1-22 读写页面截止取数面板的参数键，页面面板默认两侧
    "E1-cutoff-bank-rows": ("E1-cutoff-params-bank", "panel", "both"),
    "E1-cutoff-other-rows": ("E1-cutoff-params-other", "panel", "both"),
}


def test_host_reexports_the_same_catalog():
    assert HOST_TARGETS is BATCH_TARGETS
    assert len({t.item_id for t in BATCH_TARGETS}) == len(BATCH_TARGETS)


def test_every_target_rule_is_well_formed():
    problems = {t.item_id: rules.target_problems(t) for t in BATCH_TARGETS}
    assert {k: v for k, v in problems.items() if v} == {}
    assert {rules.declared_kind(t) for t in BATCH_TARGETS} <= set(rules.DECLARED_KINDS)


def test_target_problems_catches_bad_rules():
    from app.services.voucher_sampling_batch_targets import BatchTarget

    assert rules.target_problems(BatchTarget("X", "x", "array", "d1", "x", kind="sample"))
    assert rules.target_problems(BatchTarget("X", "x", "array", "d1", "x", kind="cutoff", cutoff_side="pre"))
    assert rules.target_problems(BatchTarget("X", "x", "array", "d1", "x", criteria_key="X-criteria"))
    assert rules.target_problems(BatchTarget(
        "X", "x", "array", "d1", "x", kind="cutoff", criteria_key="k", cutoff_side="pre", period="post",
    ))
    assert rules.target_problems(BatchTarget("X", "x", "array", "d1", "x", sub_accounts=("",)))


def test_cutoff_tables_have_criteria_keys_and_default_sides():
    cutoff = {t.item_id: t for t in BATCH_TARGETS if rules.declared_kind(t) == "cutoff"}
    assert set(cutoff) == set(EXPECTED_CUTOFF)
    for item_id, target in cutoff.items():
        key, fmt, side = EXPECTED_CUTOFF[item_id]
        assert (target.criteria_key, rules.criteria_format_of(target), target.cutoff_side) == (key, fmt, side), item_id
    assert rules.cutoff_side_fixed(cutoff["L8-5-pre-period"])
    assert rules.cutoff_side_fixed(cutoff["L8-5-post-period"])
    assert not rules.cutoff_side_fixed(cutoff["I2-13-rows"])
    assert cutoff["L8-5-pre-period"].cutoff_date_key == "L8-5-reportDate"
    assert cutoff["D4-17-rows"].cutoff_date_key == "D4-17-cutoff-date"
    assert cutoff["D4-18-rows"].cutoff_date_key == "D4-18-cutoff-date"
    assert not rules.cutoff_side_fixed(cutoff["D4-18-rows"])


def test_existing_page_criteria_keys_are_what_the_pages_store():
    """cycle / k8 格式读写页面已有的键；页面改了键名，这里要跟着改，否则一键抽凭读不到页面参数。"""
    sources = "\n".join(
        p.read_text(encoding="utf-8")
        for sub in ("composables", "k8", "l8", "d4")
        for p in (WORKPAPER_SRC / sub).rglob("*")
        if p.suffix in (".ts", ".vue")
    )
    for target in BATCH_TARGETS:
        if rules.declared_kind(target) != "cutoff":
            continue
        if rules.criteria_format_of(target) in ("cycle", "k8"):
            assert f"'{target.criteria_key}'" in sources, target.item_id
        if target.cutoff_date_key:
            assert f"'{target.cutoff_date_key}'" in sources, target.item_id


def test_exception_rules():
    assert rules.declared_kind(target_by_item("E1-largecheck-pack")) == "large"
    assert rules.declared_kind(target_by_item("D4-14-transactions")) == "walkthrough"
    assert target_by_item("F2-33-rows").side == "debit"
    assert target_by_item("F2-34-rows").side == "credit"
    for item_id in ("K3-5-row-vouchers", "K3-6-row-vouchers"):
        assert rules.declared_kind(target_by_item(item_id)) == "anchored"
    # 没写 kind：期后表推为 post，其余 detail
    assert rules.declared_kind(target_by_item("D2-vc-post-rows")) == "post"
    assert rules.declared_kind(target_by_item("D2-vc-current-rows")) == "detail"
    assert rules.declared_kind(target_by_item("K1-12-voucher-check")) == "detail"


def test_f2_56_sub_account_is_contract_fulfilment_cost():
    assert target_by_item("F2-56-rows").sub_accounts == ("1472",)
    chart = json.loads((DATA / "standard_account_chart.json").read_text(encoding="utf-8"))
    rows = chart["accounts"] if isinstance(chart, dict) else chart
    assert {r["code"]: r["name"] for r in rows}.get("1472") == "合同履约成本"
    mapping = json.loads((DATA / "wp_account_mapping.json").read_text(encoding="utf-8"))["mappings"]
    by_code = {m["wp_code"]: m for m in mapping}
    assert by_code["F2-56"]["account_codes"] == ["1472"]
    assert "1472" in by_code["F2"]["account_codes"]


def test_rules_file_is_valid():
    data = rules.load_rules()
    assert data["version"]
    assert rules.rule_version() == data["version"]
    d = data["defaults"]
    assert (d["method"], d["risk"], d["key_ratio"], d["key_cap"], d["key_top_n"]) == ("mus", "medium", 0.5, 20, 5)
    assert (d["full_check_max"], d["walkthrough_size"]) == (10, 2)
    assert d["cutoff"] == {"days_before": 5, "days_after": 5, "exclude_closing": True, "amount_min": 0}


@pytest.mark.parametrize("patch", [
    lambda d: d["defaults"].update(method="stratified"),
    lambda d: d["defaults"].update(risk="extreme"),
    lambda d: d["defaults"].update(key_ratio=0),
    lambda d: d["defaults"].update(key_cap=101),
    lambda d: d["defaults"]["cutoff"].update(days_after=61),
    lambda d: d["defaults"]["cutoff"].update(exclude_closing="yes"),
    lambda d: d["defaults"]["size_table"][1].update(max_rows=40),
    lambda d: d["defaults"]["size_table"][-1].update(max_rows=5000),
    lambda d: d["defaults"]["size_table"][0].update(low=11),
    lambda d: d.update(version=""),
])
def test_validate_rules_rejects_bad_defaults(patch):
    data = rules.load_rules()
    patch(data)
    with pytest.raises(rules.RulesError):
        rules.validate_rules(data)


def test_load_rules_rereads_after_file_changes(tmp_path, monkeypatch):
    path = tmp_path / "rules.json"
    data = rules.load_rules()
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(rules, "RULES_PATH", path)
    monkeypatch.setattr(rules, "_cache", None)
    assert rules.rule_version() == data["version"]
    data["version"] = "test.2"
    path.write_text(json.dumps(data), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    assert rules.rule_version() == "test.2"
    rules.load_rules()["version"] = "changed"  # 返回副本
    assert rules.rule_version() == "test.2"


@pytest.mark.parametrize(("rest", "risk", "scale", "expected"), [
    (0, "medium", "1", 0),
    (11, "low", "1", 5),
    (50, "medium", "1", 8),
    (51, "medium", "1", 12),
    (250, "high", "1", 20),
    (251, "medium", "1", 20),
    (1000, "high", "1", 30),
    (1001, "medium", "1", 25),
    (282_000, "high", "1", 40),
    (11, "low", "0.5", 3),
    (2000, "medium", "1.5", 38),
])
def test_size_from_table(rest, risk, scale, expected):
    assert rules.size_from_table(rest, risk, scale=scale) == expected


def test_size_from_table_rejects_bad_input():
    with pytest.raises(ValueError):
        rules.size_from_table(100, "extreme")
    with pytest.raises(ValueError):
        rules.size_from_table(100, "low", scale="0")


def test_resolve_kind_full_check():
    detail = target_by_item("D2-vc-current-rows")
    assert rules.resolve_kind(detail) == "detail"
    assert rules.resolve_kind(detail, 10) == "full"
    assert rules.resolve_kind(detail, 11) == "detail"
    assert rules.resolve_kind(detail, 0) == "detail"
    assert rules.resolve_kind(target_by_item("D4-14-transactions"), 3) == "walkthrough"
    assert rules.resolve_kind(target_by_item("I2-13-rows"), 4) == "full"
    assert set(rules.KIND_LABELS) == set(rules.KINDS)
