"""试算表调整列并发重算不得互相覆盖（2027-01-01 重药安徽连续批准 13 笔，L 那笔 2001 / 1002 没进试算表）。

会话 B 走「分录创建 / 修改后的异步重算」（``on_adjustment_changed`` 同一调用）：先汇总已批准分录，再写试算表。
会话 A 在 B 汇总之后批准一笔并提交。没有串行化时，B 用批准前的汇总覆盖 A 刚写的值。
修复：同一项目年度主体的试算表重算取事务级咨询锁（``tb_recalc_lock``），B 持锁期间 A 等待。

需要结构完整的 PostgreSQL（``pg_dump -s audit_platform`` 到临时库，``DATABASE_URL`` 指向它）；
``DATABASE_URL`` 指向共享库 audit_platform 时拒绝运行，连不上时跳过（``GT_REQUIRE_PG=1`` 则报错）。
"""
from __future__ import annotations

import asyncio
import os
import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.audit_platform_models import (
    AccountCategory, Adjustment, AdjustmentEntry, AdjustmentType, ReviewStatus, TrialBalance,
)
from app.models.core import Project, User
from app.services.trial_balance_service import TrialBalanceService

pytestmark = [pytest.mark.pg_only, pytest.mark.asyncio]

YEAR, CC = 2025, "001"
#: A 提交后 B 才继续；加锁后 A 等 B，B 等到超时就继续（不会死等）
WAIT_FOR_A = 3.0


def _url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("需要 PostgreSQL")
    if make_url(url).database == "audit_platform":
        pytest.skip("不在共享库上跑：请把 DATABASE_URL 指向 pg_dump -s 出来的临时库")
    return url


@pytest.fixture
async def world():
    engine = create_async_engine(_url(), poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    pid, uid = uuid.uuid4(), uuid.uuid4()
    g_old, g_new = uuid.uuid4(), uuid.uuid4()
    try:
        async with factory() as s:
            s.add(User(id=uid, username=f"tb_race_{uid.hex[:8]}", email=f"{uid.hex[:8]}@t.invalid",
                       hashed_password="x", role="auditor", is_active=True, is_deleted=False))
            s.add(Project(id=pid, name="【测试】试算表并发重算", client_name="【测试】", status="execution"))
            await s.flush()
            for code, name, cat in (("1002", "银行存款", AccountCategory.asset), ("2001", "短期借款", AccountCategory.liability)):
                s.add(TrialBalance(project_id=pid, year=YEAR, company_code=CC, standard_account_code=code,
                                   account_name=name, account_category=cat,
                                   unadjusted_amount=Decimal("1000"), audited_amount=Decimal("1000")))
            # 已批准：借 1002 100 / 贷 2001 100；待批：借 2001 30 / 贷 1002 30
            for gid, no, status, lines in (
                (g_old, "AJE-001", ReviewStatus.approved, (("1002", "100", "0"), ("2001", "0", "100"))),
                (g_new, "AJE-002", ReviewStatus.pending_review, (("2001", "30", "0"), ("1002", "0", "30"))),
            ):
                for i, (code, dr, cr) in enumerate(lines, 1):
                    head = Adjustment(project_id=pid, year=YEAR, company_code=CC, adjustment_no=no,
                                      adjustment_type=AdjustmentType.aje, account_code=code, entry_group_id=gid,
                                      debit_amount=Decimal(dr), credit_amount=Decimal(cr), review_status=status,
                                      origin="manual", created_by=uid)
                    s.add(head)
                    await s.flush()
                    s.add(AdjustmentEntry(adjustment_id=head.id, entry_group_id=gid, line_no=i,
                                          standard_account_code=code, debit_amount=Decimal(dr), credit_amount=Decimal(cr)))
            await s.commit()
    except Exception as exc:  # noqa: BLE001 — 连不上 / 缺表：环境问题
        await engine.dispose()
        if os.environ.get("GT_REQUIRE_PG"):
            raise
        pytest.skip(f"PostgreSQL 不可用或缺表：{type(exc).__name__}: {exc}"[:200])
    async with factory() as s:
        svc = TrialBalanceService(s)
        await svc.recalc_adjustments(pid, YEAR, company_code=CC)
        await svc.recalc_audited(pid, YEAR, company_code=CC)
        await s.commit()
    yield factory, pid, g_new
    async with factory() as s:
        ids = sa.select(Adjustment.id).where(Adjustment.project_id == pid)
        await s.execute(sa.delete(AdjustmentEntry).where(AdjustmentEntry.adjustment_id.in_(ids)))
        for model in (Adjustment, TrialBalance):
            await s.execute(sa.delete(model).where(model.project_id == pid))
        await s.execute(sa.text("DELETE FROM formula_value_provenance WHERE project_id = :p"), {"p": pid})
        await s.execute(sa.delete(Project).where(Project.id == pid))
        await s.execute(sa.delete(User).where(User.id == uid))
        await s.commit()
    await engine.dispose()


async def _tb(factory, pid) -> dict[str, tuple[Decimal, Decimal]]:
    async with factory() as s:
        rows = (await s.execute(sa.select(TrialBalance.standard_account_code, TrialBalance.aje_adjustment,
                                          TrialBalance.audited_amount).where(TrialBalance.project_id == pid))).all()
    return {r[0]: (r[1], r[2]) for r in rows}


async def test_concurrent_recalc_does_not_overwrite_a_newer_approval(world):
    factory, pid, g_new = world
    assert await _tb(factory, pid) == {"1002": (Decimal("100.00"), Decimal("1100.00")),
                                       "2001": (Decimal("100.00"), Decimal("1100.00"))}
    b_summed, a_committed = asyncio.Event(), asyncio.Event()

    async def session_b():  # 分录变更事件的异步重算
        async with factory() as s:
            original = s.execute

            async def execute(stmt, *args, **kwargs):
                result = await original(stmt, *args, **kwargs)
                if not b_summed.is_set() and "adjustment_entries" in str(stmt):
                    b_summed.set()
                    try:
                        await asyncio.wait_for(a_committed.wait(), WAIT_FOR_A)
                    except asyncio.TimeoutError:
                        pass  # 加锁后 A 在等 B：B 自己继续
                return result

            s.execute = execute  # type: ignore[method-assign]
            svc = TrialBalanceService(s)
            await svc.recalc_adjustments(pid, YEAR, company_code=CC, account_codes=["1002", "2001"])
            await svc.recalc_audited(pid, YEAR, company_code=CC, account_codes=["1002", "2001"])
            await s.commit()

    async def session_a():  # 批准 AJE-002 并在同一事务重算（复核协调器的做法）
        await b_summed.wait()
        async with factory() as s:
            await s.execute(sa.update(Adjustment).where(Adjustment.entry_group_id == g_new)
                            .values(review_status=ReviewStatus.approved))
            svc = TrialBalanceService(s)
            await svc.recalc_adjustments(pid, YEAR, company_code=CC, account_codes=["1002", "2001"])
            await svc.recalc_audited(pid, YEAR, company_code=CC, account_codes=["1002", "2001"])
            await s.commit()
        a_committed.set()

    await asyncio.wait_for(asyncio.gather(session_b(), session_a()), 30)
    # 1002：+100 −30；2001（贷方科目）：贷 100 借 30 ⇒ 自然方向 +70
    assert await _tb(factory, pid) == {"1002": (Decimal("70.00"), Decimal("1070.00")),
                                       "2001": (Decimal("70.00"), Decimal("1070.00"))}


async def test_revoke_racing_recalc_also_serialized(world):
    """撤回复核（协调器同样在事务里重算）与异步重算并发：最终值 = 撤回后的口径。"""
    factory, pid, g_new = world
    async with factory() as s:  # 先把 AJE-002 批准进去
        await s.execute(sa.update(Adjustment).where(Adjustment.entry_group_id == g_new)
                        .values(review_status=ReviewStatus.approved))
        svc = TrialBalanceService(s)
        await svc.recalc_adjustments(pid, YEAR, company_code=CC)
        await svc.recalc_audited(pid, YEAR, company_code=CC)
        await s.commit()
    b_summed, a_committed = asyncio.Event(), asyncio.Event()

    async def session_b():
        async with factory() as s:
            original = s.execute

            async def execute(stmt, *args, **kwargs):
                result = await original(stmt, *args, **kwargs)
                if not b_summed.is_set() and "adjustment_entries" in str(stmt):
                    b_summed.set()
                    try:
                        await asyncio.wait_for(a_committed.wait(), WAIT_FOR_A)
                    except asyncio.TimeoutError:
                        pass
                return result

            s.execute = execute  # type: ignore[method-assign]
            await TrialBalanceService(s).recalc_adjustments(pid, YEAR, company_code=CC)
            await s.commit()

    async def session_a():  # 撤回 AJE-002
        await b_summed.wait()
        async with factory() as s:
            await s.execute(sa.update(Adjustment).where(Adjustment.entry_group_id == g_new)
                            .values(review_status=ReviewStatus.draft))
            svc = TrialBalanceService(s)
            await svc.recalc_adjustments(pid, YEAR, company_code=CC)
            await svc.recalc_audited(pid, YEAR, company_code=CC)
            await s.commit()
        a_committed.set()

    await asyncio.wait_for(asyncio.gather(session_b(), session_a()), 30)
    tb = await _tb(factory, pid)
    assert {code: aje for code, (aje, _audited) in tb.items()} == {"1002": Decimal("100.00"), "2001": Decimal("100.00")}

