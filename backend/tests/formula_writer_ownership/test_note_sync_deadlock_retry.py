"""死锁兜底重试验收（任务 3.1）：只重试死锁、有限次、超限如实失败。

判据（对应 R4）：
  - 死锁异常 → 重试到成功为止，返回值正确；
  - 非死锁异常（业务性 ValueError / 冲突）→ **一次都不重试**，原样抛出；
  - 死锁持续发生 → 到 ``NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS`` 上限后抛原异常（不返回假成功）；
  - 开关关闭 → 一次都不重试；
  - 异常识别覆盖三种形态（sqlstate 属性 / DBAPIError.orig / 文本描述）。

🔴 缺口 1 修法验收（2026-12-21 复盘）：
  - session 状态契约（确定性，不依赖死锁时序）：用真 session 人为制造 aborted 事务，
    断言 ``_reset_session_for_retry`` 能把它拉回可用；
  - 变异自证：把 ``_reset_session_for_retry`` 调用注释掉，session 契约用例应打红。

🔴 缺口 2 修法验收（2026-12-21 复盘）：
  - 反例：业务异常文案里含「死锁」二字时**不得**判为死锁、不得重试；
  - 变异自证：把中文分支 ``"死锁" in text`` 加回，反例应打红。
"""
from __future__ import annotations

import ast
import pathlib

import pytest
import sqlalchemy as sa
from unittest.mock import patch

from app.services.disclosure.note_sync_deadlock_retry import (
    is_deadlock_error,
    run_with_deadlock_retry,
)


class _FakeDeadlock(Exception):
    """模拟 asyncpg DeadlockDetectedError：带 sqlstate 属性。"""

    sqlstate = "40P01"


class _FakeOther(Exception):
    sqlstate = "23505"  # unique_violation


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """退避 sleep 不打真实时间（否则 3 次重试要等零点几秒，测试变慢且不稳定）。"""
    async def _fast(_delay):
        return None
    monkeypatch.setattr(
        "app.services.disclosure.note_sync_deadlock_retry.asyncio.sleep", _fast
    )


@pytest.mark.asyncio
async def test_deadlock_is_retried_until_success():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _FakeDeadlock("deadlock detected")
        return {"synced": 1}

    result = await run_with_deadlock_retry(op, label="t")
    assert result == {"synced": 1}
    assert calls["n"] == 3


@pytest.mark.asyncio
async def test_non_deadlock_error_is_not_retried():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeOther("unique violation")

    with pytest.raises(_FakeOther):
        await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 1, "非死锁异常重试只是拖延失败，必须一次抛出"


@pytest.mark.asyncio
async def test_persistent_deadlock_raises_after_max_attempts():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeDeadlock("deadlock detected")

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_RETRY_ENABLED = True
        cfg.NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS = 3
        cfg.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS = 0.01
        cfg.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS = 0.02
        with pytest.raises(_FakeDeadlock):
            await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 3, "重试次数必须等于配置上限（超限如实失败）"


@pytest.mark.asyncio
async def test_retry_disabled_does_not_retry():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeDeadlock("deadlock detected")

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_RETRY_ENABLED = False
        with pytest.raises(_FakeDeadlock):
            await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_backoff_is_capped():
    from app.services.disclosure.note_sync_deadlock_retry import _backoff_seconds

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS = 1.0
        cfg.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS = 0.3
        delays = [_backoff_seconds(i) for i in range(1, 8)]
    assert all(d <= 0.3 * 1.5 + 1e-9 for d in delays), f"退避超出上限封顶：{delays}"


def test_is_deadlock_error_covers_three_shapes():
    # ① sqlstate 属性
    assert is_deadlock_error(_FakeDeadlock("x"))
    # ② DBAPIError 包装（orig 带 sqlstate）
    orig = _FakeDeadlock("deadlock detected")
    wrapped = sa.exc.DBAPIError("stmt", {}, orig, hide_parameters=True)
    assert is_deadlock_error(wrapped)
    # ③ 纯文本描述（事件流/字符串形态）
    assert is_deadlock_error(RuntimeError("DeadlockDetectedError: deadlock detected"))
    # 反例：非死锁一律 False
    assert not is_deadlock_error(_FakeOther("unique violation"))
    assert not is_deadlock_error(ValueError("附注未同步"))


# ─── 缺口 2 反例：业务异常文案含「死锁」二字不得判为死锁 ─────────────────────────────


def test_business_error_with_deadlock_keyword_is_not_deadlock():
    """🔴 缺口 2 反例：业务性异常文案里带「死锁」二字**不得**判成死锁。

    曾有一版加过中文分支 ``"死锁" in text``，会把仓库里大量 docstring/业务异常文案
    （描述本治理背景，如「事务 A 持章节 1 等章节 2 可能死锁」）全判成死锁并白重试三次。
    修法：删中文分支，只认英文 ``deadlock detected``（PG/asyncpg 的实际文案）。
    """
    # 业务异常文案含「死锁」二字
    business_exc = ValueError("附注同步可能死锁：事务 A 与事务 B 争抢章节锁")
    assert not is_deadlock_error(business_exc), (
        "业务性异常文案含「死锁」不得判成死锁（否则白重试三次只是拖延）"
    )

    # DBAPIError 包装的业务异常（orig 文案含「死锁」但无 sqlstate、无 "deadlock detected"）
    orig_biz = RuntimeError("章节死锁风险检测：请使用 advisory 协议")
    wrapped_biz = sa.exc.DBAPIError("stmt", {}, orig_biz, hide_parameters=True)
    assert not is_deadlock_error(wrapped_biz), (
        "DBAPIError 包装的业务异常文案含「死锁」不得判成死锁"
    )

    # 反例对照：真死锁（英文文案）必须判成
    assert is_deadlock_error(
        ValueError("asyncpg DeadlockDetectedError: deadlock detected on section lock")
    ), "真死锁（英文文案）必须判成"


@pytest.mark.asyncio
async def test_business_error_with_deadlock_keyword_is_not_retried():
    """🔴 缺口 2 端到端：业务性异常（文案含「死锁」）走重试包装时**一次都不重试**。"""
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise ValueError("附注同步可能死锁：请使用 advisory 协议串行化")

    with pytest.raises(ValueError):
        await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 1, (
        "业务性异常（即使文案含「死锁」）一次抛出，不重试"
    )


# ─── 缺口 1 修法验收：session 状态契约（确定性，不依赖死锁时序）──────────────────────


@pytest.mark.asyncio
@pytest.mark.pg_only
async def test_reset_session_for_retry_recovers_aborted_transaction():
    """🔴 缺口 1 修法验收（session 状态契约，确定性）：用真 PG session 人为制造 aborted
    事务（执行一条必然失败的 SQL），断言 ``_reset_session_for_retry`` 能把它拉回可用。

    为什么这能钉住缺口 1 的修法：路由用 ``lambda: sync_xxx(db, ...)`` 捕获同一个
    FastAPI ``Depends(get_db)`` 注入的 session，而 PG 判死锁后整个事务进入 aborted 态
    （25P02），单章节路径的服务层没有 rollback ⇒ 不重置就重放必撞 ``InFailedSQLTransactionError``
    ⇒ 重试失效。本用例用真 session 复现「aborted 态 → reset → 可用」链路，不依赖死锁时序
    （真库双事务成环不稳定），且确定性地能抓回「reset 没调用/调错对象」的变异。
    """
    import os
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import text

    db_url = os.getenv("DATABASE_URL", "")
    if not db_url.startswith("postgres"):
        pytest.skip("需要 PostgreSQL")

    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    try:
        async with session_factory() as session:
            # ① 执行一条必然失败的 SQL，让事务进入 aborted 态
            with pytest.raises(Exception):
                await session.execute(text("SELECT * FROM table_that_does_not_exist_xyz"))
            # SQLAlchemy 包装成 ProgrammingError，orig 是 asyncpg UndefinedTableError；
            # 事务已 aborted，后续语句必撞 InFailedSQLTransactionError（25P02）

            # ② 不 reset 直接再查，必撞 InFailedSQLTransactionError（复现缺口）
            with pytest.raises(Exception) as exc_info2:
                await session.execute(text("SELECT 1"))
            # 外层是 sqlalchemy AsyncAdapt_asyncpg_dbapi.Error（DBAPIError 子类），
            # 其 .orig 是 asyncpg.exceptions.InFailedSQLTransactionError（25P02）
            err_str = f"{type(exc_info2.value).__name__}: {exc_info2.value}"
            assert "InFailedSQLTransactionError" in err_str or "25P02" in err_str, (
                f"预期 InFailedSQLTransactionError/25P02，实际：{err_str[:150]}"
            )

            # ③ 模拟路由写法：lambda 捕获 session，reset 探测应能找到它
            async def op_captured():
                # 这个 op 不会真的执行，只是让 _find_session 从闭包探测
                await session.execute(text("SELECT 1"))
                return "ok"

            from app.services.disclosure.note_sync_deadlock_retry import (
                _reset_session_for_retry,
            )

            await _reset_session_for_retry(op_captured, label="test")

            # ④ reset 后 session 必须可用
            result = await session.execute(text("SELECT 1"))
            assert result.fetchone()[0] == 1, "reset 后 session 必须可用"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.pg_only
async def test_retry_resets_session_between_attempts():
    """🔴 缺口 1 端到端：模拟「死锁 → reset → 重放成功」链路（用假异常触发 reset 路径）。

    真库双事务成环不稳定（时序依赖），本用例用假死锁异常 + 真 session 验证：
    第一次调用让事务进入 aborted 态后抛 ``_FakeDeadlock`` → reset 探测到 session → rollback
    → 第二次成功（若 reset 没生效，第二次必撞 InFailedSQLTransactionError 而失败）。
    """
    import os
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import text

    db_url = os.getenv("DATABASE_URL", "")
    if not db_url.startswith("postgres"):
        pytest.skip("需要 PostgreSQL")

    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    try:
        async with session_factory() as session:
            calls = {"n": 0}

            async def op_with_deadlock_then_success():
                calls["n"] += 1
                if calls["n"] == 1:
                    # 第一次：让事务进入 aborted 态（模拟死锁后状态），然后抛死锁异常
                    with pytest.raises(Exception):
                        await session.execute(
                            text("SELECT * FROM table_not_exist_for_abort_test")
                        )
                    raise _FakeDeadlock("deadlock detected")
                # 第二次：reset 后应该可用
                result = await session.execute(text("SELECT 1"))
                return result.fetchone()[0]

            result = await run_with_deadlock_retry(op_with_deadlock_then_success, label="test")
            assert result == 1, "reset 后重放必须成功"
            assert calls["n"] == 2, "应该重试一次"
    finally:
        await engine.dispose()


# ─── 消隐式契约：显式 db 参数 + 路由 AST 守卫（2026-12-21 复盘改进）───────────────


@pytest.mark.asyncio
async def test_explicit_db_resets_without_closure_probe():
    """显式传 db 时不依赖闭包探测也能 reset。

    构造场景：``operation`` 是**无自由变量**的函数（``__closure__`` 为空或探测不到任何
    类 session 对象——这里给一个只有 ``rollback`` 没有 ``execute`` 的假 session，即使
    被塞进闭包也过不了 ``_looks_like_session`` 判定），但显式传 ``db=`` ⇒ 必须仍对它
    rollback。这证明 ``db=`` 路径不经过探测：将来若有人把 ``run_with_deadlock_retry``
    的 db 分支删掉退回纯探测，本用例会红（rollback 一次都没调）。
    """
    class _RollbackOnlySession:
        """只有 rollback、没有 execute ⇒ 永远过不了探测判定，只能靠显式 db 用到。"""
        def __init__(self):
            self.rollbacks = 0
        async def rollback(self):
            self.rollbacks += 1

    session = _RollbackOnlySession()
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        if calls["n"] < 2:
            raise _FakeDeadlock("deadlock detected")
        return "ok"

    result = await run_with_deadlock_retry(op, label="t", db=session)
    assert result == "ok"
    assert calls["n"] == 2
    assert session.rollbacks == 1, (
        "显式传 db 时 rollback 必须被调用（不依赖闭包探测）——"
        "本假对象没有 execute，探测路径永远找不到它"
    )


# AST 守卫：钉住路由两处 run_with_deadlock_retry 调用都带 db= 实参。
# 为什么用 AST：显式传参是**调用方结构**性质，功能测试全绿不代表没回退——
# 若将来有人删掉 db=db（退回隐式契约），死锁重试在「operation 非 lambda 形态」时
# 静默失效且无任何守卫打红；AST 判据在提交前就拦下。写法照同目录
# test_note_stale_lock_order_guard.py 的 _calls_in 判据。

_ROUTER_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "app" / "routers" / "wp_disclosure_sync.py"
)

#: 路由里两处调用的 label（少一处 = 调用被删/改名，守卫必须红而不是静默放行）
_EXPECTED_RETRY_LABELS = {"sync-from-workpaper", "sync-batch-from-workpaper"}


def _retry_calls_in_router() -> list[ast.Call]:
    tree = ast.parse(_ROUTER_PATH.read_text(encoding="utf-8"), filename=str(_ROUTER_PATH))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id == "run_with_deadlock_retry":
                out.append(node)
    return out


def test_wp_disclosure_sync_retry_calls_pass_explicit_db():
    """路由两处 run_with_deadlock_retry 调用必须都带 db=<session> 实参。

    消隐式契约的关键守卫：``db=`` 缺省时重试前重置退回 ``_find_session`` 闭包探测，
    而探测依赖 ``lambda: sync_xxx(db, ...)`` 的闭包结构——路由改成偏函数/装饰器等
    包装形态后探测不到，重置静默跳过、重试再次失效，且功能测试全绿。这里结构性拦截。
    """
    calls = _retry_calls_in_router()

    labels = {
        next(
            (kw.value.value for kw in c.keywords
             if kw.arg == "label" and isinstance(kw.value, ast.Constant)),
            None,
        )
        for c in calls
    }
    assert labels == _EXPECTED_RETRY_LABELS, (
        f"路由里 run_with_deadlock_retry 的 label 集合 {labels} != 预期 {_EXPECTED_RETRY_LABELS} ⇒ "
        f"调用被删/改名（守卫判据需同步，不允许静默失效）"
    )

    for c in calls:
        db_kw = next((kw for kw in c.keywords if kw.arg == "db"), None)
        assert db_kw is not None, (
            f"wp_disclosure_sync.py 行 {c.lineno} 的 run_with_deadlock_retry 调用没带 db= 实参 ⇒ "
            f"重试前重置退回闭包探测（隐式契约），路由包装形态一变就静默失效"
        )
        assert isinstance(db_kw.value, ast.Name) and db_kw.value.id == "db", (
            f"wp_disclosure_sync.py 行 {c.lineno} 的 db= 实参不是路由注入的 db（形态变了？守卫需同步）"
        )
