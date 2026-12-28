"""红字分录的抽凭代表金额。

有符号 GREATEST 把只有负借方或负贷方的行算成 0：MUS 权重为 0，
特定项目选不中，金额阈值把整行滤掉。代表金额必须是 max(|借|, |贷|)。
截止测试与高级查询的有符号口径不在这里改。
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
import sqlalchemy as sa

from app.models.audit_platform_models import TbLedger
from app.services.ledger_sampling_service import (
    LedgerQueryFilters,
    LedgerSamplingService,
)
from app.services.voucher_sampling_algorithms import (
    SamplingParams,
    _greatest,
    execute_sampling,
)


def _line(debit, credit, voucher_no="1"):
    return {
        "voucher_no": voucher_no,
        "voucher_date": "2025-06-01",
        "debit_amount": debit,
        "credit_amount": credit,
    }


def test_greatest_uses_magnitude_of_each_side():
    assert _greatest(_line("-1535049.81", None)) == Decimal("1535049.81")
    assert _greatest(_line(0, "-29811024.61")) == Decimal("29811024.61")
    assert _greatest(_line("-10", "3")) == Decimal("10")
    assert _greatest(_line(None, None)) == Decimal("0")
    assert _greatest(_line("4.50", "1.25")) == Decimal("4.50")


def test_mus_weights_red_ink_instead_of_dropping_it():
    population = [
        _line("-1000", 0, "A"),
        _line("-1000", 0, "B"),
        _line(0, "-1000", "C"),
    ]
    result = execute_sampling(
        "mus", population, SamplingParams(mus_sample_size=2), seed=7,
    )
    assert result.items, "全是红字时 MUS 不能因为有符号合计为负而返回空样本"
    assert {item["voucher_no"] for item in result.items} <= {"A", "B", "C"}


def test_specific_item_selects_large_red_ink():
    population = [
        _line("-1535049.81", 0, "BIG"),
        _line("10", 0, "SMALL"),
        _line(0, "-20", "TINY"),
    ]
    result = execute_sampling(
        "specific_item",
        population,
        SamplingParams(materiality_threshold=Decimal("1000000")),
        seed=1,
    )
    assert [item["voucher_no"] for item in result.items] == ["BIG"]


def test_five_methods_run_on_a_population_that_nets_to_zero():
    """正负贷方对冲后有符号合计为 0，五种方法仍按代表金额抽出样本。"""
    from app.services.voucher_sampling_algorithms import StratumConfig

    population = [
        _line(0, "5000", "P1"),
        _line(0, "-5000", "N1"),
        _line(0, "800", "P2"),
        _line(0, "-800", "N2"),
        _line("100", 0, "D1"),
    ]
    params = {
        "random": SamplingParams(sample_size=2),
        "stratified": SamplingParams(strata=[
            StratumConfig(Decimal("0"), Decimal("1000"), 1),
            StratumConfig(Decimal("1000.01"), Decimal("999999"), 1),
        ]),
        "specific_item": SamplingParams(materiality_threshold=Decimal("1000")),
        "systematic": SamplingParams(start_point=1, interval=2),
        "mus": SamplingParams(mus_sample_size=2),
    }
    for method, sampling_params in params.items():
        result = execute_sampling(method, population, sampling_params, seed=11)
        assert result.items, method
        assert result.seed_used == 11
        if method == "specific_item":
            assert {item["voucher_no"] for item in result.items} == {"P1", "N1"}


@pytest.mark.asyncio
async def test_sampling_amount_filter_keeps_red_ink_cutoff_filter_does_not():
    project_id = uuid.uuid4()
    mock_filter = sa.and_(
        TbLedger.project_id == project_id,
        TbLedger.year == 2025,
        TbLedger.is_deleted == sa.false(),
    )

    async def _sql(basis: str, direction: str) -> str:
        filters = LedgerQueryFilters(
            date_start=date(2025, 1, 1),
            date_end=date(2025, 12, 31),
            account_codes=["1221"],
            amount_threshold=Decimal("1000000"),
            direction_filter=direction,
            amount_basis=basis,  # type: ignore[arg-type]
        )
        with patch(
            "app.services.ledger_sampling_service.get_active_filter",
            new=AsyncMock(return_value=mock_filter),
        ):
            query = await LedgerSamplingService.build_ledger_query(
                AsyncMock(), project_id, 2025, filters,
            )
        return str(query.compile(
            compile_kwargs={"literal_binds": True},
            dialect=sa.dialects.postgresql.dialect(),
        )).lower()

    signed = await _sql("signed", "debit")
    magnitude = await _sql("magnitude", "debit")
    assert "abs(" not in signed
    assert "debit_amount > 0" in signed
    assert "abs(" in magnitude
    assert "greatest" in magnitude
    credit = await _sql("magnitude", "credit")
    assert "abs(" in credit
    assert "credit_amount > 0" not in credit
