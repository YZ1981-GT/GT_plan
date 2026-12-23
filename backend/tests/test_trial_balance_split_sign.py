"""余额表借贷分列填负数时，试算表未审数 / 期初不翻号（SQLite 内存库）。

现场（和平药房 2aa00f57，2026-12-22）：源文件在**借方栏填负数**（1122.11 应收账款_收款通 期末借方 −40,319,819.03，
贷方栏为空）。2026-06 一次性方向回填脚本（已删）按「哪栏为正」定方向，负数借方栏落进默认分支判成 debit、余额不动，
库里成了「余额 −40,319,819.03 / 方向 debit」；``recalc_unadjusted`` 按方向取绝对值得 +40,319,819.03，
差额被算两遍，单体资产负债表差 81,480,993.64。

修法：借贷分列有值时取 ``借 − 贷``（源文件原值，各写入方都不改它），分列全空才按方向列取号。
本文件钉住：借方性质 / 贷方性质 / 两栏都有值 / 期初期末分开 / 正常正数与无分列行不受影响；
另钉住现行导入（converter）写出的就是实际方向（导入层不是根因）。
"""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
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
_D, _C = AccountDirection.debit, AccountDirection.credit

#: (标准码, 名称, 项目表方向, 类别)
_STD = [
    ("1002", "银行存款", _D, AccountCategory.asset),
    ("1122", "应收账款", _D, AccountCategory.asset),
    ("1221", "其他应收款", _D, AccountCategory.asset),
    ("1606", "固定资产清理", _D, AccountCategory.asset),
    ("2202", "应付账款", _C, AccountCategory.liability),
    ("2241", "其他应付款", _C, AccountCategory.liability),
]

_N = None  # 分列空栏

#: (客户码, 名称, 期初借, 期初贷, 期初余额, 期初方向, 期末借, 期末贷, 期末余额, 期末方向)
#: 余额列 / 方向列按三种写入方的真实形态填（见各行注释）
_BAL = [
    # 净额 + 方向导入（分列全空）：仍按方向列取号
    ("1002", "银行存款", _N, _N, "4000", "debit", _N, _N, "5000", "debit"),
    ("2241", "其他应付款", _N, _N, "650", "credit", _N, _N, "700", "credit"),
    # 借方性质科目：父行 + 正常叶子 + 「借方栏填负数」叶子（一次性回填形态：余额 = v1 净额、方向判成 debit）
    ("1122", "应收账款", "250000", _N, "250000", "debit", "380000", _N, "380000", "debit"),
    ("1122.01", "应收账款_客户", "300000", _N, "300000", "debit", "500000", _N, "500000", "debit"),
    ("1122.11", "应收账款_收款通", "-50000", _N, "-50000", "debit", "-120000", _N, "-120000", "debit"),
    # 两栏都有值：正数两栏（与方向一致）+ 负数两栏（回填默认 debit，净额为负）
    ("1221.01", "其他应收款_个人", "400", _N, "400", "debit", "1000", "200", "800", "debit"),
    ("1221.02", "其他应收款_部门", _N, _N, _N, "debit", "-300", "-120", "-180", "debit"),
    # 一级叶子：借方栏填负数（和平药房 1606 原样）
    ("1606", "固定资产清理", _N, _N, "0", "debit", "-33886.68", _N, "-33886.68", "debit"),
    # 贷方性质科目：正常叶子（现行 converter 形态：正数 + credit）+「贷方栏填负数」叶子
    # （符号迁移脚本形态：v1 净额 +500 按类别取反存 −500、方向写类别方向 credit）
    ("2202.01", "应付账款_供应商", _N, "6000", "6000", "credit", _N, "8000", "8000", "credit"),
    ("2202.02", "应付账款_预付冲减", _N, "-200", "-200", "credit", _N, "-500", "-500", "credit"),
]
_MAP = {c: c for c in ("1002", "1122", "1221", "1606", "2202", "2241")}
#: 本年借 / 贷发生额：按借正贷负满足「期初 + 借 − 贷 = 期末」（四表一致性校验用）
_MOVE = {
    "1002": ("1000", "0"), "2241": ("0", "50"),
    "1122": ("130000", "0"), "1122.01": ("200000", "0"), "1122.11": ("0", "70000"),
    "1221.01": ("400", "0"), "1221.02": ("0", "180"), "1606": ("0", "33886.68"),
    "2202.01": ("0", "2000"), "2202.02": ("300", "0"),
}

#: 期望试算表：(未审数, 期初)。借方类 = Σ(借 − 贷)；贷方类 = −Σ(借 − 贷)（借方余额的负债存负数）
_EXPECT = {
    "1002": (Decimal("5000"), Decimal("4000")),
    "1122": (Decimal("380000"), Decimal("250000")),      # 现行取数 620,000 / 350,000
    "1221": (Decimal("620"), Decimal("400")),            # 现行取数 980
    "1606": (Decimal("-33886.68"), Decimal("0")),        # 现行取数 +33,886.68
    "2202": (Decimal("7500"), Decimal("5800")),          # 现行取数 8,500 / 6,200
    "2241": (Decimal("700"), Decimal("650")),
}


def _dec(v):
    return None if v is None else Decimal(v)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session


@pytest_asyncio.fixture
async def project_id(db: AsyncSession):
    project = Project(id=uuid.uuid4(), name="借贷分列负数_2025", client_name="借贷分列负数",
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
                          level=c.count(".") + 1,
                          opening_debit=_dec(od), opening_credit=_dec(oc), opening_balance=_dec(ob),
                          opening_direction=odir, opening_direction_source="backfill_from_split",
                          closing_debit=_dec(cd), closing_credit=_dec(cc), closing_balance=_dec(cb),
                          closing_direction=cdir, closing_direction_source="backfill_from_split",
                          debit_amount=_dec(_MOVE[c][0]), credit_amount=_dec(_MOVE[c][1]),
                          sign_convention_version="v2_category_natural_positive")
                for c, n, od, oc, ob, odir, cd, cc, cb, cdir in _BAL])
    await db.commit()
    return pid


async def _tb(db: AsyncSession, pid) -> dict:
    svc = TrialBalanceService(db)
    await svc.recalc_unadjusted(pid, _YEAR)
    await db.commit()
    return {r.standard_account_code: r for r in await svc.get_trial_balance(pid, _YEAR)}


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(_EXPECT))
async def test_unadjusted_and_opening_follow_split_columns(db: AsyncSession, project_id, code):
    """未审数 / 期初 = 借贷分列净额（借方类原号、贷方类取反），不受方向列写错影响。"""
    tb = await _tb(db, project_id)
    un, ob = _EXPECT[code]
    assert (tb[code].unadjusted_amount, tb[code].opening_balance) == (un, ob)
    assert tb[code].audited_amount == un  # 无调整：审定数 = 未审数


@pytest.mark.asyncio
async def test_value_provenance_inputs_follow_split_columns(db: AsyncSession, project_id):
    """试算表值来源的输入明细与写入方同口径：叶子按借正贷负记，之和 = 借方类未审数 / −贷方类未审数。"""
    from app.services.formula_hub.value_provenance import _unadjusted_inputs

    inputs = await _unadjusted_inputs(db, project_id, _YEAR, {"1122", "1606", "2202"})
    total = {code: sum(i["value"] for i in items) for code, items in inputs.items()}
    assert total == {"1122": Decimal("380000"), "1606": Decimal("-33886.68"), "2202": Decimal("-7500")}


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "expected"), [
    ("1122.11", Decimal("-50000")),   # 借方栏负数：现行取数 +50,000
    ("2202.02", Decimal("200")),      # 贷方栏负数 = 借方余额：现行取数 −200
    ("2202.01", Decimal("-6000")),    # 正常贷方余额
    ("2241", Decimal("-650")),        # 无分列：按方向
])
async def test_ledger_window_opening_follows_split_columns(db: AsyncSession, project_id, code, expected):
    """序时账窗口的年初余额（借正贷负）。"""
    from app.services.ledger_window_service import _signed_opening

    tbl = TbBalance.__table__
    value = (await db.execute(sa.select(sa.func.sum(_signed_opening(tbl))).where(
        tbl.c.project_id == project_id, tbl.c.account_code == code))).scalar_one()
    assert Decimal(str(value)) == expected


@pytest.mark.asyncio
async def test_four_table_validation_has_no_false_balance_errors(db: AsyncSession, project_id):
    """四表一致性校验：夹具每行都满足「期初 + 借 − 贷 = 期末」，不应报余额表勾稽错误。"""
    from app.routers.ledger_penetration import validate_data

    result = await validate_data(project_id=project_id, year=_YEAR, db=db, current_user=None)
    errors = [f["message"] for f in result["findings"] if f["category"] == "余额表勾稽" and f["level"] == "error"]
    assert errors == []


def _dir_value(balance, direction):
    if balance is None:
        return None
    if direction == "credit":
        return -abs(balance)
    return abs(balance) if direction == "debit" else balance


@pytest.mark.parametrize("raw", [
    {"account_code": "1122.11", "account_name": "应收账款_收款通",
     "opening_debit": "-16784736.05", "closing_debit": "-40319819.03"},
    {"account_code": "2202.02", "account_name": "应付账款_预付冲减", "opening_credit": "-200", "closing_credit": "-500"},
    {"account_code": "1221.02", "account_name": "其他应收款_部门", "closing_debit": "-300", "closing_credit": "-120"},
    {"account_code": "1122.01", "account_name": "应收账款_客户", "opening_debit": "300000", "closing_debit": "500000"},
])
def test_current_converter_writes_actual_direction(raw):
    """现行导入：方向写实际方向，「按方向取绝对值」= 借 − 贷（导入层不是根因，只有存量回填行方向错）。"""
    from app.services.ledger_import.converter import convert_balance_rows

    rows, _aux = convert_balance_rows([raw])
    (row,) = rows
    for period in ("opening", "closing"):
        debit, credit = row.get(f"{period}_debit"), row.get(f"{period}_credit")
        if debit is None and credit is None:
            continue
        net = (debit or Decimal(0)) - (credit or Decimal(0))
        assert _dir_value(row[f"{period}_balance"], row[f"{period}_direction"]) == net, (period, row)
