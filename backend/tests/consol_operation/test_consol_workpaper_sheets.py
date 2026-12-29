"""spec consol-five-feature-closure R4：合并底稿编制表结构化导出；首次写入自动建立底稿壳。"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from openpyxl import Workbook

from app.services.consol_workpaper_sheets import write_worksheet_sheets


def test_worksheet_sheets_are_structured_tables():
    wb = Workbook()
    write_worksheet_sheets(wb, [
        {"sheet_key": "internal_cashflow", "version": 3, "digest": "d1", "data": {"rows": [
            {"payerCompany": "甲公司", "payerItem": "购买商品、接受劳务支付的现金", "payerItemCode": "CFS-010",
             "payerAmount": 1200.5, "receiverCompany": "乙公司", "receiverAmount": 1000, "_uid": "x"},
        ]}},
        {"sheet_key": "equity_sim", "version": 1, "digest": "d2",
         "data": {"rows": {"子公司A": [{"step": "1", "values": [10, 20.25]}]}}},
        {"sheet_key": "internal_trade", "version": 1, "digest": "d3", "data": {"rows": []}},
    ])
    overview = wb["编制表"]
    rows = list(overview.iter_rows(values_only=True))
    assert rows[0] == ("工作表", "表名", "版本", "行数", "内容摘要", "明细 sheet")
    assert rows[1] == ("internal_cashflow", "内部现金流抵消", 3, 1, "d1", "编制-内部现金流抵消")
    assert rows[3][-1] == "（无数据）", "没有行的表不建明细 sheet"

    cf = wb["编制-内部现金流抵消"]
    header = [c.value for c in cf[1]]
    assert header == ["付款方", "付款方现金流项目", "付款方行次", "付款方金额", "收款方", "收款方金额"], "下划线字段不导出"
    data = [c for c in cf[2]]
    assert data[3].value == 1200.5 and data[3].number_format == "#,##0.00"

    eq = wb["编制-模拟权益法"]
    assert eq["A1"].value == "分组：子公司A"
    assert [c.value for c in eq[2]] == ["步骤", "金额1", "金额2"], "列表字段按序号展开"
    assert [c.value for c in eq[3]] == ["1", 10.0, 20.25]


@pytest.mark.asyncio
async def test_first_write_creates_shell_once_and_never_blocks_save():
    from app.services import consol_workpaper_shell as shell

    db = MagicMock()
    db.begin_nested = MagicMock(return_value=_AsyncNull())
    pid = uuid4()
    with patch.object(shell, "get_consol_workpaper_shell", AsyncMock(return_value=None)), \
         patch.object(shell, "ensure_consol_workpaper_shell", AsyncMock(return_value={"created": True})) as ensure:
        assert await shell.ensure_shell_on_first_write(db, pid, year=2025, created_by=None) is True
        ensure.assert_awaited_once()
    with patch.object(shell, "get_consol_workpaper_shell", AsyncMock(return_value={"wp_code": "A3-CONSOL"})), \
         patch.object(shell, "ensure_consol_workpaper_shell", AsyncMock()) as ensure:
        assert await shell.ensure_shell_on_first_write(db, pid, year=2025, created_by=None) is False
        ensure.assert_not_awaited()
    with patch.object(shell, "get_consol_workpaper_shell", AsyncMock(side_effect=RuntimeError("boom"))):
        assert await shell.ensure_shell_on_first_write(db, pid, year=2025, created_by=None) is False


class _AsyncNull:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False
