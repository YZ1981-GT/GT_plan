"""离屏披露手工触发：不开附注页 / 底稿披露 Tab，后端拉起 Node 执行器把底稿披露表刷进附注
（spec note-disclosure-pull-regression-and-headless-backend 任务 13，design §5.2 / §5.4；ADR-NPR-03 路线 A）。

执行器 = ``audit-platform/frontend/tools/headless-disclosure/run.mjs refresh``：在 Node 里跑附注页「全部刷新」的同一套前端
代码（prepare → 各底稿披露 Tab 的同一个 builder 离屏现算 → ``sync-from-workpaper`` → push → 后端重算），不翻译、不复制。

- 身份：子进程拿一枚**触发人本人**的短期 access 令牌（与登录同一签发函数，``purpose=headless_disclosure``，有效期 = 本次
  超时 + 余量），只经子进程 env 传入，不进命令行 / 日志 / 返回值；跑完即进黑名单（Redis 不可用时到期作废）。子进程的
  每个请求照常过各端点自己的门禁 ⇒ 触发人能做的它才能做，不提权。
- 范围：子进程只连本机环回地址；写请求只发取数 / 披露同步 / 重算这几个现有端点（执行器的 ``headlessWriteAllowlist``），
  四层人工保护与推送 ownership 重放都在这些端点里，原样生效。
- env 从零构造：不继承平台进程的数据库 / 密钥变量。
- 并发：本进程内同一项目同一年度同时只跑一个，全进程最多 ``MAX_CONCURRENT_RUNS`` 个；超出即拒绝（不排队）。
  多 worker 之间的互斥留给期 3（``platform_jobs``）。
- 新鲜度：构建产物与源码不一致时执行器拒绝运行（退出码 3）⇒ 这里报「不可用」，不拿旧版 builder 的数写附注。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

#: 执行器目录（前端源码同仓，解析前端 node_modules）
RUNNER_DIR = Path(__file__).resolve().parents[3] / "audit-platform" / "frontend" / "tools" / "headless-disclosure"
#: 单次运行墙钟上限（秒）：全部刷新实测几十秒级，留足余量
RUN_TIMEOUT_SECONDS = 300
#: 令牌有效期 = 超时 + 余量（秒）
TOKEN_GRACE_SECONDS = 60
#: 全进程同时运行的子进程上限（GT_HEADLESS_REFRESH_CONCURRENCY 覆盖，默认 4）。
#: 每个离屏刷新是一个 Node 子进程（内有 78 provider 计算），并发过高会吃内存 ⇒ 与
#: ``platform_job_worker.JOB_CONCURRENCY``（默认 4）同一量级：最多 4 家项目同时刷新。
#: 超出仍拒绝（不排队），调用方 _notes_step 已带 Busy 等待重试（自动排队）。
MAX_CONCURRENT_RUNS = max(1, int(os.environ.get("GT_HEADLESS_REFRESH_CONCURRENCY", "4") or 4))
#: 令牌用途标记（操作日志 / 排查时认得出）
TOKEN_PURPOSE = "headless_disclosure"
#: 执行器退出码：未构建或构建产物已过期
EXIT_BUILD_STALE = 3
_STDERR_TAIL = 4000
_LOOPBACK = re.compile(r"^http://(?:127\.0\.0\.1|\[::1\]|localhost):\d{1,5}$")
_SECTION_MAX = 64

_running: set[tuple[UUID, int]] = set()


class HeadlessRefreshError(Exception):
    """离屏刷新失败的基类；``str(exc)`` 是给用户看的中文原因。"""


class HeadlessRefreshUnavailable(HeadlessRefreshError):
    """执行器跑不起来：没有 Node、未构建或构建产物过期（503）。"""


class HeadlessRefreshBusy(HeadlessRefreshError):
    """同一项目年度正在跑，或全进程已达并发上限（409）。"""


class HeadlessRefreshTimeout(HeadlessRefreshError):
    """超时，子进程已终止（504）。"""


class HeadlessRefreshFailed(HeadlessRefreshError):
    """子进程报错退出或没有给出结果（502）。"""


async def consolidated_project_reason(db: Any, project_id: UUID, year: int) -> str | None:
    """合并项目不跑离屏附注刷新：原因与统一刷新跳过 ``refresh_notes`` 同一句；单体项目返回 None。

    离屏刷新写的是单体附注（``disclosure_notes``），合并附注在 ``consol_note_data`` 由合并模块生成。原先只有统一刷新
    跳过合并项目，手工触发端点与底稿写入后的自动入队照跑，底稿同步把已软删的单体附注章节复活（2026-12-21
    重庆医药集团 八、10 / 八、64 即此复活）。
    """
    from app.services.formula_hub.refresh import CONSOLIDATED_SKIP_REASONS
    from app.services.project_report_scope import consolidated_refresh_hint
    from app.services.report_engine import is_consolidated_report_project

    if not await is_consolidated_report_project(db, project_id):
        return None
    return f"{CONSOLIDATED_SKIP_REASONS['refresh_notes']}；{consolidated_refresh_hint(project_id, year)}"


def loopback_api_base(server: Any, default_port: int | None = None) -> str:
    """子进程回连本后端的地址：请求所在服务的端口，主机一律 127.0.0.1（不用 localhost：Windows 先试 ::1 多等约 2s）。"""
    port = None
    if isinstance(server, (tuple, list)) and len(server) >= 2 and isinstance(server[1], int):
        port = server[1]
    if port is None:
        from app.core.config import settings

        port = default_port or int(getattr(settings, "PORT", 9980))
    return f"http://127.0.0.1:{port}"


def mint_run_token(user_id: UUID, ttl_seconds: int) -> str:
    """触发人本人的短期 access 令牌（与登录同一签发函数；``purpose`` 只作标记，鉴权口径不变）。"""
    from app.core.security import create_access_token

    return create_access_token({"sub": str(user_id), "purpose": TOKEN_PURPOSE},
                               expires_delta=timedelta(seconds=ttl_seconds))


async def revoke_run_token(token: str, ttl_seconds: int) -> bool:
    """跑完即吊销（进黑名单，``get_current_user`` 查的同一个键）；Redis 不可用时返回 False，令牌到期自然作废。"""
    try:
        from app.core.redis import redis_client
        from app.services.auth_service import blacklist_token

        await blacklist_token(token, redis_client, ttl_seconds)
        return True
    except Exception as exc:  # noqa: BLE001 — 吊销是兜底，失败不影响已完成的刷新
        logger.warning("headless refresh token revoke skipped: %s", type(exc).__name__)
        return False


def child_env(*, token: str, api_base: str) -> dict[str, str]:
    """子进程 env：从零构造，只放 Node 运行必需的系统变量与本次的令牌 / 回连地址。"""
    env = {
        "GT_HEADLESS_TOKEN": token,
        "GT_HEADLESS_API_BASE": api_base,
        "NODE_ENV": "production",
        "NO_COLOR": "1",
        "PATH": os.environ.get("PATH", ""),
    }
    for name in ("SYSTEMROOT", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    return env


def _node_path() -> str:
    node = shutil.which("node")
    if not node:
        raise HeadlessRefreshUnavailable("服务器上没有 Node.js，离屏刷新跑不起来（需 Node 20+）")
    return node


def _runner_script(runner_dir: Path) -> Path:
    script = runner_dir / "run.mjs"
    if not script.is_file():
        raise HeadlessRefreshUnavailable(f"离屏执行器不存在：{script}")
    if not (runner_dir / "dist" / "entry.mjs").is_file():
        raise HeadlessRefreshUnavailable(
            "离屏执行器尚未构建：在 audit-platform/frontend 下执行 "
            "node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts")
    return script


def _process_group_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _popen(args: list[str], env: dict[str, str], cwd: str) -> subprocess.Popen:
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd,
                            **_process_group_kwargs())


async def _spawn(args: list[str], *, env: dict[str, str], cwd: str) -> subprocess.Popen:
    """拉起执行器子进程（测试在这一层换成假进程）。

    在线程里用 ``subprocess.Popen``，不用 ``asyncio.create_subprocess_exec``：Windows 开发服务器（``run_uvicorn.py``）
    跑在 SelectorEventLoop 上，它不支持子进程（``NotImplementedError``）。等待也放线程（``communicate``），
    任何事件循环下行为一致。
    """
    return await asyncio.to_thread(_popen, args, env, cwd)


def _kill_tree_blocking(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=False)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        proc.wait(timeout=5)
    except (subprocess.TimeoutExpired, ProcessLookupError, OSError) as exc:
        logger.warning("headless refresh child kill failed pid=%s: %s", proc.pid, exc)
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            pass


async def _kill_tree(proc: subprocess.Popen) -> None:
    """Windows 用 ``taskkill /T``（TerminateProcess 不连带子进程）；POSIX 向进程组发信号。"""
    if proc.poll() is not None:
        return
    await asyncio.to_thread(_kill_tree_blocking, proc)


def _tail(raw: bytes, token: str) -> str:
    """stderr 末尾（报错用）；令牌即使被打印出来也抹掉。"""
    text = raw.decode("utf-8", "replace")
    if token:
        text = text.replace(token, "***")
    return text[-_STDERR_TAIL:].strip()


# ── 产物过期 / 未构建时自动重建（spec real-project-eval-defect-closure R5）──────────────────────
# 改了离屏执行器引用的前端源码而没人重建，附注步骤就一直「不可用」（2026-12-21 22:00 起 17 个刷新任务因此失败）。
#: 单次重建墙钟上限（秒）；跨进程锁文件超过 上限 + 60 秒 视为陈旧锁
BUILD_TIMEOUT_SECONDS = 600
BUILD_CONFIG = "tools/headless-disclosure/vite.config.ts"
_build_lock = asyncio.Lock()


def auto_rebuild_enabled() -> bool:
    return os.environ.get("GT_HEADLESS_AUTO_REBUILD", "1").strip() != "0"


def _run_build_blocking(args: list[str], cwd: str) -> tuple[int, bytes]:
    proc = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=BUILD_TIMEOUT_SECONDS, check=False)
    return proc.returncode, proc.stdout


async def _build(runner_dir: Path) -> dict[str, Any]:
    """在 audit-platform/frontend 下跑一次 vite 构建（子进程放线程里，与执行器同一做法）。"""
    frontend = runner_dir.parents[1]
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        raise HeadlessRefreshUnavailable(f"缺少 {vite}，先在 audit-platform/frontend 执行 npm install")
    started = time.monotonic()
    try:
        code, out = await asyncio.to_thread(
            _run_build_blocking, [_node_path(), str(vite), "build", "--config", BUILD_CONFIG], str(frontend))
    except subprocess.TimeoutExpired:
        raise HeadlessRefreshUnavailable(f"构建超过 {BUILD_TIMEOUT_SECONDS} 秒未完成") from None
    if code != 0:
        raise HeadlessRefreshUnavailable(f"构建失败（退出码 {code}）：{_tail(out, '')[-800:]}")
    elapsed = int((time.monotonic() - started) * 1000)
    logger.info("headless runner auto-rebuilt in %sms", elapsed)
    return {"rebuilt": True, "rebuild_ms": elapsed}


async def rebuild_runner(runner_dir: Path, *, detected_at: float) -> dict[str, Any]:
    """串行重建：进程内一把锁 + 运行器目录下的锁文件（跨进程）。等锁期间别人已经建好（``dist/entry.mjs`` 比
    ``detected_at`` 新）就直接复用，不重复构建。失败抛 :class:`HeadlessRefreshUnavailable`。"""
    entry = runner_dir / "dist" / "entry.mjs"
    lock_path = runner_dir / ".auto-rebuild.lock"
    async with _build_lock:
        deadline = time.monotonic() + BUILD_TIMEOUT_SECONDS
        while True:
            if entry.is_file() and entry.stat().st_mtime > detected_at:
                return {"rebuilt": False, "rebuild_reused": True}
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                try:
                    if time.time() - lock_path.stat().st_mtime > BUILD_TIMEOUT_SECONDS + 60:
                        lock_path.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() > deadline:
                    raise HeadlessRefreshUnavailable("等待其他进程重建离屏执行器超时") from None
                await asyncio.sleep(1)
        try:
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return await _build(runner_dir)
        finally:
            lock_path.unlink(missing_ok=True)


async def _rebuild_or_raise(runner_dir: Path, reason: str) -> dict[str, Any]:
    """自动重建；关了开关或重建失败 ⇒ 抛不可用（原因 = 原报错 + 重建失败原因）。"""
    if not auto_rebuild_enabled():
        raise HeadlessRefreshUnavailable(reason)
    try:
        return await rebuild_runner(runner_dir, detected_at=time.time())
    except HeadlessRefreshUnavailable as exc:
        raise HeadlessRefreshUnavailable(f"{reason}；已尝试自动重建但失败：{exc}") from None


async def run_headless_refresh(
    *,
    project_id: UUID,
    year: int,
    user_id: UUID,
    section: str | None,
    api_base: str,
    timeout: float = RUN_TIMEOUT_SECONDS,
    runner_dir: Path | None = None,
    strict: bool = False,
    cancel_check: Any | None = None,
) -> dict[str, Any]:
    """跑一次离屏刷新（全部章节，或 ``section`` 一个章节），返回执行器结果（``ok`` / ``stage`` / ``outcomes`` / ``pending`` /
    ``push`` / ``refresh``）加本次运行信息；跑不起来、超时、出错时抛 ``HeadlessRefreshError`` 的子类。

    ``strict=True``：provider/push/formula 失败使调用方得到异常而非 ``ok=False`` 返回值。
    ``cancel_check``：可选 async callable，每秒调用一次，返回 True 时终止子进程。
    """
    if not _LOOPBACK.match(api_base):
        raise ValueError(f"离屏执行器只回连本机环回地址，拒绝 {api_base}")
    if section is not None and not (0 < len(section) <= _SECTION_MAX):
        raise ValueError("章节号长度不对")
    runner_dir = runner_dir or RUNNER_DIR
    node = _node_path()
    key = (project_id, int(year))
    if key in _running:
        raise HeadlessRefreshBusy("该项目本年度的离屏刷新正在运行，请等它结束")
    if len(_running) >= MAX_CONCURRENT_RUNS:
        raise HeadlessRefreshBusy("服务器同时在跑的离屏刷新已达上限，请稍后再试")
    _running.add(key)
    ttl = int(timeout) + TOKEN_GRACE_SECONDS
    started = time.monotonic()
    rebuild_info: dict[str, Any] = {}
    try:
        try:
            script = _runner_script(runner_dir)
        except HeadlessRefreshUnavailable as exc:
            if not (runner_dir / "run.mjs").is_file():
                raise
            rebuild_info = await _rebuild_or_raise(runner_dir, str(exc))  # 未构建 ⇒ 建一次
            script = _runner_script(runner_dir)
        for attempt in (1, 2):
            token = mint_run_token(user_id, ttl)  # 每次运行单独签发：重建可能耗掉前一张令牌的大半有效期
            try:
                code, stderr, result = await _run_once(
                    node, script, runner_dir, project_id=project_id, year=year, section=section,
                    token=token, api_base=api_base, timeout=timeout)
            finally:
                await revoke_run_token(token, ttl)
            if code == EXIT_BUILD_STALE:
                reason = _tail(stderr, token) or "离屏执行器构建产物不可用"
                if attempt == 1 and not rebuild_info:
                    rebuild_info = await _rebuild_or_raise(runner_dir, reason)  # 过期 ⇒ 重建后重跑一次
                    continue
                raise HeadlessRefreshUnavailable(reason)
            if code != 0:
                raise HeadlessRefreshFailed(
                    f"离屏执行器出错退出（退出码 {code}）：{_tail(stderr, token) or '没有输出'}")
            break
        if not isinstance(result, dict):
            raise HeadlessRefreshFailed("离屏执行器结果格式不对")
        elapsed_ms = int((time.monotonic() - started) * 1000)
        logger.info("headless refresh done project=%s year=%s section=%s ok=%s elapsed_ms=%s",
                    project_id, year, section, result.get("ok"), elapsed_ms)
        enriched = {**result, "project_id": str(project_id), "year": int(year), "section": section,
                "elapsed_ms": elapsed_ms, **rebuild_info}
        if strict and not result.get("ok"):
            err = result.get("error") or "离屏刷新未全部成功"
            raise HeadlessRefreshFailed(f"strict 模式：{err}")
        return enriched
    finally:
        _running.discard(key)


async def _run_once(
    node: str, script: Path, runner_dir: Path, *, project_id: UUID, year: int, section: str | None, token: str,
    api_base: str, timeout: float,
) -> tuple[int, bytes, Any]:
    """拉起一次执行器，返回 (退出码, stderr, 结果)；退出码非 0 时结果为 None。超时 / 取消时终止整棵进程树。"""
    with tempfile.TemporaryDirectory(prefix="gt_headless_", ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "result.json"
        args = [node, str(script), "refresh", "--project", str(project_id), "--year", str(int(year))]
        if section is not None:
            args += ["--section", section]
        args += ["--out", str(out)]
        proc = await _spawn(args, env=child_env(token=token, api_base=api_base), cwd=str(runner_dir.parents[1]))
        try:
            _stdout, stderr = await asyncio.wait_for(asyncio.to_thread(proc.communicate), timeout=timeout)
        except asyncio.TimeoutError:
            await _kill_tree(proc)
            raise HeadlessRefreshTimeout(f"离屏刷新超过 {int(timeout)} 秒未完成，已终止") from None
        except asyncio.CancelledError:
            await _kill_tree(proc)
            raise
        if proc.returncode != 0:
            return proc.returncode, stderr, None
        try:
            return 0, stderr, json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HeadlessRefreshFailed(f"离屏执行器没有给出可读的结果：{type(exc).__name__}") from None
