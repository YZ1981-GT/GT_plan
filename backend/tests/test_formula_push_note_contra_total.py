"""多科目附注取数行的合计只加账面余额科目（备抵科目不当正数相加）。

安徽 2025 八、5：D2 取数科目 ``1122`` 应收账款 + ``1231-02`` 坏账准备，合计原为两者之和 649,927,062.83，
被兜底写进「小 计」（账面余额）；正确值是 1122 的 623,025,343.06。
"""
from __future__ import annotations

from decimal import Decimal

from app.services.formula_push.bindings.note_direct import (
    CONTRA_ACCOUNT_PREFIXES,
    code_note_rows,
    is_contra_code,
)


def _tb(**codes):
    return {c.replace("_", "-"): {"期末余额": Decimal(e), "年初余额": Decimal(o), "本期发生额": Decimal(e) - Decimal(o)}
            for c, (e, o) in codes.items()}


def test_receivable_total_excludes_bad_debt_provision():
    tb = _tb(**{"1122": ("623025343.06", "527338132.41"), "1231_02": ("26901719.77", "12052106.46")})
    rows = code_note_rows("D2", "应收账款", ("1122", "1231-02"), tb, None)
    total = rows[-1]
    assert total["is_total"] is True
    assert round(total["ending"], 2) == 623025343.06
    assert round(total["opening"], 2) == 527338132.41
    per_code = {r["key"]: r["ending"] for r in rows[:-1]}
    assert round(per_code["D2-note-1231-02"], 2) == 26901719.77, "备抵科目自身那一行照常输出"


def test_non_contra_multi_code_total_still_sums_all():
    tb = _tb(**{"6001": ("100", "0"), "6051": ("20", "0")})
    rows = code_note_rows("D4", "营业收入", ("6001", "6051"), tb, None)
    assert rows[-1]["ending"] == 120.0


def test_contra_prefix_table():
    assert is_contra_code("1231-02") and is_contra_code("1602") and is_contra_code("170301")
    assert not is_contra_code("1122") and not is_contra_code("1601") and not is_contra_code("6001")
    assert len(set(CONTRA_ACCOUNT_PREFIXES)) == len(CONTRA_ACCOUNT_PREFIXES)
