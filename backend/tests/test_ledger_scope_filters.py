"""结转损益凭证排除 / 锚点往来单位凭证 / 总体统计（spec voucher-sampling-subject-rules 任务 2，R1.4、R4.2）。

SQLite 真 ORM 行跑 build_ledger_query 全链路（get_active_filter 当前账套 + 结转凭证键 NOT IN 子查询）；
SQLite 没有 greatest()，连接时注册同义函数，语义与 PG 一致（忽略 NULL 取最大）。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import TbAuxLedger, TbLedger
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.services.ledger_sampling_service import LedgerQueryFilters, LedgerSamplingService
from app.services.ledger_scope_filters import (
    anchor_voucher_keys,
    closing_voucher_clause,
    population_stats,
)
from app.services.voucher_identity import VoucherKey

_PID = uuid.uuid4()
_YEAR = 2025
_ACTIVE = uuid.uuid4()
_OLD = uuid.uuid4()


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _register(dbapi_conn, _rec):  # noqa: ANN001
        dbapi_conn.create_function(
            "greatest", -1, lambda *a: max((x for x in a if x is not None), default=None)
        )

    async with engine.begin() as conn:
        await conn.run_sync(lambda c: TbLedger.metadata.create_all(
            c, tables=[TbLedger.__table__, TbAuxLedger.__table__, LedgerDataset.__table__]))
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture
async def db():
    engine, factory = await _make_session_factory()
    async with factory() as session:
        session.add_all([
            LedgerDataset(id=_ACTIVE, project_id=_PID, year=_YEAR, status=DatasetStatus.active,
                          source_type="import", activated_at=datetime(2026, 1, 1)),
            LedgerDataset(id=_OLD, project_id=_PID, year=_YEAR, status=DatasetStatus.superseded,
                          source_type="import", activated_at=datetime(2025, 6, 1)),
        ])
        await session.flush()
        yield session
    await engine.dispose()


def _line(vdate, vtype, no, acct, debit=None, credit=None, *, dataset=_ACTIVE, company="001"):
    return TbLedger(
        id=uuid.uuid4(), project_id=_PID, year=_YEAR, company_code=company, voucher_date=vdate,
        voucher_type=vtype, voucher_no=no, account_code=acct,
        debit_amount=Decimal(debit) if debit else None, credit_amount=Decimal(credit) if credit else None,
        dataset_id=dataset,
    )


D = date(2025, 12, 31)


def _closing_world():
    """A = 结转凭证（6001 借 / 410301 贷）；B = 普通收入凭证；
    C = 与 A 同日同号、凭证字不同、没有本年利润分录；E = 与 A 同键但另一主体、没有本年利润分录；
    B 的同键在旧账套里有本年利润分录（不应影响当前账套）。"""
    return [
        _line(D, "转", "0001", "600101", debit="900.00"),
        _line(D, "转", "0001", "410301", credit="900.00"),
        _line(D, "记", "0002", "112201", debit="300.00"),
        _line(D, "记", "0002", "600101", credit="300.00"),
        _line(D, "收", "0001", "600101", credit="50.00"),
        _line(D, "收", "0001", "100201", debit="50.00"),
        _line(D, "转", "0001", "600101", credit="70.00", company="002"),
        _line(D, "转", "0001", "100201", debit="70.00", company="002"),
        _line(D, "记", "0002", "410301", credit="1.00", dataset=_OLD),
    ]


async def _query_rows(db, **kw):
    filters = LedgerQueryFilters(date_start=date(2025, 12, 1), date_end=D, account_codes=["6001"],
                                 amount_basis="magnitude", **kw)
    stmt = await LedgerSamplingService.build_ledger_query(db, _PID, _YEAR, filters)
    rows = (await db.execute(stmt)).scalars().all()
    return sorted((r.company_code, r.voucher_type, r.voucher_no) for r in rows)


async def test_closing_voucher_excluded_others_kept(db):
    db.add_all(_closing_world())
    await db.flush()
    got = await _query_rows(db, exclude_closing_codes=["4103"])
    # A（结转）排除；B / C / E 保留：凭证字不同、主体不同都不是同一张凭证，旧账套行不算
    assert got == [("001", "收", "0001"), ("001", "记", "0002"), ("002", "转", "0001")]


async def test_closing_switch_off_keeps_all(db):
    db.add_all(_closing_world())
    await db.flush()
    got = await _query_rows(db)
    assert ("001", "转", "0001") in got and len(got) == 4


async def test_anchor_voucher_keys_only_party_vouchers(db):
    db.add_all(_closing_world())
    aux = [
        ("甲公司", "客户", "记", "0002", "112201"),
        ("甲公司", "成本中心", "收", "0001", "100201"),  # 不是交易对手维度
        ("乙公司", "客户", "转", "0001", "112201"),
    ]
    for name, typ, vtype, no, acct in aux:
        db.add(TbAuxLedger(id=uuid.uuid4(), project_id=_PID, year=_YEAR, company_code="001", voucher_date=D,
                           voucher_type=vtype, voucher_no=no, account_code=acct, aux_type=typ, aux_name=name,
                           debit_amount=Decimal("1"), dataset_id=_ACTIVE))
    # 旧账套里甲公司还在另一张凭证上：不读
    db.add(TbAuxLedger(id=uuid.uuid4(), project_id=_PID, year=_YEAR, company_code="001", voucher_date=D,
                       voucher_type="转", voucher_no="0001", account_code="112201", aux_type="客户",
                       aux_name="甲公司", debit_amount=Decimal("1"), dataset_id=_OLD))
    await db.flush()

    keys = await anchor_voucher_keys(db, _PID, _YEAR, party_names=[" 甲公司 "], account_codes=["1122"])
    assert keys == [VoucherKey.of(year=_YEAR, company_code="001", voucher_date=D, voucher_type="记",
                                  voucher_no="0002")]
    got = await _query_rows(db, include_voucher_keys=[k.to_str() for k in keys])
    assert got == [("001", "记", "0002")]
    # 科目不对不取
    assert await anchor_voucher_keys(db, _PID, _YEAR, party_names=["甲公司"], account_codes=["2202"]) == []


async def test_no_anchor_party_means_empty_population(db):
    db.add_all(_closing_world())
    await db.flush()
    assert await anchor_voucher_keys(db, _PID, _YEAR, party_names=["", None]) == []
    assert await _query_rows(db, include_voucher_keys=[]) == []
    assert len(await _query_rows(db, include_voucher_keys=None)) == 4


async def test_population_stats_threshold_and_kth(db):
    db.add_all([
        _line(D, "记", "1", "600101", credit="100.00"),
        _line(D, "记", "2", "600101", credit="300.00"),
        _line(D, "记", "3", "600101", credit="200.00"),
        _line(D, "记", "4", "600101", debit="-500.00"),  # 红字：magnitude 口径记 500
    ])
    await db.flush()
    filters = LedgerQueryFilters(date_start=D, date_end=D, account_codes=["6001"], amount_basis="magnitude")
    query = await LedgerSamplingService.build_ledger_query(db, _PID, _YEAR, filters)
    s = await population_stats(db, query, threshold=Decimal("250"), k=2)
    assert (s.count, s.amount, s.key_count, s.key_amount, s.kth_amount) == (
        4, Decimal("1100.00"), 2, Decimal("800.00"), Decimal("300.00"))
    assert (await population_stats(db, query, k=10)).kth_amount is None
    plain = await population_stats(db, query)
    assert (plain.key_count, plain.kth_amount) == (0, None)


def test_closing_clause_pg_shape():
    """PG 下是非相关 NOT IN：子查询换到别名上、带外层同一账套条件与日期窗口（hashed SubPlan，不逐行相关）。"""
    tbl = TbLedger.__table__
    ds = uuid.uuid4()
    scope = sa.and_(tbl.c.project_id == _PID, tbl.c.year == _YEAR, tbl.c.dataset_id == ds,
                    tbl.c.is_deleted == sa.false())
    clause = closing_voucher_clause(tbl, ["4103"], scope, date_start=date(2025, 12, 27), date_end=D)
    sql = str(sa.select(tbl.c.id).where(scope, clause).compile(dialect=postgresql.asyncpg.dialect())).lower()
    assert "not in (select closing_line.company_code" in sql
    assert "coalesce(closing_line.voucher_type, '')" in sql
    for col in ("project_id", "year", "dataset_id", "is_deleted"):
        assert f"closing_line.{col} =" in sql, col
    assert "closing_line.account_code like" in sql
    # 子查询不引用外层行：不是相关子查询
    inner = sql.split("not in (select", 1)[1]
    assert "tb_ledger." not in inner
    assert str(closing_voucher_clause(tbl, ["", None], scope)) == str(sa.true())


@settings(max_examples=5, deadline=None)
@given(st.lists(st.integers(min_value=-10_000, max_value=10_000).filter(bool), min_size=1, max_size=12),
       st.integers(min_value=1, max_value=14))
def test_kth_amount_matches_sorted_order(amounts, k):
    """Property：第 k 大金额 = |金额| 降序第 k 个；≥ 阈值笔数与金额和逐笔一致。**Validates: Requirements 4.2**"""

    async def run():
        engine, factory = await _make_session_factory()
        try:
            async with factory() as s:
                s.add(LedgerDataset(id=_ACTIVE, project_id=_PID, year=_YEAR, status=DatasetStatus.active,
                                    source_type="import", activated_at=datetime(2026, 1, 1)))
                s.add_all(_line(D, "记", str(i), "600101", debit=f"{a}.00") for i, a in enumerate(amounts))
                await s.flush()
                f = LedgerQueryFilters(date_start=D, date_end=D, account_codes=["6001"], amount_basis="magnitude")
                q = await LedgerSamplingService.build_ledger_query(s, _PID, _YEAR, f)
                return await population_stats(s, q, threshold=Decimal("5000"), k=k)
        finally:
            await engine.dispose()

    loop = asyncio.new_event_loop()  # 不用 asyncio.run：它会把当前事件循环置空，污染后面用 get_event_loop() 的测试
    try:
        stats = loop.run_until_complete(run())
    finally:
        loop.close()
    mags = sorted((Decimal(abs(a)) for a in amounts), reverse=True)
    assert stats.count == len(amounts)
    assert stats.kth_amount == (mags[k - 1] if k <= len(mags) else None)
    assert stats.key_count == sum(1 for m in mags if m >= 5000)
    assert stats.key_amount == sum((m for m in mags if m >= 5000), Decimal("0"))


class TestVoucherExtractReadsExcludeClosing:
    async def _post(self, extra_filters: dict):
        from unittest.mock import AsyncMock, MagicMock, patch

        from httpx import ASGITransport, AsyncClient

        from app.services.ledger_scope_filters import PopulationStats
        from app.services.sampling_population_reconcile import PopulationReconcileFacts
        from tests.test_voucher_sampling_integration import (
            _PROJECT_A_ID, _make_app, _make_extract_request, _make_ledger_rows, _make_stats,
        )
        from tests.test_voucher_sampling_exclusion import _full_exclusions

        async def fake_codes(_db, _pid, codes):
            return (["410301"], True) if codes == ["4103"] else (list(codes), False)

        app, _ = _make_app()
        population = _make_ledger_rows(5)
        body = _make_extract_request()
        body["filters"].update(extra_filters)
        with patch("app.routers.voucher_sampling._authorize_and_validate_extract", new=AsyncMock(return_value=None)), \
                patch("app.routers.voucher_sampling.resolve_population_reconcile",
                      new=AsyncMock(return_value=PopulationReconcileFacts(available=False))), \
                patch("app.routers.voucher_sampling.resolve_final_population", new=AsyncMock(return_value=None)), \
                patch("app.routers.voucher_sampling.collect_exclusions", new=AsyncMock(return_value=_full_exclusions())), \
                patch("app.routers.voucher_sampling.resolve_effective_codes", new=AsyncMock(side_effect=fake_codes)), \
                patch("app.routers.voucher_sampling.population_stats",
                      new=AsyncMock(return_value=PopulationStats(count=8, amount=Decimal("0")))), \
                patch("app.routers.voucher_sampling.LedgerSamplingService") as svc:
            svc.build_ledger_query = AsyncMock(return_value=MagicMock())
            svc.execute_with_stats = AsyncMock(return_value=(population, _make_stats(population)))
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract", json=body)
        assert resp.status_code == 200, resp.text
        return svc.build_ledger_query.call_args_list, resp.json()["stats"]

    async def test_on_uses_mapped_profit_code_and_reports_count(self):
        calls, stats = await self._post({"exclude_closing": True})
        assert calls[0][0][3].exclude_closing_codes == ["410301"]
        assert calls[1][0][3].exclude_closing_codes == []  # 同条件不排除只用于计数
        assert stats["closing_excluded"] == 3

    async def test_off_by_default(self):
        calls, stats = await self._post({})
        assert len(calls) == 1 and calls[0][0][3].exclude_closing_codes == []
        assert calls[0][0][3].include_voucher_keys is None
        assert "closing_excluded" not in stats
