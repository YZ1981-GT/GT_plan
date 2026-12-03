"""N2 审定表预填按余额方向取正负（spec disclosure-dynamic-rows-from-workpaper R3）。

【测试】安徽 2221：待认证 / 待抵扣进项税额是借方余额，原先一律 ``abs()`` 当应交加进「其他」，各税种合计 7,647,515.73，
而科目余额是借方 1,270,034.29。按方向取号后各叶子合计必须等于父科目按贷方为正的余额。
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.routers.wp_render_strategies import _n2_taxes_payable as n2


def _row(code, name, opening, closing, od, cd):
    return SimpleNamespace(account_code=code, account_name=name, opening_balance=opening, closing_balance=closing,
                           opening_direction=od, closing_direction=cd)


ROWS = [
    _row("2221", "应交税费", 2562703.64, 1270034.29, "debit", "debit"),
    _row("2221.02", "应交税费_未交增值税", 703779.20, 1465729.93, "credit", "credit"),
    _row("2221.05", "应交税费_待认证进项税额", 5000982.60, 4267130.02, "debit", "debit"),
    _row("2221.31", "应交税费_应交企业所得税", 673109.06, 673109.06, "credit", "credit"),
    _row("2221.32", "应交税费_应交个人所得税", 38504.49, 4326.87, "credit", "debit"),
]


def test_credit_signed():
    assert n2._credit_signed(100, "credit") == 100
    assert n2._credit_signed(-100, "credit") == 100
    assert n2._credit_signed(100, "debit") == -100
    assert n2._credit_signed(100, "DEBIT ") == -100
    assert n2._credit_signed(100, None) == 100, "方向缺失沿用贷方"


@pytest.mark.asyncio
async def test_prefill_signs_by_direction_and_sums_to_parent():
    result = MagicMock()
    result.fetchall.return_value = ROWS
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    ctx = SimpleNamespace(db=db, project_id="p")
    with patch.object(n2, "get_active_filter", new=AsyncMock(return_value=n2.sa.true())):
        out = await n2._build_adjudication_prefill(ctx, "2025")
    pit = next(s for s in out if "个人所得税" in s["tax_type"])
    assert pit["begin_unadj"] == 38504.49 and pit["end_unadj"] == -4326.87, "期初贷方、期末借方"
    # 父科目 2221 不是叶子、不参与；四个叶子按贷方为正相加
    assert round(sum(s["end_unadj"] for s in out), 2) == round(1465729.93 - 4267130.02 + 673109.06 - 4326.87, 2)
    assert round(sum(s["begin_unadj"] for s in out), 2) == round(703779.20 - 5000982.60 + 673109.06 + 38504.49, 2)


def test_dynamic_tax_label():
    assert n2._dynamic_tax_label("应交税费_待认证进项税额") == "待认证进项税额"
    assert n2._dynamic_tax_label("应交税费_应交环境保护税") == "环境保护税"
    assert n2._dynamic_tax_label("应交税费_其他") == "其他"
    assert n2._dynamic_tax_label("应交税费") == "其他"
    assert n2._dynamic_tax_label(None) == "其他"


@pytest.mark.asyncio
async def test_unrecognized_subaccounts_become_their_own_rows():
    """待认证 / 待抵扣进项税额各自出行（借方为负），真「其他」仍是其他；两期为零的不出行（R7）。"""
    rows = [
        _row("2221.04", "应交税费_待抵扣进项税额", 187318.12, 187318.12, "debit", "debit"),
        _row("2221.05", "应交税费_待认证进项税额", 5000982.60, 4267130.02, "debit", "debit"),
        _row("2221.06", "应交税费_待转销项税额", None, None, None, None),
        _row("2221.99", "应交税费_其他", 693933.63, 485078.59, "credit", "credit"),
    ]
    result = MagicMock()
    result.fetchall.return_value = rows
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    with patch.object(n2, "get_active_filter", new=AsyncMock(return_value=n2.sa.true())):
        out = await n2._build_adjudication_prefill(SimpleNamespace(db=db, project_id="p"), "2025")
    by = {s["tax_type"]: s for s in out}
    assert set(by) == {"待抵扣进项税额", "待认证进项税额", "其他"}
    assert by["待认证进项税额"]["end_unadj"] == -4267130.02
    assert by["待抵扣进项税额"]["begin_unadj"] == -187318.12
    assert by["其他"]["end_unadj"] == 485078.59
