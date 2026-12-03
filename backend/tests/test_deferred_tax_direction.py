"""递延所得税（N1 / N3）预填与取数按余额方向取号（spec disclosure-dynamic-rows-from-workpaper R6）。

原先负债段一律 ``abs()``：2901 子科目有借方余额时也当贷方加进来。现在按 ``*_direction``：正常方向为正、反向为负。
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.balance_sign import row_balances, signed_balance
from app.services.deferred_tax_shared import aggregate_by_slot


def _row(code, name, opening, closing, od, cd, debit=0, credit=0):
    return SimpleNamespace(account_code=code, account_name=name, opening_balance=opening, closing_balance=closing,
                           opening_direction=od, closing_direction=cd, debit_amount=debit, credit_amount=credit)


def test_signed_balance():
    assert signed_balance("1,000", "credit", normal_side="credit") == 1000
    assert signed_balance(-1000, "credit", normal_side="credit") == 1000
    assert signed_balance(1000, "debit", normal_side="credit") == -1000
    assert signed_balance(1000, "credit", normal_side="debit") == -1000
    assert signed_balance(1000, None, normal_side="credit") == 1000, "方向缺失按正常方向"
    assert row_balances(_row("x", "x", 5, 7, "debit", "credit"), normal_side="credit") == (-5, 7)


def test_aggregate_by_slot_normal_side_nets_opposite_balances():
    rows = [
        _row("2901.01", "公允价值变动", 300, 200, "credit", "credit"),
        _row("2901.02", "公允价值变动-其他", 100, 50, "debit", "debit"),
    ]
    cls = lambda _n: "fv"  # noqa: E731
    assert aggregate_by_slot(rows, cls, normal_side="credit") == {"fv": {"opening": 200.0, "closing": 150.0}}
    # 旧口径（绝对值）对照：把借方余额也加成贷方
    assert aggregate_by_slot(rows, cls, absolute=True) == {"fv": {"opening": 400.0, "closing": 250.0}}


@pytest.mark.asyncio
async def test_n3_trial_balance_totals_sign_by_direction():
    from app.routers.wp_render_strategies import _n3_deferred_tax_liabilities as n3

    rows = [
        _row("2901.01", "公允价值变动", 300, 200, "credit", "credit", debit=10, credit=20),
        _row("2901.02", "加速折旧", 100, 50, "debit", "debit", debit=5, credit=0),
    ]
    result = MagicMock()
    result.fetchall.return_value = rows
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    ctx = SimpleNamespace(db=db, project_id="p", year=2025)
    with (patch.object(n3, "get_active_filter", new=AsyncMock(return_value=n3.sa.true())),
          patch.object(n3, "_require_year", return_value=2025)):
        out = await n3._fetch_tb_data(ctx, ["2901"])
    assert out["begin_balance"] == 200 and out["end_balance"] == 150
    assert out["debit_amount"] == 15 and out["credit_amount"] == 20, "发生额仍取绝对值"
