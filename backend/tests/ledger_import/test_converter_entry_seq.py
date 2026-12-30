"""序时账「序号 / 分录号」映射成 entry_seq 后要落到行上（此前转换时丢掉，库里 100% 为空）。"""
from __future__ import annotations

import pytest

from app.services.ledger_import.converter import convert_ledger_rows, parse_entry_seq


def _row(**kw):
    base = {"account_code": "1221.98.03", "account_name": "其他应收款", "voucher_date": "2025-01-03",
            "voucher_no": "0316", "debit_amount": None, "credit_amount": "100,000.00",
            "summary": "收服务费", "aux_dimensions": "客户:032001,中美天津史克制药有限公司"}
    return {**base, **kw}


def test_identical_lines_keep_distinct_entry_seq():
    ledger, aux, _ = convert_ledger_rows([_row(entry_seq="78781"), _row(entry_seq="78782")])
    assert [r["entry_seq"] for r in ledger] == [78781, 78782]
    # 除序号外两行完全相同：序号是它们在序时账上唯一的区别
    strip = [{k: v for k, v in r.items() if k != "entry_seq"} for r in ledger]
    assert strip[0] == strip[1]
    assert len(aux) == 2


def test_missing_seq_column_stays_none():
    ledger, _, _ = convert_ledger_rows([_row()])
    assert ledger[0]["entry_seq"] is None


@pytest.mark.parametrize("raw,expected", [
    ("78779", 78779), (78779.0, 78779), ("1,024", 1024), (" 12 ", 12),
    ("1-2", None), ("1.5", None), ("", None), (None, None), ("99999999999", None),
])
def test_parse_entry_seq(raw, expected):
    assert parse_entry_seq(raw) == expected
