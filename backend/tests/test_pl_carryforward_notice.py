"""损益调整未结转到未分配利润的提示（spec real-project-eval-defect-closure R7）。

判据：净额与权益侧都按叶子口径算；差额 = 净额 − 权益侧（也就是资产负债表两侧的差额）；
容差内不提示；读失败只回空表不抛。
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import AccountCategory, TrialBalance
from app.models.base import Base
from app.services.formula_hub.pl_carryforward import (
    CARRYFORWARD_HINT,
    carryforward_notices,
    check_pl_carryforward,
)

YEAR = 2025
PID = uuid.uuid4()


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=[TrialBalance.__table__])
    async with async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    await eng.dispose()


async def _row(db, code: str, category: AccountCategory, *, aje="0", rje="0", wp="0") -> None:
    db.add(TrialBalance(
        id=uuid.uuid4(), project_id=PID, year=YEAR, company_code="main",
        standard_account_code=code, account_name=code, account_category=category,
        unadjusted_amount=Decimal("0"), aje_adjustment=Decimal(aje), rje_adjustment=Decimal(rje),
        wp_adjustment=Decimal(wp), audited_amount=Decimal("0"),
    ))
    await db.flush()


@pytest.mark.asyncio
async def test_no_adjustment_no_notice(db):
    await _row(db, "6702", AccountCategory.expense)
    await _row(db, "4104", AccountCategory.equity)
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["pending"] is False and out["notice"] is None
    assert out["pl_net"] == Decimal("0") and out["difference"] == Decimal("0")


@pytest.mark.asyncio
async def test_expense_adjustment_without_carryforward_gives_notice(db):
    """借 信用减值损失 100 / 贷 坏账准备 100：净额 −100、权益侧 0 ⇒ 资产侧少 100。"""
    await _row(db, "6702", AccountCategory.expense, aje="100")
    await _row(db, "1231", AccountCategory.asset, aje="100")
    await _row(db, "4104", AccountCategory.equity)
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["pending"] is True
    assert out["pl_net"] == Decimal("-100") and out["equity_adjustment"] == Decimal("0")
    assert out["difference"] == Decimal("-100")
    assert "损益类调整净额 -100.00" in out["notice"]
    assert "未分配利润侧已反映 0.00" in out["notice"]
    assert "少 100.00" in out["notice"] and CARRYFORWARD_HINT in out["notice"]


@pytest.mark.asyncio
async def test_revenue_adjustment_reports_asset_side_excess(db):
    """补收入 ⇒ 资产侧多，提示用「多」。"""
    await _row(db, "6001", AccountCategory.revenue, aje="250.5")
    await _row(db, "1122", AccountCategory.asset, aje="250.5")
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["difference"] == Decimal("250.5") and "多 250.50" in out["notice"]


@pytest.mark.asyncio
async def test_published_carryforward_clears_notice(db):
    """M6 发布写 4104 的 wp_adjustment ⇒ 差额归零、不再提示。"""
    await _row(db, "6702", AccountCategory.expense, aje="100")
    await _row(db, "4104", AccountCategory.equity, wp="-100")
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["pending"] is False and out["notice"] is None
    assert out["equity_adjustment"] == Decimal("-100")


@pytest.mark.asyncio
async def test_entry_credited_to_retained_earnings_counts_as_reflected(db):
    """分录直接贷记未分配利润（aje 而非 wp）同样算已反映。"""
    await _row(db, "6702", AccountCategory.expense, rje="100")
    await _row(db, "3201", AccountCategory.equity, aje="-100")
    assert (await check_pl_carryforward(db, PID, YEAR))["pending"] is False


@pytest.mark.asyncio
async def test_retained_earnings_children_use_leaf_rule(db):
    """未分配利润父子并存：只取叶子，父行不重复计（父行 = 下级之和）。"""
    await _row(db, "6702", AccountCategory.expense, aje="100")
    await _row(db, "3201", AccountCategory.equity, wp="-100")
    await _row(db, "320104", AccountCategory.equity, wp="-100")
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["equity_adjustment"] == Decimal("-100"), "父行 3201 不得与叶子 320104 相加"
    assert out["pending"] is False


@pytest.mark.asyncio
async def test_pl_categories_use_leaf_rule(db):
    """损益类父子并存同样按叶子取数。"""
    await _row(db, "6601", AccountCategory.expense, aje="300")
    await _row(db, "660101", AccountCategory.expense, aje="300")
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["pl_net"] == Decimal("-300")


@pytest.mark.asyncio
async def test_within_tolerance_no_notice(db):
    await _row(db, "6702", AccountCategory.expense, aje="100.01")
    await _row(db, "4104", AccountCategory.equity, wp="-100")
    out = await check_pl_carryforward(db, PID, YEAR)
    assert out["difference"] == Decimal("-0.01")
    assert out["pending"] is False, "差 0.01 在容差内（> 才提示）"


@pytest.mark.asyncio
async def test_notices_swallow_errors(db):
    """读失败只回空表：提示不该让刷新步骤失败。"""
    await db.execute(sa.text("DROP TABLE trial_balance"))
    assert await carryforward_notices(db, PID, YEAR) == []


@pytest.mark.asyncio
async def test_notices_returns_single_notice(db):
    await _row(db, "6702", AccountCategory.expense, aje="100")
    notices = await carryforward_notices(db, PID, YEAR)
    assert len(notices) == 1 and CARRYFORWARD_HINT in notices[0]
