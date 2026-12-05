"""Uvicorn 启动入口 — Windows 下在创建事件循环前切换 Selector 策略。

SQLAlchemy 2.0 异步引擎在 Windows ProactorEventLoop 下经 uvicorn 启动时，
greenlet_spawn 会触发 maximum recursion depth exceeded（迁移 / ORM 查询失败）。
本模块须在 ``asyncio.run()`` 之前设置事件循环策略，并在 uvicorn lifespan 之前
预跑数据库迁移。

用法（替代 ``python -m uvicorn``）::

    python run_uvicorn.py app.main:app --host 0.0.0.0 --port 9980 --reload
"""
from __future__ import annotations

import asyncio
import os
import sys


def _ensure_windows_selector_loop() -> None:
    if sys.platform != "win32":
        return
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    import uvicorn.loops.asyncio as _uv_asyncio_loop

    def _win_asyncio_setup(use_subprocess: bool = False) -> None:  # noqa: ARG001
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    _uv_asyncio_loop.asyncio_setup = _win_asyncio_setup


def _is_connection_refused(exc: BaseException) -> bool:
    """连不上数据库（端口未监听 / 容器未就绪）。鉴权失败、库不存在等不算，直接抛。"""
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        e = stack.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, (ConnectionRefusedError, ConnectionResetError, TimeoutError)):
            return True
        if isinstance(e, OSError) and (
            getattr(e, "errno", None) in (10061, 111, 61) or "Connect call failed" in str(e)
        ):
            return True
        for nxt in (e.__cause__, e.__context__, getattr(e, "orig", None)):
            if isinstance(nxt, BaseException):
                stack.append(nxt)
    return False


async def _wait_for_database(database_url: str) -> None:
    """等数据库能连上再跑迁移：Docker Desktop 刚启动时容器比后端晚就绪。

    只对「连接被拒绝 / 超时」重试，最多等 ``GT_DB_WAIT_SECONDS``（默认 120）秒；
    其他错误（密码错、库不存在）立即抛出，不掩盖真问题。
    """
    import logging
    import time

    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine

    if not database_url.startswith("postgresql"):
        return
    budget = float(os.environ.get("GT_DB_WAIT_SECONDS", "120"))
    deadline = time.monotonic() + budget
    log = logging.getLogger("audit_platform")
    attempt = 0
    while True:
        attempt += 1
        engine = create_async_engine(database_url, pool_pre_ping=False)
        try:
            async with engine.connect() as conn:
                await conn.execute(sa.text("SELECT 1"))
            if attempt > 1:
                log.warning("[启动] 数据库已就绪（第 %d 次尝试）", attempt)
            return
        except Exception as exc:  # noqa: BLE001
            if not _is_connection_refused(exc):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"数据库在 {budget:.0f} 秒内一直连不上（{exc}）。"
                    "请确认 Docker Desktop 已启动且 audit-postgres 容器为 healthy；"
                    "等待时长可用环境变量 GT_DB_WAIT_SECONDS 调整"
                ) from exc
            if attempt == 1:
                print(f"[启动] 数据库暂未就绪，等待中（最多 {budget:.0f} 秒）…", file=sys.stderr, flush=True)
            await asyncio.sleep(min(2.0, remaining))
        finally:
            await engine.dispose()


def _bootstrap_before_uvicorn() -> None:
    """在 uvicorn ASGI lifespan 之前执行迁移等 DB 启动任务。

    Windows 下 uvicorn 的 lifespan 运行在嵌套 greenlet 上下文中，
    SQLAlchemy async 引擎 ``connect()`` 会触发 maximum recursion depth exceeded。
    在独立 ``asyncio.run()`` 中先完成迁移，lifespan 内跳过重复执行。

    Candidate mode (GT_EXPECTED_CANDIDATE_TREE_OID set):
      - The launcher must already set GT_BOOTSTRAP_DONE=1; otherwise exit 2 before migration.
      - Skip pre-bootstrap migration entirely.
      - Port is taken from UVICORN_PORT/UVICORN_HOST (not --port).
    """
    if os.environ.get("GT_BOOTSTRAP_DONE") == "1":
        return

    # 候选模式：启动器必须先显式设置 GT_BOOTSTRAP_DONE=1；否则拒绝启动，而不是在这里补写。
    # 这样从错误 worktree / 错误启动脚本拉起候选实例，也不会先跑迁移或偷偷绕过启动协议。
    if os.environ.get("GT_EXPECTED_CANDIDATE_TREE_OID"):
        print("候选模式要求启动器预先设置 GT_BOOTSTRAP_DONE=1，启动期不得执行迁移", file=sys.stderr)
        raise SystemExit(2)

    async def _run() -> None:
        import logging

        from app.core.config import settings
        from app.core.logging_config import setup_logging
        from app.core.migration_runner import MigrationRunner

        log_level = os.getenv("LOG_LEVEL", "WARNING").upper()
        setup_logging(level=log_level, json_format=False)
        await _wait_for_database(settings.DATABASE_URL)
        # 使用独立引擎并在引导结束后 dispose，避免污染 app.core.database.engine
        # （bootstrap 的 asyncio.run 关闭后，共享引擎连接会绑定已死 loop）。
        runner = MigrationRunner(database_url=settings.DATABASE_URL)
        try:
            result = await runner.run_pending()
            if result.executed:
                logging.getLogger("audit_platform").info(
                    "[启动] run_uvicorn 预引导迁移完成: %s", result.executed
                )
        finally:
            await runner.close()
        logging.getLogger("audit_platform").info("[启动] run_uvicorn 预引导完成（迁移）")

    asyncio.run(_run())
    os.environ["GT_BOOTSTRAP_DONE"] = "1"


_ensure_windows_selector_loop()
_bootstrap_before_uvicorn()

from uvicorn.main import main  # noqa: E402


if __name__ == "__main__":
    # 🔴 windows_expand_args=False 不可删：uvicorn 的 main 是 click 命令，click 在
    # Windows 上默认 windows_expand_args=True，会把 sys.argv 里的 glob 按 **当前工作
    # 目录** 展开（Linux 由 shell 展开，Windows 由 click 自己 glob）。
    #
    # start-dev.bat 传的 `--reload-exclude "tmp_*"` 引号会被 cmd/MSVCRT 剥掉，裸
    # `tmp_*` 进 argv 后被 click 展开成 backend/ 下的全部 tmp_* 文件：第 1 个当作
    # --reload-exclude 的值，其余全部溢出成位置参数 ⇒ 后端起不来，只报
    #     Error: Got unexpected extra arguments (tmp_check_resolve.py tmp_...)
    # 而完全看不出是 --reload-exclude 的锅。
    #
    # `*.pyc` / `*.json` 那两个 --reload-exclude 长期没炸只是侥幸：backend/ 根下这
    # 两类文件恰好为 0 个，glob 无匹配时 click 原样保留 —— 根目录一旦落一个 .json
    # 就会以同样方式炸。这些 pattern 本就该原样交给 uvicorn 的 reload 过滤器（它
    # 内部用 fnmatch 自己匹配），任何 argv 层展开都是错的。
    #
    # --reload 时新 worker 就绪后才停旧 worker（reload_supervisor；GT_OVERLAP_RELOAD=0 退回 uvicorn 原来的方式）。
    import reload_supervisor

    reload_supervisor.install()
    main(windows_expand_args=False)
