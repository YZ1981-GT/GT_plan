"""附注同步端点的死锁有限退避重试（spec note-stale-concurrency-deadlock-closure R4）。

为什么需要它（不是掩盖问题）：波次 2 已把 stale 写与底稿同步纳入同一 advisory 锁序，
同章节写者互斥；但离屏并发刷新是多章节多事务，跨章节交错时**行锁**仍可能成环
（advisory 只串行化同一章节，管不了「事务 A 持章节 1 等章节 2、事务 B 持章节 2 等章节 1」）。
这类 ShareLock 是**瞬时**的：PG 检测到环后会主动 abort 其中一方，被 abort 的那方重放即可。

安全前提（幂等性）：``sync_from_workpaper`` / ``sync_batch_from_workpaper`` 是「按章节写入
给定 table_data」的语义，同一载荷重放结果一致；且死锁发生时 PG 已回滚整个事务，
重放不会读到半写状态。**只对死锁重试**，其他异常原样抛出——业务性失败重试三次只是拖延。

🔴 重试前必须把 session 拉回干净事务（2026-12-21 复盘缺口 1）：路由用
``lambda: sync_xxx(db, ...)`` 捕获同一个 FastAPI ``Depends(get_db)`` 注入的 session，
而 PG 判死锁后**整个事务进入 aborted 态**（25P02），单章节路径的服务层没有 rollback。
不重置就重放 ⇒ 第二次 ``operation()`` 必撞 ``InFailedSQLTransactionError``，它不是死锁
⇒ ``is_deadlock_error`` 判 False ⇒ 不再重试 ⇒ 直接 500，R4 兜底等于没生效。
真库探针实证（``tmp_note_stale_fix/_probe_retry3_out.txt``）：被判死锁的一侧不 rollback
直接再查得到 ``InFailedSQLTransactionError``，rollback 后正常。

超限行为：如实抛回原异常（路由转 500 中文原因），不返回假成功。
"""
from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy.exc import DBAPIError

from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: PG 死锁 SQLSTATE（40P01 = deadlock_detected）。asyncpg 经 SQLAlchemy 包装后
#: ``DBAPIError.orig`` 是 asyncpg 异常，其 ``sqlstate`` 属性带该码。
_DEADLOCK_SQLSTATE = "40P01"


def is_deadlock_error(exc: BaseException) -> bool:
    """判定异常是否为 PG 死锁（沿 ``__cause__`` / ``orig`` / ``sqlstate`` 链找）。

    死锁在异步链路上可能以三种形态出现：SQLAlchemy ``DBAPIError`` 包装、
    asyncpg 原生 ``DeadlockDetectedError``、或事件流里的字符串描述。逐个探测而不是
    只认一类，避免漏判后重试失效（漏判的代价是端点直接 500）。

    🔴 文本判据只认英文 ``deadlock detected``（PG/asyncpg 的实际文案，40P01 的 message）。
    曾有一版加过中文分支 ``"死锁" in text``，被复盘判为过宽并删除：仓库里大量 docstring
    与业务异常文案含「死锁」二字（描述本治理背景），中文分支会把它们全判成死锁并白重试
    三次（业务性失败重试只是拖延，且与「只重试死锁」的设计意图冲突）。中文只是叙述语言，
    驱动层的错误文案始终是英文 ⇒ 中文分支没有识别价值，只有误判风险。
    """
    seen = 0
    current: BaseException | None = exc
    while current is not None and seen < 6:
        seen += 1
        if getattr(current, "sqlstate", None) == _DEADLOCK_SQLSTATE:
            return True
        if isinstance(current, DBAPIError):
            if getattr(current, "sqlstate", None) == _DEADLOCK_SQLSTATE:
                return True
            orig = getattr(current, "orig", None)
            if orig is not None and orig is not current:
                code = getattr(orig, "sqlstate", None)
                if code == _DEADLOCK_SQLSTATE:
                    return True
                text = str(orig).lower()
                if "deadlock detected" in text:
                    return True
        text = str(current).lower()
        if "deadlock detected" in text:
            return True
        current = current.__cause__ or current.__context__
        if current is exc:
            break
    return False


def _backoff_seconds(attempt: int) -> float:
    """指数退避 + 抖动；上限由 ``NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS`` 封顶。

    抖动是必需的：同批离屏刷新的多个事务同时被撞，固定退避会让它们再次同步撞上。
    """
    base = float(settings.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS)
    cap = float(settings.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS)
    delay = min(cap, base * (2 ** max(0, attempt - 1)))
    return delay * (1.0 + random.random() * 0.5)


def _looks_like_session(obj: object) -> bool:
    """session 判定：同时具备可调用的 ``rollback`` 与 ``execute``（不做 isinstance，
    以免 sqlalchemy 版本/代理层的类差异变成漏判）。"""
    return callable(getattr(obj, "rollback", None)) and callable(getattr(obj, "execute", None))


def _iter_candidate_objects(obj: object, depth: int = 0):
    """产出 ``obj`` 自身及可能持有 session 的候选（用于 partial/包装对象逐层下探）。"""
    yield obj
    if depth >= 2:
        return
    for attr in ("args", "keywords", "func"):
        inner = getattr(obj, attr, None)
        if inner is None or inner is obj:
            continue
        yield from _iter_candidate_objects(inner, depth + 1)


def _find_session(operation: Callable[[], Awaitable[T]]) -> object | None:
    """从 ``operation`` 探测被捕获的 DB session（同时有 ``rollback``/``execute``）。

    为什么靠探测而不是显式传参：路由写法是 ``run_with_deadlock_retry(
    lambda: sync_xxx(db, ...), label=...)``，``db`` 只存在于 lambda 的自由变量里，
    重试模块拿不到形参。遍历 lambda 的 ``__closure__`` 单元格内容，逐个候选对象
    （含 partial/包装对象逐层下探）判断是否像 session。

    保守语义：探测不到返回 None（调用方 no-op 跳过），**绝不因探测失败而不重试**。
    """
    cells = getattr(operation, "__closure__", None) or ()
    # 先看 lambda 闭包单元格里的对象
    for cell in cells:
        candidate = getattr(cell, "cell_contents", None)
        if candidate is None:
            continue
        for obj in _iter_candidate_objects(candidate):
            if _looks_like_session(obj):
                return obj
    # 非闭包形态（如直接传一个带 session 的对象、或已绑定方法）：看 operation 本身
    for obj in _iter_candidate_objects(operation):
        if _looks_like_session(obj):
            return obj
    return None


async def _reset_session_for_retry(
    operation: Callable[[], Awaitable[T]], label: str, db: object | None = None
) -> None:
    """死锁后把 session 拉回干净事务；拿不到 session 或 rollback 失败都只记日志。

    ``db`` 显式传入时直接用（推荐用法）；未传才回退到 ``_find_session(operation)``
    闭包探测（仅作兼容兜底——路由若改成偏函数/装饰器等非 lambda 包装形态，探测不到）。

    - rollback 在干净事务上调用无害（幂等），所以单章节（服务层不 rollback）与批量
      （``wp_disclosure_sync_batch`` except 分支已 rollback）两条路径共用同一实现；
    - rollback 自身失败（连接已断/会话失效）必须吞掉：重置失败不能阻断重试本身，
      真失败会由下一次 ``operation()`` 如实抛出。
    """
    session = db if db is not None else _find_session(operation)
    if session is None:
        logger.debug("%s 死锁重试：未获得 session，跳过事务重置", label)
        return
    try:
        await session.rollback()
    except Exception as exc:  # noqa: BLE001 - 重置失败不阻断重试，交给下一次调用如实抛
        logger.warning(
            "%s 死锁重试：session rollback 失败（不阻断重试）：%s", label, exc
        )


async def run_with_deadlock_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    label: str,
    db: object | None = None,
) -> T:
    """执行 ``operation``，遇 PG 死锁有限退避重试；其他异常与非启用状态原样抛出。

    ``operation`` 每次调用必须自己完成事务边界（服务内部 commit/rollback）。此外，
    每次重试前会尽力把 ``operation`` 捕获的 session rollback 回干净事务（见
    ``_reset_session_for_retry``）——PG 判死锁后事务进入 aborted 态，不重置就重放
    必撞 25P02 ``InFailedSQLTransactionError``，导致重试失效。

    ``db``（推荐显式传入）：重试前 rollback 用的 session。显式传 ``db=db`` 是**推荐
    用法**——调用方直接持有 FastAPI 注入的 session，语义确定，不依赖 ``operation``
    的闭包结构；不传时回退到 ``_find_session(operation)`` 闭包探测（仅作兼容兜底：
    若 ``operation`` 改成偏函数/装饰器等包装形态，探测可能失效，重试前重置会静默
    跳过）。守卫 ``test_wp_disclosure_sync_passes_explicit_db`` 钉住路由两处调用
    必须带 ``db=`` 实参，防止回退成隐式契约。
    """
    max_attempts = int(settings.NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS)
    if not settings.NOTE_SYNC_DEADLOCK_RETRY_ENABLED:
        return await operation()

    attempt = 0
    while True:
        attempt += 1
        try:
            return await operation()
        except Exception as exc:  # noqa: BLE001 - 下面按类型分流，不是吞异常
            if not is_deadlock_error(exc) or attempt >= max_attempts:
                if is_deadlock_error(exc):
                    logger.error(
                        "%s 死锁重试超限（%d/%d 次），如实失败：%s",
                        label, attempt, max_attempts, exc,
                    )
                raise
            delay = _backoff_seconds(attempt)
            logger.warning(
                "%s 遇 PG 死锁，%0.3fs 后重试（%d/%d）：%s",
                label, delay, attempt, max_attempts, exc,
            )
            await asyncio.sleep(delay)
            await _reset_session_for_retry(operation, label, db=db)


__all__ = ["is_deadlock_error", "run_with_deadlock_retry", "_find_session"]
