"""只有发生额、试算表无行的科目也要预载全部列键（2026-12-05：科目 1012 让试算表汇总 500）。"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app.services import tb_formula_context as ctx

_TB = sa.Table(
    "trial_balance", sa.MetaData(),
    sa.Column("standard_account_code"), sa.Column("unadjusted_amount"), sa.Column("opening_balance"),
    sa.Column("project_id"), sa.Column("year"), sa.Column("company_code"), sa.Column("is_deleted"),
)


class _Db:
    async def execute(self, _stmt):
        rows = [SimpleNamespace(standard_account_code="1001", unadjusted_amount=Decimal("10"),
                                opening_balance=Decimal("4"))]
        return SimpleNamespace(fetchall=lambda: rows)


@pytest.mark.asyncio
async def test_occurrence_only_account_gets_full_key_set(monkeypatch):
    from app.services.four_table import occurrence_by_standard_code as occ

    async def fake_fetch(db, project_id, year):
        return {"1012": {"本期借方": Decimal("7"), "本期贷方": Decimal("2")}}

    monkeypatch.setattr(occ, "fetch_occurrence_by_standard_code", fake_fetch)
    adj = {("1012", "aje_net"): Decimal("3")}
    data = await ctx.build_tb_formula_data(
        _Db(), tb=_TB, project_id=uuid4(), year=2025, company_code="001",
        adj_lookup=lambda code, key: adj.get((code, key), Decimal("0")),
    )
    assert set(data["1012"]) == set(ctx.PRELOADED_COLUMN_KEYS)
    assert data["1012"]["期末余额"] == 0 and data["1012"]["本期借方"] == 7
    assert data["1012"]["AJE调整"] == 3, "调整额照常查，不因无试算表行而丢"
    assert data["1001"]["期末余额"] == 10 and data["1001"]["本期发生额"] == 6, "既有科目逐字不变"
