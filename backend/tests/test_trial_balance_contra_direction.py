"""未审数重算：备抵科目方向不受项目标准科目表错标影响（缺陷 6.3 回归守卫，SQLite 内存库）。

现场：重药安徽 / 和平药房 / 医疗器械 / 陕西华氏的项目标准科目表把累计折旧、减值准备等备抵科目记成
direction=debit（平台种子一直是 credit）。12-21 起 ``recalc_unadjusted`` 让项目表 direction 压过备抵名称识别，
四表余额 ``closing_direction=credit`` 的贷方余额于是不再取反，试算表存成负数（重药安徽 1525 = -3,074,163.37，
12-14 合并试算快照里同一科目是 +3,074,163.37），报表公式 ``TB('1521') - TB('1525')`` 把折旧加了回去。

同时钉住 12-21 想修的那条：2602 未确认融资费用项目表 direction=debit，不得按编码大类取反成负数。
"""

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
)
from app.models.base import Base
from app.models.core import Project, ProjectStatus, ProjectType
from app.services.trial_balance_service import TrialBalanceService

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
_USER = uuid.uuid4()
_YEAR = 2025

#: (标准码, 标准科目名, 项目表 direction, 类别) —— 1525 / 1602 照老项目错标成 debit
_STD = [
    ("1521", "投资性房地产", AccountDirection.debit, AccountCategory.asset),
    ("1525", "投资性房地产累计折旧", AccountDirection.debit, AccountCategory.asset),
    ("1602", "累计折旧", AccountDirection.debit, AccountCategory.asset),
    ("2602", "未确认融资费用", AccountDirection.debit, AccountCategory.liability),
    ("2202", "应付账款", AccountDirection.credit, AccountCategory.liability),
]
#: (客户码, 客户名, 期初, 期末, 方向) —— 客户码与标准码同号（真实项目形态）；
#: 1602 的客户名不含「累计折旧」字样，只能靠标准科目名识别备抵
_BAL = [
    ("1521", "投资性房地产", "7689744.44", "7689744.44", "debit"),
    ("1521.01", "投资性房地产_房屋建筑物", "7689744.44", "7689744.44", "debit"),
    ("1525", "投资性房地产累计折旧", "0", "3074163.37", "credit"),
    ("1602", "固定资产折旧", "-26000000.00", "-27722432.06", "credit"),
    ("2602", "未确认融资费用", "8000.00", "7226.31", "debit"),
    ("2202", "应付账款", "6000.00", "8000.00", "credit"),
]
_MAP = {"1521": "1521", "1521.01": "1521", "1525": "1525", "1602": "1602", "2602": "2602", "2202": "2202"}


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session


@pytest_asyncio.fixture
async def project_id(db: AsyncSession):
    project = Project(id=uuid.uuid4(), name="备抵方向_2025", client_name="备抵方向",
                      project_type=ProjectType.annual, status=ProjectStatus.planning, created_by=_USER)
    db.add(project)
    await db.flush()
    pid = project.id
    db.add_all([AccountChart(project_id=pid, account_code=c, account_name=n, direction=d, level=1, category=cat,
                             source=AccountSource.standard) for c, n, d, cat in _STD])
    db.add_all([AccountMapping(project_id=pid, original_account_code=o, original_account_name=o,
                               standard_account_code=s, mapping_type=MappingType.auto_exact, created_by=_USER)
                for o, s in _MAP.items()])
    db.add_all([TbBalance(project_id=pid, year=_YEAR, company_code="001", account_code=c, account_name=n,
                          opening_balance=Decimal(o), closing_balance=Decimal(e), debit_amount=None, credit_amount=None,
                          opening_direction=d, closing_direction=d,
                          sign_convention_version="v2_category_natural_positive")
                for c, n, o, e, d in _BAL])
    await db.commit()
    return pid


@pytest.mark.asyncio
async def test_contra_accounts_stay_positive_despite_stale_project_direction(db: AsyncSession, project_id):
    svc = TrialBalanceService(db)
    await svc.recalc_unadjusted(project_id, _YEAR)
    await db.commit()
    tb = {r.standard_account_code: r for r in await svc.get_trial_balance(project_id, _YEAR)}

    # 备抵科目：贷方余额存自然正数（客户名识别 1525；标准科目名识别 1602）
    assert tb["1525"].unadjusted_amount == Decimal("3074163.37")
    assert tb["1602"].unadjusted_amount == Decimal("27722432.06")
    assert tb["1602"].opening_balance == Decimal("26000000.00")
    # 投资性房地产净额 = 原值 − 累计折旧（报表 BS-027 的语义）
    assert tb["1521"].unadjusted_amount - tb["1525"].unadjusted_amount == Decimal("4615581.07")


@pytest.mark.asyncio
async def test_project_direction_still_wins_for_non_contra_names(db: AsyncSession, project_id):
    svc = TrialBalanceService(db)
    await svc.recalc_unadjusted(project_id, _YEAR)
    await db.commit()
    tb = {r.standard_account_code: r for r in await svc.get_trial_balance(project_id, _YEAR)}

    # 2602 项目表 debit：借方余额不取反（按编码大类会被猜成 credit 取反成 -7,226.31）
    assert tb["2602"].unadjusted_amount == Decimal("7226.31")
    assert tb["2202"].unadjusted_amount == Decimal("8000.00")
    assert tb["1521"].unadjusted_amount == Decimal("7689744.44")
