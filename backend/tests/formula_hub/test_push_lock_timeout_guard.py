# -*- coding: utf-8 -*-
"""公式推送咨询锁必须有等待上限（2026-12-12 实测缺陷修复的守卫）。

背景（真实故障，非假设）：共享库 ``platform_jobs`` 里 job ``2e490fac`` 在
``push_formulas`` 阶段卡了 **300.17 秒**（= ``platform_job_worker.LEASE_SECONDS``），
最后被 ``_settle_exhausted`` 判成「worker 租约过期且重试次数已耗尽」；原样重试的
``65577169`` **7.9 秒**就成功。根因：``_advisory_lock`` 用阻塞式
``pg_advisory_xact_lock`` 且**没有任何等待上限**——前一次推送的事务未释放锁时，
本次只能干等，直到租约到期被别人收口。用户看到的是完全误导的租约文案，
而且这一步的失败还被 ``run_refresh`` 吞成 ``partially_failed``（任务仍报 succeeded）。

三层各钉一条（故障注在被测函数的**下一层**，不断言生产函数自身被替换）：

1. **引擎层**：``_advisory_lock`` 必须设置 ``lock_timeout`` 并把 PG 的 55P03
   翻成 ``FormulaPushLockTimeout``；等待上限必须远小于 worker 租约（否则白等）。
2. **编排层**：``run_refresh`` 遇 ``FormulaPushLockTimeout`` 必须冒泡成
   ``RefreshBusy``，而不是记成单步 failed（那会让用户看不到「可重试」）。
3. **executor 层**：``RefreshBusy`` 必须转成 ``retryable = True`` 的异常，
   否则耐久任务把 attempt 用尽、又回到误导性的租约文案。

判据都断言真实调用链上的行为：第 1 条对**生产函数**注入假 DB（只替 ``db.execute``
这一层，不动 ``_advisory_lock`` 本身），并断言被调用的确实是生产模块里的函数。
"""
from __future__ import annotations

import asyncio
import inspect
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy.exc as sqlalchemy_exc

from app.services import platform_job_service as jobs
from app.services.formula_push import engine as push_engine
from app.services.formula_hub import refresh as refresh_mod
from app.services.formula_hub import refresh_executor
from app.workers import platform_job_worker

PID = uuid.UUID("64a7549f-a20a-434a-a027-5ac8d4baaf80")


# ── 假 DB：只替 execute 这一层（下一层），不动被测函数 ────────────────────────

class _LockTimeoutDBError(sqlalchemy_exc.DBAPIError):
    """sqlstate=55P03 的 DBAPIError（PG「lock not available」）。

    ``DBAPIError.orig`` 由 SQLAlchemy 自行赋值（要求真异常实例承载 traceback），
    故这里只构造带 sqlstate 的 ``orig`` 传给父类，不再另设 property。
    """

    def __init__(self):
        super().__init__(
            "SELECT pg_advisory_xact_lock(...)", {},
            _PgError("could not obtain lock on row", sqlstate="55P03"),
        )


class _OtherDbError(sqlalchemy_exc.DBAPIError):
    """非锁超时的 DB 错误（表不存在），用于证伪「一律当锁忙」。"""

    def __init__(self):
        super().__init__("SELECT ...", {}, _PgError('relation "x" does not exist', sqlstate="42P01"))


class _PgError(Exception):
    """带 sqlstate 的假 PG 错误（``DBAPIError.orig`` 需要真异常对象）。"""

    def __init__(self, message: str, sqlstate: str):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.pgcode = sqlstate
        self.diag = None


class FakePgDb:
    """记录所有 SQL 的假 AsyncSession；``raise_on_advisory`` 时取锁那步抛指定异常。"""

    def __init__(self, *, dialect: str = "postgresql", raise_on_advisory: Exception | None = None):
        self.dialect_name = dialect
        self.raise_on_advisory = raise_on_advisory
        self.calls: list[tuple[str, dict]] = []

    def get_bind(self):  # 生产代码经 db.get_bind().dialect.name 判方言（同步）
        return SimpleNamespace(dialect=SimpleNamespace(name=self.dialect_name))

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.calls.append((sql, dict(params or {})))
        if self.raise_on_advisory is not None and "pg_advisory" in sql:
            raise self.raise_on_advisory
        return SimpleNamespace(scalar=lambda: True)


def _timeout_sqls(db: FakePgDb) -> list[str]:
    return [s for s, _p in db.calls if "lock_timeout" in s]


def _lock_sqls(db: FakePgDb) -> list[str]:
    return [s for s, _p in db.calls if "pg_advisory" in s]


# ── 1. 引擎层：等待上限 + 55P03 转译 ─────────────────────────────────────────

def test_production_advisory_lock_is_the_one_under_test():
    """守卫对象必须是生产模块里的函数（防「测的是测试里的拷贝」这种假绿）。"""
    src = inspect.getsource(push_engine._advisory_lock)
    assert "pg_advisory_xact_lock" in src
    assert push_engine._advisory_lock.__module__ == "app.services.formula_push.engine"


@pytest.mark.asyncio
async def test_lock_sets_timeout_before_blocking_wait():
    """拿锁**之前**必须先设 lock_timeout —— 否则等待无上限，会白等满一整个租约。"""
    db = FakePgDb()
    await push_engine._advisory_lock(db, PID, 2025)
    assert _timeout_sqls(db), f"没有设置 lock_timeout：{db.calls}"
    assert _lock_sqls(db), "没有取咨询锁"
    # 顺序：lock_timeout 在 advisory lock 之前
    idx_timeout = next(i for i, (s, _p) in enumerate(db.calls) if "lock_timeout" in s)
    idx_lock = next(i for i, (s, _p) in enumerate(db.calls) if "pg_advisory" in s)
    assert idx_timeout < idx_lock, "lock_timeout 必须在取锁之前设置"


@pytest.mark.asyncio
async def test_lock_timeout_value_is_much_smaller_than_worker_lease():
    """等待上限必须远小于租约：租约到期才抛错等于没修（任务照旧被判死）。"""
    limit_ms = push_engine.ADVISORY_LOCK_TIMEOUT_MS
    lease_s = platform_job_worker.LEASE_SECONDS
    assert limit_ms > 0, "等待上限必须为正"
    assert limit_ms / 1000 < lease_s, (
        f"锁等待上限 {limit_ms}ms ≥ worker 租约 {lease_s}s：锁忙时会先被租约收口，"
        "又回到「租约过期且重试次数已耗尽」的误导文案"
    )
    # 留足余量：至少给租约的 2/3 以内，保证有明确错误先抛出
    assert limit_ms / 1000 <= lease_s * 2 / 3, (
        f"锁等待上限 {limit_ms}ms 相对租约 {lease_s}s 过大，错误可能晚于租约收口"
    )


@pytest.mark.asyncio
async def test_lock_timeout_error_is_translated_to_typed_exception():
    """PG 55P03 必须翻成 FormulaPushLockTimeout（调用方据此判可重试）。"""
    db = FakePgDb(raise_on_advisory=_LockTimeoutDBError())
    with pytest.raises(push_engine.FormulaPushLockTimeout) as exc_info:
        await push_engine._advisory_lock(db, PID, 2025)
    assert "锁忙" in str(exc_info.value) or "lock" in str(exc_info.value).lower()
    # 复位 lock_timeout（避免污染同一连接上的后续语句）
    assert len(_timeout_sqls(db)) >= 2, f"没有复位 lock_timeout：{db.calls}"


@pytest.mark.asyncio
async def test_other_db_errors_are_not_swallowed():
    """非锁超时的 DB 错误必须原样抛（不能一律当锁忙，否则真故障被掩盖）。"""
    db = FakePgDb(raise_on_advisory=_OtherDbError())
    with pytest.raises(sqlalchemy_exc.DBAPIError) as exc_info:
        await push_engine._advisory_lock(db, PID, 2025)
    assert not isinstance(exc_info.value, push_engine.FormulaPushLockTimeout), (
        "非锁超时错误被当成锁忙 ⇒ 真故障会被伪装成「稍后重试」"
    )


@pytest.mark.asyncio
async def test_sqlite_skips_lock_entirely():
    """SQLite（测试库）不加锁也不设 lock_timeout —— 保持既有测试可跑。"""
    db = FakePgDb(dialect="sqlite")
    await push_engine._advisory_lock(db, PID, 2025)
    assert not _lock_sqls(db)
    assert not _timeout_sqls(db)


# ── 2. 编排层：锁忙必须冒泡成 RefreshBusy ────────────────────────────────────

@pytest.mark.asyncio
async def test_run_refresh_bubbles_lock_timeout_as_busy(monkeypatch):
    """push 步骤抛锁超时 ⇒ run_refresh 抛 RefreshBusy，而不是记成单步 failed。

    故障注在**步骤函数**这一层（``run_refresh`` 是生产函数，保持不动）：
    只有真冒泡，用户才知道该重试；吞成 partially_failed 时任务还报 succeeded。
    """
    called: list[str] = []

    async def make_step(name: str, exc: Exception | None = None):
        async def _step(db, project_id, year, ctx):
            called.append(name)
            if exc is not None:
                raise exc
            return {"written": 0, "skipped": 0}
        return _step

    # push_formulas 依赖 recalc_tb —— 依赖步给成功 fake，聚焦锁忙分支
    step_fns = {
        "recalc_tb": await make_step("recalc_tb"),
        "link_workpapers": await make_step("link_workpapers"),
        "push_formulas": await make_step(
            "push_formulas", push_engine.FormulaPushLockTimeout("公式推送锁忙（等待超过 120000ms）")
        ),
    }

    with pytest.raises(refresh_mod.RefreshBusy):
        await refresh_mod.run_refresh(
            project_id=PID, year=2025, actor_id=uuid.UUID(int=1),
            steps=("push_formulas",), step_fns=step_fns,
        )
    assert "push_formulas" in called, "推送步骤应被调用过"


@pytest.mark.asyncio
async def test_run_refresh_still_swallows_ordinary_step_errors(monkeypatch):
    """普通步骤失败仍按原语义记 failed（本次只改锁忙这一类，不改其余）。"""
    async def bad_step(db, project_id, year, ctx):
        raise RuntimeError("普通步骤炸了")

    async def ok_step(db, project_id, year, ctx):
        return {"written": 0}

    result = await refresh_mod.run_refresh(
        project_id=PID, year=2025, actor_id=uuid.UUID(int=1),
        steps=("push_formulas",),
        step_fns={"recalc_tb": ok_step, "push_formulas": bad_step},
    )
    assert result["status"] == "partially_failed", (
        "依赖步成功 + 主步失败 = partially_failed（既有语义，本次不改）"
    )
    assert result["steps"]["push_formulas"]["status"] == "failed"
    assert "普通步骤炸了" in result["steps"]["push_formulas"]["error"]


# ── 3. executor 层：RefreshBusy ⇒ 可重试 ─────────────────────────────────────

def test_busy_error_is_retryable_but_plain_error_is_not():
    """两类异常的可重试标记必须不同 —— 相同就等于没修。"""
    assert refresh_executor.FormulaHubRefreshBusyError.retryable is True
    assert refresh_executor.FormulaHubRefreshError.retryable is False


def test_executor_turns_refresh_busy_into_retryable(monkeypatch):
    """executor 捕获 RefreshBusy 后必须抛 retryable 的那一类。"""
    async def busy_lock(*_a, **_kw):
        raise refresh_mod.RefreshBusy("本项目本年度正在刷新，请等待完成后再试")
        yield  # pragma: no cover - 使其成为 async context manager

    class _BusyLock:
        async def __aenter__(self):
            raise refresh_mod.RefreshBusy("本项目本年度正在刷新，请等待完成后再试")

        async def __aexit__(self, *_a):
            return False

    monkeypatch.setattr(refresh_mod, "project_refresh_lock", lambda *_a, **_kw: _BusyLock())

    async def _fake_report(*_a, **_kw):
        return True

    claim = SimpleNamespace(
        payload_ref={"year": 2025}, project_id=PID, actor_id=uuid.UUID(int=1), job_id=uuid.UUID(int=2),
    )

    # 权限校验那一层（下一层）替掉，聚焦锁忙分支
    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def execute(self, *_a, **_kw):
            return SimpleNamespace(scalar_one_or_none=lambda: SimpleNamespace(id=uuid.UUID(int=1)))

    monkeypatch.setattr("app.core.database.async_session", lambda: _FakeSession())

    async def _no_perm_check(*_a, **_kw):
        return None

    monkeypatch.setattr("app.deps.assert_project_permission", _no_perm_check)

    with pytest.raises(refresh_executor.FormulaHubRefreshBusyError):
        asyncio.run(refresh_executor.execute_formula_hub_refresh(claim, _fake_report))


def test_claim_failure_honours_retryable_flag():
    """耐久任务的失败收口按 retryable 决定是否再排队 —— 锁忙不该直接耗尽 attempt。"""
    src = inspect.getsource(jobs.finish_failure)
    assert "retryable" in src, "finish_failure 必须消费 retryable 标记"
    worker_src = inspect.getsource(platform_job_worker.run_once)
    assert "retryable" in worker_src, "worker 必须按 retryable 决定 retry_wait 还是终态失败"