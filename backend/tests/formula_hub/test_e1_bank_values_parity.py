"""E1-3 银行明细：后端逐值对拍真实前端 useE1BankDetail 生成夹具。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub.e1_bank_values import AGGREGATE_ROW, BANK_ROWS_ITEM, bank_detail_records, bank_rows
from app.services.formula_push.bindings import e1_calc

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "e1_bank_values_parity.json"
WP = "wp-e1-bank-parity"
VALUE_FIELDS = ("opening", "increase", "decrease", "ending", "adjustment", "audited", "endingFc", "auditedFc")
TOTAL_FIELDS = ("opening", "increase", "decrease", "ending", "adjustment", "audited")


def _cases():
    return json.loads(FIXTURE.read_text("utf-8"))


def _flat(case):
    return {BANK_ROWS_ITEM: json.dumps(case["inputRows"], ensure_ascii=False), "E1-bank-variant": case["variant"]}


def _nested(case):
    return {key: {"remark": value} for key, value in _flat(case).items()}


def _record_values(case):
    return {record[0]: record[1] for record in bank_detail_records(WP, _nested(case))}


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_recalc_rows_match_frontend(case):
    rows = bank_rows(_flat(case))
    assert rows is not None
    expected = case["expected"]["rows"]
    assert len(rows) == len(expected)
    for actual, wanted in zip(rows, expected, strict=True):
        assert actual.section == wanted["section"]
        assert actual.group == wanted["group"]
        assert actual.fx_currency == wanted["fxCurrency"]
        assert actual.fx_rate == pytest.approx(wanted["fxRate"])
        for field in VALUE_FIELDS:
            assert actual.values[field] == pytest.approx(wanted[field]), f"{case['name']} {actual.label} {field}"


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_six_field_group_totals_match_frontend(case):
    rows = bank_rows(_flat(case))
    assert rows is not None
    for section in ("principal", "accrued"):
        for group in ("institution", "finance", "other"):
            selected = [row for row in rows if row.section == section and row.group == group]
            wanted = case["expected"]["groupTotals"][section][group]
            for field in TOTAL_FIELDS:
                assert sum(row.values[field] for row in selected) == pytest.approx(wanted[field]), (
                    f"{case['name']} {section}/{group}/{field}"
                )


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_cross_sheet_totals_and_record_layout_match_frontend(case):
    flat = _flat(case)
    variant = case["variant"]
    push_rows = e1_calc.load_bank_rows(flat[BANK_ROWS_ITEM], variant)
    assert push_rows is not None
    totals = e1_calc.bank_group_totals(push_rows)
    expected = case["expected"]["cross"]
    for group in ("principal", "institution", "finance", "other"):
        assert totals[group]["opening"] == pytest.approx(expected[group]["opening"])
        assert totals[group]["ending"] == pytest.approx(expected[group]["ending"])

    records = _record_values(case)
    assert records[f"wp:{WP}:{BANK_ROWS_ITEM}:{AGGREGATE_ROW}:principalTotal"] == pytest.approx(
        expected["principal"]["ending"]
    )
    assert records[f"wp:{WP}:{BANK_ROWS_ITEM}:{AGGREGATE_ROW}:otherTotal"] == pytest.approx(
        expected["other"]["ending"]
    )


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_value_source_records_carry_frontend_row_values(case):
    rows = bank_rows(_flat(case))
    assert rows is not None
    records = _record_values(case)
    expected_rows = case["expected"]["rows"]
    seen: set[str] = set()
    for raw, row, expected in zip(case["inputRows"], rows, expected_rows, strict=True):
        row_id = str(raw.get("id") or "")
        stable = bool(row_id) and row_id != AGGREGATE_ROW and row_id not in seen
        if row_id:
            seen.add(row_id)
        pending = row.form == "foreign-pending" or (row.form == "fc-authoritative" and row.fx_rate == 0)
        if not stable or row.blank or pending:
            continue
        prefix = f"wp:{WP}:{BANK_ROWS_ITEM}:{row_id}:"
        assert records[f"{prefix}ending"] == pytest.approx(expected["ending"])
        assert records[f"{prefix}audited"] == pytest.approx(expected["audited"])
        if row.form == "fc-authoritative":
            assert records[f"{prefix}endingRmb"] == pytest.approx(expected["ending"])
        else:
            assert f"{prefix}endingRmb" not in records
