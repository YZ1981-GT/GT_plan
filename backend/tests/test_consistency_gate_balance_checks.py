"""门禁平衡类检查伴生模块（spec real-project-eval-defect-closure R2~R4）。

真库实测（2026-12-22）：报表平衡在 8 个真实项目全部误报——「非流动资产合计」含「资产合计」且按行序覆盖资产
合计，「负债和所有者权益总计」不含「合计」⇒ 取 0；和平物流、四川物流报表实际 BS-039 = BS-099。
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.models.base import Base
from app.services.consistency_gate import ConsistencyGate
from app.services.consistency_gate._balance_checks import CFS_NOT_COMPILED_REASON, pick_bs_totals


def _row(code, name, amount=0):
    return SimpleNamespace(row_code=code, row_name=name, current_period_amount=Decimal(str(amount)))


def test_pick_by_row_code_ignores_order_and_substrings():
    rows = [_row("BS-099", "负债和所有者权益总计", 300), _row("BS-038", "非流动资产合计", 120),
            _row("BS-039", "资产总计", 300), _row("BS-015", "流动资产合计", 180)]
    asset, le = pick_bs_totals(rows)
    assert (asset.row_code, le.row_code) == ("BS-039", "BS-099")
    asset, le = pick_bs_totals(list(reversed(rows)))
    assert (asset.row_code, le.row_code) == ("BS-039", "BS-099")


def test_pick_by_exact_name_when_codes_absent():
    rows = [_row("X-1", "非流动资产合计"), _row("X-2", "资产合计"), _row("X-3", "负债和所有者权益合计"),
            _row("X-4", "负债合计")]
    asset, le = pick_bs_totals(rows)
    assert (asset.row_code, le.row_code) == ("X-2", "X-3")


def test_pick_missing_liability_equity_total_returns_none():
    asset, le = pick_bs_totals([_row("BS-039", "资产总计"), _row("BS-070", "负债合计")])
    assert asset is not None and le is None


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed(db, project_id, rows):
    from app.models.report_models import FinancialReport, FinancialReportType

    for rtype, code, name, amount, total in rows:
        db.add(FinancialReport(project_id=project_id, year=2025, report_type=FinancialReportType(rtype),
                               row_code=code, row_name=name, current_period_amount=Decimal(str(amount)),
                               is_total_row=total))
    await db.commit()


_BALANCED_BS = [
    ("balance_sheet", "BS-015", "流动资产合计", 180, True),
    ("balance_sheet", "BS-038", "非流动资产合计", 120, True),
    ("balance_sheet", "BS-039", "资产总计", 300, True),
    ("balance_sheet", "BS-099", "负债和所有者权益总计", 300, True),
]


@pytest.mark.asyncio
async def test_bs_balance_passes_for_balanced_report_with_noncurrent_total_row(db):
    """真库同构：带「非流动资产合计」「…总计」的平衡报表判通过（原先判失败、负债和权益取 0）。"""
    pid = uuid.uuid4()
    await _seed(db, pid, _BALANCED_BS)
    item = await ConsistencyGate(db).check_bs_balance(pid, 2025)
    assert item.status == "passed", item.details
    assert "资产合计=300.00" in item.details and "负债和权益合计=300.00" in item.details


@pytest.mark.asyncio
async def test_bs_balance_not_executed_when_total_row_missing(db):
    pid = uuid.uuid4()
    await _seed(db, pid, _BALANCED_BS[:3])
    item = await ConsistencyGate(db).check_bs_balance(pid, 2025)
    assert (item.status, item.branch_id) == ("not_executed", "bs_balance.1.missing")
    assert "负债和所有者权益总计" in item.reason


@pytest.mark.asyncio
async def test_e1_cfs_not_executed_when_cash_flow_statement_not_compiled(db):
    """现金流量表主表全 0（还没编制）⇒ 两条 E1↔现金流量表勾稽判未执行，不按 0 比对报失败。"""
    pid = uuid.uuid4()
    await _seed(db, pid, [
        ("balance_sheet", "BS-002", "货币资金", 9182572.99, False),
        ("cash_flow_statement", "CFS-053", "六、期末现金及现金等价物余额", 0, True),
        ("cash_flow_statement", "CFS-051", "五、现金及现金等价物净增加额", 0, True),
    ])
    items = await ConsistencyGate(db).check_e1_cfs_reconciliation(pid, 2025)
    by_name = {i.check_name: i for i in items}
    for name in ("E1↔CFS:期末现金等价物勾稽", "E1↔CFS:本期现金净增加额勾稽"):
        assert by_name[name].status == "not_executed", by_name[name]
        assert by_name[name].reason == CFS_NOT_COMPILED_REASON


@pytest.mark.asyncio
async def test_e1_cfs_still_compares_when_cash_flow_statement_has_data(db):
    pid = uuid.uuid4()
    await _seed(db, pid, [
        ("balance_sheet", "BS-002", "货币资金", 9182572.99, False),
        ("cash_flow_statement", "CFS-053", "六、期末现金及现金等价物余额", 100, True),
    ])
    items = await ConsistencyGate(db).check_e1_cfs_reconciliation(pid, 2025)
    rule1 = next(i for i in items if i.check_name == "E1↔CFS:期末现金等价物勾稽")
    assert rule1.status == "failed" and rule1.severity == "blocking"
