"""E1-3 银行明细值来源：逐值锁死前端 useE1BankDetail 口径。"""
from __future__ import annotations

import json

from app.services.formula_hub.e1_bank_values import (
    AGGREGATE_ROW,
    BANK_ROWS_ITEM,
    bank_detail_records,
    bank_rows,
)

WP = "wp-e1-bank"


def _responses(rows, variant="multi"):
    return {
        BANK_ROWS_ITEM: {"remark": json.dumps(rows, ensure_ascii=False)},
        "E1-bank-variant": {"remark": variant},
    }


def _flat(rows, variant="multi"):
    return {BANK_ROWS_ITEM: json.dumps(rows, ensure_ascii=False), "E1-bank-variant": variant}


def _records(rows, variant="multi"):
    return {record[0]: record for record in bank_detail_records(WP, _responses(rows, variant))}


def _key(row, field):
    return f"wp:{WP}:{BANK_ROWS_ITEM}:{row}:{field}"


def _six_totals(rows):
    fields = ("opening", "increase", "decrease", "ending", "adjustment", "audited")
    out = {}
    for row in rows:
        acc = out.setdefault((row.section, row.group), {field: 0.0 for field in fields})
        for field in fields:
            acc[field] += row.values[field]
    return out


def test_multi_three_fx_forms_recalculate_all_six_columns_before_grouping():
    """形态 A/B/C；分组小计必须累加 recalcRow 后的本位币列，不能累加原始列。"""
    raw = [
        {"id": "base", "section": "principal", "group": "institution", "bankName": "人民币户",
         "opening": 100, "increase": 30, "decrease": 10, "adjustment": 5,
         "fxCurrency": "人民币", "fxRate": 1},
        {"id": "fc", "section": "principal", "group": "finance", "bankName": "美元户",
         "opening": 1, "increase": 2, "decrease": 3, "adjustment": 4,
         "openingFc": 100, "increaseFc": 20, "decreaseFc": 5, "adjustmentFc": 3,
         "fxCurrency": "USD", "fxRate": 7.2},
        {"id": "pending", "section": "principal", "group": "other", "bankName": "待录汇率户",
         "fxCurrency": "USD", "fxRate": 0},
    ]
    rows = bank_rows(_flat(raw))
    assert rows is not None
    assert [row.form for row in rows] == ["base-identity", "fc-authoritative", "foreign-pending"]
    assert rows[0].values == {
        "opening": 100.0, "increase": 30.0, "decrease": 10.0, "ending": 120.0,
        "adjustment": 5.0, "audited": 125.0, "endingFc": 120.0, "auditedFc": 120.0,
    }
    assert rows[1].values == {
        "opening": 720.0, "increase": 144.0, "decrease": 36.0, "ending": 828.0,
        "adjustment": 21.6, "audited": 849.6, "endingFc": 115.0, "auditedFc": 118.0,
    }
    assert rows[2].values == {field: 0.0 for field in rows[2].values}
    totals = _six_totals(rows)
    assert totals[("principal", "institution")] == {
        "opening": 100.0, "increase": 30.0, "decrease": 10.0,
        "ending": 120.0, "adjustment": 5.0, "audited": 125.0,
    }
    assert totals[("principal", "finance")]["opening"] == 720.0
    assert totals[("principal", "finance")]["audited"] == 849.6


def test_multi_records_only_meaningful_rows_and_cross_totals_use_aggregate_layout():
    raw = [
        {"id": "base", "section": "principal", "group": "institution", "bankName": "人民币户",
         "opening": 100, "increase": 30, "decrease": 10, "adjustment": 5, "fxCurrency": "CNY"},
        {"id": "fc", "section": "principal", "group": "finance", "bankName": "美元户",
         "openingFc": 100, "increaseFc": 20, "decreaseFc": 5, "adjustmentFc": 3,
         "fxCurrency": "USD", "fxRate": 7.2},
        {"id": "pending", "section": "principal", "group": "other", "bankName": "待录户",
         "fxCurrency": "USD", "fxRate": 0},
    ]
    records = _records(raw)
    assert records[_key("base", "ending")][1] == 120.0
    assert records[_key("base", "audited")][1] == 125.0
    assert _key("base", "endingRmb") not in records
    assert records[_key("fc", "ending")][1] == 828.0
    assert records[_key("fc", "audited")][1] == 849.6
    assert records[_key("fc", "endingRmb")][1] == 828.0
    assert all(f":pending:{field}" not in key for key in records for field in ("ending", "audited", "endingRmb"))

    principal = records[_key(AGGREGATE_ROW, "principalTotal")]
    other = records[_key(AGGREGATE_ROW, "otherTotal")]
    assert principal[1] == 948.0
    assert [part["value"] for part in principal[2]] == [120.0, 828.0]
    assert other[1] == 0.0
    assert [part["value"] for part in other[2]] == [0.0]


def test_rmb_variant_uses_base_columns_and_does_not_fabricate_fx_record():
    raw = [{"id": "rmb", "section": "principal", "group": "institution", "bankName": "人民币户",
            "opening": 50, "increase": 10, "decrease": 2, "adjustment": 3,
            "openingFc": 900, "increaseFc": 100, "decreaseFc": 50, "adjustmentFc": 7, "fxRate": 6.5}]
    rows = bank_rows(_flat(raw, "rmb"))
    assert rows is not None
    assert rows[0].form == "rmb"
    assert rows[0].values["ending"] == 58.0
    assert rows[0].values["audited"] == 61.0
    records = _records(raw, "rmb")
    assert records[_key("rmb", "ending")][1] == 58.0
    assert records[_key("rmb", "audited")][1] == 61.0
    assert _key("rmb", "endingRmb") not in records
    assert records[_key(AGGREGATE_ROW, "principalTotal")][1] == 58.0


def test_missing_and_duplicate_ids_skip_unstable_row_records_but_stay_in_totals():
    raw = [
        {"section": "principal", "group": "institution", "bankName": "缺 id", "opening": 10},
        {"id": "dup", "section": "principal", "group": "institution", "bankName": "重复一", "opening": 20},
        {"id": "dup", "section": "principal", "group": "institution", "bankName": "重复二", "opening": 30},
        {"id": "legacy", "section": "weird", "group": "bank", "bankName": "历史行", "opening": 40},
    ]
    rows = bank_rows(_flat(raw, "rmb"))
    assert rows is not None
    assert (rows[3].section, rows[3].group) == ("principal", "institution")
    records = _records(raw, "rmb")
    assert records[_key("dup", "ending")][1] == 20.0
    assert records[_key("legacy", "ending")][1] == 40.0
    assert not any(":未命名" in key for key in records)
    assert records[_key(AGGREGATE_ROW, "principalTotal")][1] == 100.0
    assert sum(key.endswith(":ending") for key in records) == 2


def test_blank_zero_row_is_skipped_but_named_zero_account_is_real():
    raw = [
        {"id": "blank", "section": "principal", "group": "institution"},
        {"id": "named", "section": "principal", "group": "institution", "bankName": "零余额户"},
    ]
    records = _records(raw, "rmb")
    assert _key("blank", "ending") not in records
    assert records[_key("named", "ending")][1] == 0.0
    assert records[_key("named", "audited")][1] == 0.0
    assert records[_key(AGGREGATE_ROW, "principalTotal")][1] == 0.0


def test_fc_authoritative_with_zero_rate_is_missing_required_input_not_zero_value():
    raw = [{"id": "zero-rate", "section": "principal", "group": "institution", "bankName": "美元户",
            "fxCurrency": "USD", "fxRate": 0, "openingFc": 100}]
    records = _records(raw)
    assert _key("zero-rate", "ending") not in records
    assert _key("zero-rate", "audited") not in records
    assert _key("zero-rate", "endingRmb") not in records
    assert records[_key(AGGREGATE_ROW, "principalTotal")][1] == 0.0


def test_missing_or_invalid_row_payload_produces_no_records():
    for remark in (None, "", "not-json", "{}", "[]"):
        responses = ({BANK_ROWS_ITEM: {"remark": remark}} if remark is not None else {})
        assert bank_detail_records(WP, responses) == []
