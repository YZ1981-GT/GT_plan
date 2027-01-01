"""试算表写入串行锁的静态守卫（不连库）。真库并发复现见 test_trial_balance_recalc_concurrency_pg.py。

- 三个重算方法、审定表发布、审定表域回写、批准补行：在第一次查库之前取锁（先汇总后取锁 = 没锁）；
- 报表生成：试算表锁在进程内锁和报表咨询锁之前（反过来会和「先重算再生成报表」的事务互等）；
- 非 PostgreSQL 不发锁语句。
"""
from __future__ import annotations

import ast
import inspect
import textwrap
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import report_provenance, tb_audited_writer
from app.services.adjustment_review_coordinator import AdjustmentReviewCoordinator
from app.services.formula_management.adjudication_writeback import AdjudicationWritebackService
from app.services.tb_recalc_lock import lock_trial_balance
from app.services.trial_balance_service import TrialBalanceService


def _calls(func) -> list[tuple[int, str]]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            out.append((node.lineno, name))
    return sorted(out)


def _first(calls, name):
    return min(line for line, n in calls if n == name)


@pytest.mark.parametrize("func", [
    TrialBalanceService.recalc_unadjusted,
    TrialBalanceService.recalc_adjustments,
    TrialBalanceService.recalc_audited,
    tb_audited_writer.publish_rows,
    AdjustmentReviewCoordinator.ensure_tb_rows,
], ids=lambda f: f.__qualname__)
def test_lock_before_first_query(func):
    calls = _calls(func)
    lock = _first(calls, "lock_trial_balance")
    queries = [line for line, n in calls if n in ("execute", "get_active_filter")]
    assert queries and lock <= min(queries), f"{func.__qualname__} 在取锁之前就查了库"


def test_adjudication_writeback_locks_before_reading_rows():
    method = next(getattr(AdjudicationWritebackService, n) for n in dir(AdjudicationWritebackService)
                  if "lock_trial_balance" in (inspect.getsource(getattr(AdjudicationWritebackService, n))
                                              if inspect.isfunction(getattr(AdjudicationWritebackService, n)) else ""))
    calls = _calls(method)
    assert _first(calls, "lock_trial_balance") < _first(calls, "execute")


def test_report_generation_lock_order():
    calls = _calls(report_provenance.generation_context)
    assert _first(calls, "lock_trial_balance") < _first(calls, "_lock") < _first(calls, "_advisory_lock")


@pytest.mark.asyncio
@pytest.mark.parametrize("dialect", ["sqlite", None])
async def test_no_lock_statement_outside_postgres(dialect):
    db = MagicMock()
    db.execute = AsyncMock()
    if dialect is None:
        db.get_bind = MagicMock(side_effect=RuntimeError("no bind"))
    else:
        db.get_bind = MagicMock(return_value=MagicMock(dialect=MagicMock(name=dialect)))
        db.get_bind.return_value.dialect.name = dialect
    await lock_trial_balance(db, "p", 2025)
    db.execute.assert_not_called()


@pytest.mark.asyncio
async def test_postgres_takes_xact_lock_keyed_by_project_year():
    db = MagicMock()
    db.execute = AsyncMock()
    db.get_bind = MagicMock()
    db.get_bind.return_value.dialect.name = "postgresql"
    await lock_trial_balance(db, "pid-1", 2025)
    stmt, params = db.execute.call_args.args
    assert "pg_advisory_xact_lock" in str(stmt) and params == {"k": "trial_balance_write:pid-1:2025"}
