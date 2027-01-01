"""一键抽凭写入后的底稿抽样方法学（spec voucher-sampling-subject-rules 任务 10，R6.1）。"""

from __future__ import annotations

import json
from decimal import Decimal

from app.services import voucher_sampling_batch_methodology as bm
from app.services.voucher_sampling_batch import target_by_item


def _item(debit=None, credit=None):
    return {"debit_amount": debit, "credit_amount": credit}


def _entry(item_id, *, method="mus", items=None, population=100, amount=Decimal("1000"), threshold="500.00",
           seed=7, batch="b1"):
    return bm.table_entry(
        target=target_by_item(item_id), method=method, items=items or [_item("100"), _item(None, "-50")],
        population_count=population, plan_resolved={"kind": "detail", "threshold": threshold},
        amount=amount, seed=seed, batch_id=batch, dataset_id="ds")


def test_table_entry_counts_magnitude_and_coverage():
    e = _entry("F3-7-debit-rows")
    assert e["sampleSize"] == 2 and e["sampleAmount"] == "150"
    assert e["coverageRate"] == 0.15 and e["threshold"] == "500.00" and e["randomSeed"] == "7"
    assert e["sheetName"] and e["kind"] == "detail"
    # 总体金额取不到：不写覆盖率（宁缺勿造）
    assert _entry("F3-7-debit-rows", amount=None)["coverageRate"] is None


def test_table_entry_keeps_the_sampling_trace():
    resolved = {
        "kind": "detail", "risk": "high", "threshold": "800", "threshold_source": "pm",
        "threshold_raised_from": "500", "key_hits": 12, "key_taken": 2, "key_unchecked": 10,
        "size_basis": {"rest_rows": 40}, "closing_excluded": 7, "random_topup": 1,
        "notes": ["结转凭证 7 笔已排除"], "closing": True,
    }
    entry = bm.table_entry(
        target=target_by_item("K8-5-amort-rows"), method="mus", items=[_item("10")],
        population_count=80, plan_resolved=resolved, amount=Decimal("900"), seed=3,
        batch_id="b", dataset_id="ds", account_codes=["6601", "6602"],
    )
    assert entry["risk"] == "high" and entry["thresholdSource"] == "pm"
    assert entry["thresholdRaisedFrom"] == "500" and entry["keyHits"] == 12 and entry["keyTaken"] == 2
    assert entry["keyUnchecked"] == 10 and entry["restRows"] == 40 and entry["closingExcluded"] == 7
    assert entry["randomTopup"] == 1 and entry["notes"] == ["结转凭证 7 笔已排除"]
    assert entry["populationKey"] == "6601,6602||||1|ds"


def test_shared_population_is_counted_once():
    one = _entry("K8-5-amort-rows", population=80, amount=Decimal("900"))
    other = _entry("K8-8-voucher-check", population=80, amount=Decimal("900"))
    one["populationKey"] = other["populationKey"] = "6601"
    merged = bm.merge_methodology(json.dumps(bm.merge_methodology(None, one, ["6601"])), other, ["6601"])
    assert merged["populationCount"] == 80 and merged["populationAmount"] == "900"
    assert merged["sampleSize"] == 4  # 样本仍按表相加


def test_population_amount_adds_post_pass_or_falls_back():
    assert bm.population_amount({"population_amount": "100", "post_pass": {"population_amount": "20.5"}}) == Decimal("120.5")
    assert bm.population_amount({"population_amount": "100", "post_pass": {}}) is None
    assert bm.population_amount(None, "33") == Decimal("33")
    assert bm.population_amount(None, None) is None


def test_merge_keeps_other_tables_and_sums():
    first = bm.merge_methodology(None, _entry("F3-7-debit-rows"), ["2201"])
    assert first["source"] == "batch" and first["threshold"] == "500.00" and first["randomSeed"] == "7"
    second = bm.merge_methodology(json.dumps(first), _entry("F3-7-credit-rows", method="random", seed=9,
                                                            batch="b2"), ["2201"])
    assert [t["itemId"] for t in second["tables"]] == ["F3-7-debit-rows", "F3-7-credit-rows"]
    assert second["samplingMethod"] == "mixed" and second["sampleSize"] == 4 and second["populationCount"] == 200
    assert second["populationAmount"] == "2000" and second["coverageRate"] == 0.15
    assert second["threshold"] is None and second["randomSeed"] is None  # 多表时阈值 / 种子看各表
    assert second["batchId"] == "b2" and second["accountCodes"] == ["2201"]
    # 同一张表再抽一次：替换该表那一条，不重复
    again = bm.merge_methodology(json.dumps(second), _entry("F3-7-debit-rows", seed=11), ["2201"])
    assert [t["itemId"] for t in again["tables"]] == ["F3-7-credit-rows", "F3-7-debit-rows"]
    assert again["tables"][-1]["randomSeed"] == "11"


def test_merge_ignores_engine_written_methodology():
    """页面抽凭引擎写的方法学（没有 source=batch）：一键抽凭从空开始，不把旧字段混进来。"""
    engine = json.dumps({"samplingMethod": "random", "sampleSize": 9, "accountCodes": ["1122"]})
    merged = bm.merge_methodology(engine, _entry("F3-7-debit-rows"), ["2201"])
    assert len(merged["tables"]) == 1 and merged["sampleSize"] == 2 and merged["accountCodes"] == ["2201"]
    assert bm.merge_methodology("not json", _entry("F3-7-debit-rows"), [])["sampleSize"] == 2


def test_uniform_amount_only_when_single_pass_and_uncapped():
    d1 = target_by_item("D1-sampling-vouching-rows")
    items = [_item("1")] * 3
    stats = {"population_amount": "900", "sample_count": 3}
    assert bm.uniform_population_amount(d1, stats, items, has_plan=False) == "900"
    assert bm.uniform_population_amount(d1, {**stats, "frame_capped": True}, items, has_plan=False) is None
    assert bm.uniform_population_amount(d1, {**stats, "sample_count": 4}, items, has_plan=False) is None
    assert bm.uniform_population_amount(d1, stats, items, has_plan=True) is None
    assert bm.methodology_item_id("G10") == "G10-sampling-methodology"
