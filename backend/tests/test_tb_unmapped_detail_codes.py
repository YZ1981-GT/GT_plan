# -*- coding: utf-8 -*-
"""试算表不收没有映射余额的标准科目表示例明细。

科目对应把客户科目归到标准码，报表行和底稿都按这些码取数。标准科目表里的
示例明细（人民币存款、直接材料）没有余额时不能进试算表，否则上级变成空骨架。
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import (
    AccountCategory,
    AccountChart,
    AccountDirection,
    AccountMapping,
    AccountSource,
    MappingType,
    TbBalance,
    TrialBalance,
)
from app.models.base import Base
from app.models.core import Project, ProjectStatus, ProjectType
from app.services.tb_leaf_codes import unmapped_detail_codes
from app.services.trial_balance_service import TrialBalanceService

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
_USER = uuid.uuid4()
_YEAR = 2025


def test_unmapped_detail_codes_keeps_mapped_children_and_real_amounts() -> None:
    amounts = {
        "1002": Decimal("1"),
        "100201": Decimal("0"),
        "100202": Decimal("0"),
        "1231": Decimal("0"),
        "1231-01": Decimal("1"),
        "4001": Decimal("0"),
        "400101": Decimal("0"),
        "2211": Decimal("1"),
    }
    assert unmapped_detail_codes(amounts, mapped=["1002", "1231-01"]) == frozenset({
        "100201", "100202", "400101",
    })


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session


@pytest.mark.asyncio
async def test_recalc_drops_chart_placeholder_and_keeps_mapped_parent(db: AsyncSession) -> None:
    project = Project(
        id=uuid.uuid4(), name="空骨架_2025", client_name="空骨架",
        project_type=ProjectType.annual, status=ProjectStatus.planning, created_by=_USER,
    )
    db.add(project)
    await db.flush()
    pid = project.id
    chart = [
        ("1002", "银行存款", 1, None),
        ("100201", "人民币存款", 2, "1002"),
        ("100202", "外币存款", 2, "1002"),
        ("1231-01", "坏账准备-应收账款", 2, "1231"),
    ]
    db.add_all([
        AccountChart(
            project_id=pid, account_code=code, account_name=name, direction=AccountDirection.debit,
            level=level, parent_code=parent, category=AccountCategory.asset, source=AccountSource.standard,
        )
        for code, name, level, parent in chart
    ])
    db.add(AccountMapping(
        project_id=pid, original_account_code="1002", original_account_name="银行存款",
        standard_account_code="1002", mapping_type=MappingType.auto_exact, created_by=_USER,
    ))
    db.add(AccountMapping(
        project_id=pid, original_account_code="123101", original_account_name="坏账准备_应收账款",
        standard_account_code="1231-01", mapping_type=MappingType.manual, created_by=_USER,
    ))
    db.add(TbBalance(
        project_id=pid, year=_YEAR, company_code="001", account_code="1002", account_name="银行存款",
        opening_balance=Decimal("980941.75"), closing_balance=Decimal("68869.16"),
        debit_amount=None, credit_amount=None, opening_direction="debit", closing_direction="debit",
        sign_convention_version="v2_category_natural_positive",
    ))
    db.add(TbBalance(
        project_id=pid, year=_YEAR, company_code="001", account_code="123101", account_name="坏账准备_应收账款",
        opening_balance=Decimal("100"), closing_balance=Decimal("200"),
        debit_amount=None, credit_amount=None, opening_direction="credit", closing_direction="credit",
        sign_convention_version="v2_category_natural_positive",
    ))
    # 上一轮重算已经把示例明细写进试算表
    db.add(TrialBalance(
        project_id=pid, year=_YEAR, company_code="001", standard_account_code="100201",
        account_name="人民币存款", account_category=AccountCategory.asset,
        unadjusted_amount=Decimal("0"), opening_balance=Decimal("0"), audited_amount=Decimal("0"),
    ))
    await db.commit()

    svc = TrialBalanceService(db)
    await svc.recalc_unadjusted(pid, _YEAR)
    await db.commit()
    rows = {row.standard_account_code: row for row in await svc.get_trial_balance(pid, _YEAR)}

    assert rows["1002"].unadjusted_amount == Decimal("68869.16")
    assert "100201" not in rows
    assert "100202" not in rows
    assert rows["1231-01"].unadjusted_amount == Decimal("200")
