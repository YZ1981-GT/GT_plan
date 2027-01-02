"""Ordered startup task registry, serial executor, and runtime report.

platform-architecture-convergence Tasks 10–12:
- ``app.main.lifespan`` executes ``STARTUP_TASKS`` via ``run_startup_tasks`` — this module
  is the **only** place that defines startup steps (order, criticality, bodies).
- Serial executor: critical failures re-raise; best_effort records and continues.
- Process-local readonly report snapshot for ``/api/health``.
- Each worker has a stable name in the report (not a bare count).

🔴 preexisting-test-failures-closure G11: the lifespan wiring of the original spec never
landed (main.py / health.py were left out of its commit), so main kept its own copy of
every step while this registry was only read by tests. The two drifted both ways (the
registry lost 3 event-handler registrations + the workpaper-sync prewarm; main's drift
self-check under-counted ``checksum_drift``). Add new startup steps here, never in main.py.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal, Sequence

from app.core import startup_candidate_gate as _candidate_gate
from app.core import startup_deferred as _deferred
from app.core import startup_migrations as _migrations
from app.workers.worker_helpers import write_heartbeat

Criticality = Literal["critical", "best_effort"]
TaskStatus = Literal["ok", "skipped", "failed", "deferred"]

logger = logging.getLogger("audit_platform")

# Sensitive fragments redacted from report ``detail`` (Req 6.6).
_SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(password|passwd|pwd)\s*[:=]\s*\S+"),
    re.compile(r"(?i)(token|api[_-]?key|secret|authorization)\s*[:=]\s*\S+"),
    re.compile(r"(?i)(postgres(?:ql)?|redis|mysql|mongodb)://[^\s\"']+"),
    re.compile(r"(?i)(DATABASE_URL|REDIS_URL|CONNECTION_STRING)\s*[:=]\s*\S+"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"),
)


def desensitize_detail(text: str | None) -> str | None:
    """Strip connection strings / passwords / tokens from a detail string."""
    if text is None:
        return None
    out = str(text)
    for pat in _SENSITIVE_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    # Truncate long traces; never ship full stacks with embedded credentials.
    if len(out) > 500:
        out = out[:500] + "…"
    return out


@dataclass
class StartupContext:
    """Mutable bag shared across serial startup tasks."""

    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    worker_tasks: list[asyncio.Task] = field(default_factory=list)
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "WARNING").upper())
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StartupTaskSpec:
    name: str
    phase: str
    criticality: Criticality
    run: Callable[[StartupContext], Awaitable[None] | None]
    timeout_seconds: float | None = None
    skip_condition: Callable[[StartupContext], str | None] | None = None
    #: 只能一个进程做：热重载交接时推迟到本进程成为 primary 后执行（``app.core.reload_handoff``）
    singleton: bool = False


@dataclass(frozen=True)
class StartupTaskResult:
    name: str
    phase: str
    status: TaskStatus
    duration_ms: int
    detail: str | None


# ---------------------------------------------------------------------------
# Process-local readonly runtime report
# ---------------------------------------------------------------------------

_runtime_report: tuple[StartupTaskResult, ...] | None = None


def get_startup_report() -> tuple[StartupTaskResult, ...] | None:
    """Return the last completed startup report snapshot (or None if not run)."""
    return _runtime_report


def reset_startup_report() -> None:
    """Test helper: clear the process-local report."""
    global _runtime_report
    _runtime_report = None


def _set_runtime_report(results: Sequence[StartupTaskResult]) -> None:
    global _runtime_report
    _runtime_report = tuple(results)


def update_task_result(name: str, *, status: TaskStatus, detail: str | None, duration_ms: int | None = None) -> bool:
    """后台阶段（推迟执行 / 后台核验）结束后回写报告里同名一项；没有这一项返回 False。"""
    global _runtime_report
    items = list(_runtime_report or ())
    for i, r in enumerate(items):
        if r.name == name:
            ms = r.duration_ms if duration_ms is None else duration_ms
            items[i] = StartupTaskResult(r.name, r.phase, status, ms, desensitize_detail(detail))
            _runtime_report = tuple(items)
            return True
    return False


def startup_report_as_dict(
    results: Sequence[StartupTaskResult] | None = None,
) -> dict[str, Any]:
    """Health-facing isomorphic projection; details are desensitized."""
    snapshot = results if results is not None else _runtime_report
    if snapshot is None:
        return {
            "status": "not_run",
            "tasks": [],
            "task_count": 0,
            "failed": [],
            "skipped": [],
            "deferred": [],
        }
    tasks = [
        {
            "name": r.name,
            "phase": r.phase,
            "status": r.status,
            "duration_ms": r.duration_ms,
            "detail": desensitize_detail(r.detail),
        }
        for r in snapshot
    ]
    return {
        "status": "complete",
        "tasks": tasks,
        "task_count": len(tasks),
        "failed": [t["name"] for t in tasks if t["status"] == "failed"],
        "skipped": [t["name"] for t in tasks if t["status"] == "skipped"],
        "deferred": [t["name"] for t in tasks if t["status"] == "deferred"],
    }


# ---------------------------------------------------------------------------
# Serial executor
# ---------------------------------------------------------------------------

async def run_startup_tasks(
    tasks: Sequence[StartupTaskSpec] | None = None,
    *,
    context: StartupContext | None = None,
    report: bool = True,
) -> list[StartupTaskResult]:
    """Run startup tasks serially in registry order.

    - ``critical`` failures are recorded then re-raised.
    - ``best_effort`` failures are recorded; execution continues.
    - ``singleton`` tasks are recorded ``deferred`` while this process is not primary (hot-reload
      handoff, ``app.core.reload_handoff``) and run in order once it is.
    - ``report=False``: do not touch the process report (the deferred runner writes back itself).
    - No DAG / parallelism / automatic retry.
    """
    from app.core import reload_handoff

    specs = tuple(tasks) if tasks is not None else STARTUP_TASKS
    ctx = context if context is not None else StartupContext()
    results: list[StartupTaskResult] = []
    deferred: list[StartupTaskSpec] = []

    for spec in specs:
        if spec.singleton and reload_handoff.defers_singletons():
            deferred.append(spec)
            results.append(StartupTaskResult(spec.name, spec.phase, "deferred", 0, reload_handoff.deferred_detail()))
            continue

        if _candidate_gate.apply_policy(spec, results, report, _set_runtime_report, StartupTaskResult, desensitize_detail):
            continue
        skip_reason: str | None = None
        if spec.skip_condition is not None:
            try:
                skip_reason = spec.skip_condition(ctx)
            except Exception as exc:  # noqa: BLE001 — treat skip probe failure as continue
                skip_reason = None
                logger.warning(
                    "[startup] skip_condition error for %s: %s", spec.name, exc
                )

        if skip_reason:
            results.append(
                StartupTaskResult(
                    name=spec.name,
                    phase=spec.phase,
                    status="skipped",
                    duration_ms=0,
                    detail=desensitize_detail(skip_reason),
                )
            )
            continue

        started = time.perf_counter()
        status: TaskStatus = "ok"
        detail: str | None = None
        raised: BaseException | None = None
        try:
            outcome = spec.run(ctx)
            if inspect.isawaitable(outcome):
                if spec.timeout_seconds is not None:
                    await asyncio.wait_for(outcome, timeout=spec.timeout_seconds)
                else:
                    await outcome
        except Exception as exc:
            status = "failed"
            detail = desensitize_detail(f"{type(exc).__name__}: {exc}")
            raised = exc

        duration_ms = int((time.perf_counter() - started) * 1000)
        results.append(
            StartupTaskResult(
                name=spec.name,
                phase=spec.phase,
                status=status,
                duration_ms=duration_ms,
                detail=detail,
            )
        )
        if report:
            _set_runtime_report(results)

        if raised is not None:
            if spec.criticality == "critical":
                raise raised
            logger.warning(
                "[startup] best_effort task %s failed (non-blocking): %s",
                spec.name,
                detail,
            )

    if report:
        _set_runtime_report(results)
    reload_handoff.schedule_deferred(deferred, ctx)
    return results


# ---------------------------------------------------------------------------
# Skip conditions
# ---------------------------------------------------------------------------

def _skip_if_bootstrap_done(_ctx: StartupContext) -> str | None:
    if os.environ.get("GT_BOOTSTRAP_DONE") == "1":
        return "GT_BOOTSTRAP_DONE=1"
    return None


def _skip_if_import_runner_disabled(_ctx: StartupContext) -> str | None:
    from app.core.config import settings

    if not settings.LEDGER_IMPORT_IN_PROCESS_RUNNER_ENABLED:
        return "LEDGER_IMPORT_IN_PROCESS_RUNNER_ENABLED=False"
    return None


# ---------------------------------------------------------------------------
# Task implementations (order-preserving extract from former main.lifespan)
# ---------------------------------------------------------------------------

def _task_setup_logging(ctx: StartupContext) -> None:
    from app.core.logging_config import setup_logging

    setup_logging(level=ctx.log_level, json_format=False)


# 迁移两步（执行 + 只读完整性核验）的实现在 app/core/startup_migrations.py（2026-11-04 抽出，原名保留）
_task_run_migrations = _migrations.run_migrations
_task_migration_mark_complete = _migrations.migration_mark_complete


async def _task_acnr_redis_inject(_ctx: StartupContext) -> None:
    from app.core.redis import get_redis
    from app.services.acnr.cache_epoch import set_redis_client

    acnr_redis = await get_redis()
    if acnr_redis is not None:
        set_redis_client(acnr_redis)

def _task_register_event_handlers(_ctx: StartupContext) -> None:
    from app.services.event_handlers import register_event_handlers

    register_event_handlers()

def _task_register_a13_event_handlers(_ctx: StartupContext) -> None:
    from app.services.a13_event_handler import register_a13_event_handlers

    register_a13_event_handlers()


def _task_register_phase_handlers(_ctx: StartupContext) -> None:
    from app.services.gate_rules_phase14 import register_phase14_rules
    from app.services.gate_rules_eqcr import register_eqcr_gate_rules
    from app.services.gate_rules_cross_check import register_cross_check_rules
    from app.services.gate_rules_chain import register_consistency_gate_rule
    import app.services.gate_rules_round6  # noqa: F401
    import app.services.gate_rules_evidence  # noqa: F401
    import app.services.gate_rules_b60  # noqa: F401
    import app.services.gate_rules_ai_content  # noqa: F401
    import app.services.gate_rules_cross_module_conflict  # noqa: F401
    from app.services.task_event_handlers import (
        register_event_handlers as register_task_handlers,
    )

    register_phase14_rules()
    register_eqcr_gate_rules()
    register_cross_check_rules()
    register_consistency_gate_rule()  # 需求 16.4：一致性门禁（observe 只提示）
    register_task_handlers()

    try:
        from app.services.event_bus import event_bus
        from app.services.consol_note_stale_handler import register_stale_handler
        from app.services.consol_trial_stale_handler import (
            register_consol_trial_stale_handler,
        )
        from app.services.consol_elimination_recalc_handler import (
            register_consol_elimination_recalc_handler,
        )

        register_stale_handler(event_bus)              # NOTE_UPDATED / NOTE_SECTION_SAVED → 合并附注 stale
        register_consol_trial_stale_handler(event_bus)  # TRIAL_BALANCE_UPDATED → 合并 trial stale
        register_consol_elimination_recalc_handler(event_bus)  # ELIMINATION_APPROVED → 重算
        from app.services.consol_note_formula_refresh_handler import (
            register_consol_note_formula_refresh_handler,
        )

        register_consol_note_formula_refresh_handler(event_bus)  # TB → 节点附注公式持久化
    except Exception as e:
        logging.getLogger("audit_platform").warning("[启动] 合并 stale handler 注册失败: %s", e)

    # 调整分录复核通过 / 撤回 → 试算表调整列 + 审定数重算
    try:
        from app.services.event_bus import event_bus
        from app.services.adjustment_approved_recalc_handler import register_adjustment_approved_recalc_handler

        register_adjustment_approved_recalc_handler(event_bus)
    except Exception as e:
        logging.getLogger("audit_platform").warning("[启动] 调整分录复核 recalc handler 注册失败: %s", e)

    # chain-closure-phase2-formula-push-engine 任务 11：试算表更新 / E1 底稿保存 → 公式推送
    try:
        from app.services.event_bus import event_bus
        from app.services.formula_push.triggers import register_formula_push_handlers

        register_formula_push_handlers(event_bus)
    except Exception as e:
        logging.getLogger("audit_platform").warning("[启动] 公式推送 handler 注册失败: %s", e)

    # formula-global-settings-sync R8：公式有效定义变化 → 报表标过期重算 / 底稿 / 附注 / 合并附注
    # （🔴 2026-11-14 抽到伴生模块 startup_formula.py：本文件已超行数门禁，
    #   且那里含「outbox 专用派发器注册已完成」的断言，见其文档头）
    try:
        from app.core.startup_formula import register_formula_settings_startup

        register_formula_settings_startup()
    except Exception as e:
        logging.getLogger("audit_platform").warning("[启动] 公式设置传播 handler 注册失败: %s", e)


async def _task_replay_startup_events(ctx: StartupContext) -> None:
    """事件恢复整体移出启动路径；只排后台任务，结果回写本项。

    🔴 2026-10-29 真实重启实测：前台哪怕只跑**一批**也不行 —— 恢复要对每条认领回来的条目
    真实重跑业务 handler（stale 传播 / 公式推送 / 循环联动，每条带 DB 往返），真库 PEL 积压
    264 条时一批 25 条就超过 ``wait_for(5s)``；超时异常被这里的 ``except`` 吞掉后，
    ``_last_replay_report`` 从不更新、后台续跑也排不上 ⇒ 每次启动白等 5 秒且恢复一条没做
    （启动报告实测 ``replay_startup_events=5047ms``、``events.replay_available=False``）。
    """
    from app.core.config import settings

    drain_task = asyncio.create_task(_drain_events_after_ready(ctx))
    ctx.extras["event_drain_task"] = drain_task
    ctx.worker_tasks.append(drain_task)

    try:
        from app.core.database import async_session
        from app.services.import_event_outbox_service import ImportEventOutboxService

        async with async_session() as db:
            max_attempts = int(settings.LEDGER_IMPORT_OUTBOX_MAX_RETRY_ATTEMPTS or 0)
            replay_kwargs: dict[str, Any] = {"limit": 100}
            if max_attempts > 0:
                replay_kwargs["max_attempts"] = max_attempts
            outbox_report = await ImportEventOutboxService.replay_pending(db, **replay_kwargs)
            await db.commit()
        if outbox_report.get("published_count"):
            logging.getLogger("audit_platform").info(
                "[启动] 重放导入事件 outbox: %s", outbox_report
            )
    except Exception:
        pass


#: 后台事件恢复的起跑延迟。两个作用：
#: ① 让 ``run_startup_tasks`` 先把报告定稿 —— 它每跑完一项都 ``_set_runtime_report(results)``，
#:    后台任务若在定稿前回写，整份报告会被随后的覆盖吞掉（实测 detail 为空就是这么来的）；
#: ② 与 workpaper 预热 / lazy route 验证错峰，不在同一瞬间抢 GIL（R5.1）。
EVENT_DRAIN_START_DELAY_S = float(os.getenv("GT_EVENT_DRAIN_DELAY", "2"))


async def _drain_events_after_ready(ctx: StartupContext) -> None:
    """服务已开始 accept 之后分批清空 Redis Stream 积压，进度回写启动报告。"""
    log = logging.getLogger("audit_platform")
    from app.services.event_bus import event_bus
    from app.core.gc_tuning import heavy_phase

    try:
        await asyncio.sleep(EVENT_DRAIN_START_DELAY_S)
        async with heavy_phase("event-replay"):
            recovered = await event_bus.drain_pending_events_in_background(ctx.stop_event)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — 恢复失败不得影响已在服务中的进程
        update_task_result("replay_startup_events", status="failed", detail=f"{type(exc).__name__}: {exc}")
        log.error("[启动] 后台事件恢复异常：%s", exc)
        return

    report = event_bus.get_replay_report()
    if not report.get("redis_available"):
        update_task_result(
            "replay_startup_events", status="skipped",
            detail=f"Redis 不可用，事件补拉不可用：{report.get('last_error') or '-'}",
        )
        return
    remaining = report.get("pending_remaining")
    update_task_result(
        "replay_startup_events", status="ok",
        detail=f"后台恢复 {recovered} 条，剩余 pending {remaining if remaining is not None else '未知'}",
    )
    if recovered:
        log.info("[启动] 后台恢复了 %s 个未处理事件（剩余 pending %s）", recovered, remaining)


def _task_validate_grammar(_ctx: StartupContext) -> None:
    from app.services.acnr.grammar import validate_grammar_on_startup

    validate_grammar_on_startup()


def _task_load_custom_functions(_ctx: StartupContext) -> None:
    """自定义函数落库加载（迁移 V290）：DB → 进程内注册表。best_effort，失败不阻断启动。"""
    from app.services.formula_custom_functions import load_from_db

    load_from_db()


async def _task_check_gin_index(_ctx: StartupContext) -> None:
    try:
        from app.core.database import async_session
        from app.services.gin_index_monitor import check_index_building_status

        async with async_session() as session:
            await check_index_building_status(session)
    except Exception as e:
        logging.getLogger("audit_platform").debug(
            "[启动] GIN index status check skipped (non-PG or unavailable): %s", e
        )


async def _task_check_libreoffice(_ctx: StartupContext) -> None:
    try:
        from app.services.libreoffice_pool import startup_health_check

        await startup_health_check()
    except Exception as e:
        logging.getLogger("audit_platform").debug(
            "[启动] LibreOffice health check skipped: %s", e
        )


def _task_validate_procedure_rollout(_ctx: StartupContext) -> None:
    from app.core.config import settings

    log = logging.getLogger("audit_platform.procedure_rollout")
    mode = settings.PROCEDURE_ROW_TASK_WRITE_MODE
    enabled = settings.PROCEDURE_ROW_TASKS_ENABLED
    dispatcher = settings.PROCEDURE_TASK_DISPATCHER_ENABLED

    valid_modes = {"legacy", "dual", "task_source", "paused"}
    if mode not in valid_modes:
        log.critical(
            "PROCEDURE_ROW_TASK_WRITE_MODE=%r 非法（合法值: %s），拒绝启动",
            mode, sorted(valid_modes),
        )
        sys.exit(1)

    if mode == "task_source" and not enabled:
        log.critical(
            "PROCEDURE_ROW_TASK_WRITE_MODE=task_source 但 PROCEDURE_ROW_TASKS_ENABLED=False "
            "（task overlay 不叠加 → 状态机写入无可见效果），拒绝启动",
        )
        sys.exit(1)

    if mode == "paused" and dispatcher:
        log.critical(
            "PROCEDURE_ROW_TASK_WRITE_MODE=paused 但 PROCEDURE_TASK_DISPATCHER_ENABLED=True "
            "（paused 态不应投递通知），拒绝启动",
        )
        sys.exit(1)

    log.info(
        "procedure rollout: mode=%s enabled=%s dispatcher=%s — OK",
        mode, enabled, dispatcher,
    )


async def _task_validate_template_manifest(_ctx: StartupContext) -> None:
    log = logging.getLogger("audit_platform")
    try:
        from app.services.template_manifest_loader import get_template_manifest_loader

        loader = get_template_manifest_loader()
        warnings = loader.validate()
        if warnings:
            log.warning(
                "[启动] 模板 manifest 校验 %d 项警告（version=%s）",
                len(warnings),
                loader.version() or "unknown",
            )
            for w in warnings[:8]:
                log.warning("  %s", w)
            if len(warnings) > 8:
                log.warning("  ... 还有 %d 项，详见 validate_template_manifest.py", len(warnings) - 8)
        else:
            log.info(
                "[启动] 模板 manifest 校验通过（version=%s）",
                loader.version() or "unknown",
            )
    except Exception as e:
        log.warning("[启动] 模板 manifest 校验失败（不阻塞启动）: %s", e)


async def _task_run_schema_drift_check(_ctx: StartupContext) -> None:
    from app.core.database import engine
    from app.core.schema_drift_detector import count_critical, run_drift_check_with_timeout

    log = logging.getLogger("audit_platform")
    try:
        items = await run_drift_check_with_timeout(engine, timeout_seconds=60.0)
        if items:
            critical_count = count_critical(items)
            health_status = "degraded" if critical_count > 0 else "healthy"
            log.warning(
                "[启动] 检测到 %d 个 schema 漂移（critical=%d）/ health=%s",
                len(items), critical_count, health_status,
            )
            for it in items[:5]:
                log.warning(
                    "  [%s] %s%s: %s",
                    it.drift_type, it.table,
                    f".{it.column}" if it.column else "",
                    it.detail,
                )
            if len(items) > 5:
                log.warning("  ... 还有 %d 项详见 /api/health", len(items) - 5)
            if critical_count > 0:
                print(
                    f"[GT-Backend] WARNING: {len(items)} schema drifts detected "
                    f"(critical={critical_count})"
                )
    except Exception as e:
        log.warning("[启动] schema 漂移检测失败（不阻塞启动）: %s", e)


async def _task_seed_builtin_template_sets(_ctx: StartupContext) -> None:
    from app.services.builtin_template_sets import ensure_builtin_template_sets  # 原先生成弹窗每次打开先 POST seed

    await ensure_builtin_template_sets()


async def _task_warm_render_caches(_ctx: StartupContext) -> None:
    log = logging.getLogger("audit_platform")
    try:
        from app.routers import wp_render_strategies  # noqa: F401
        _ = wp_render_strategies.RENDERER_DISPATCH
        from app.services.procedure_table_auto_service import _load_templates

        _load_templates()
        log.info(
            "[启动] render 热路径预热完成（RENDERER_DISPATCH=%d）",
            len(wp_render_strategies.RENDERER_DISPATCH),
        )
    except Exception as e:  # noqa: BLE001
        log.warning("[启动] render 热路径预热失败（忽略，改由首请求惰性导入）: %s", e)


def _task_check_attachment_security_gates(_ctx: StartupContext) -> None:
    from app.services.evidence_governance.attachment_security_gates import (
        check_attachment_security_gates_startup,
    )

    check_attachment_security_gates_startup()


async def _task_start_epoch_subscriber(_ctx: StartupContext) -> None:
    from app.services.acnr.cache_epoch import start_epoch_subscriber

    await start_epoch_subscriber()


def _task_acnr_invalidation_outbox_start(_ctx: StartupContext) -> None:
    from app.services.acnr.invalidation_outbox import get_dispatcher

    get_dispatcher().start()


async def _task_recover_ai_chat_runs(_ctx: StartupContext) -> None:
    from app.core.config import settings

    log = logging.getLogger("audit_platform")
    if not settings.AI_CHAT_STARTUP_RECOVERY_ENABLED:
        log.info("[ai-chat] 启动恢复已按配置关闭")
        return
    try:
        from app.core.database import async_session
        from app.services.ai_chat.run_coordinator import get_coordinator

        coordinator = get_coordinator()
        async with async_session() as db:
            report = await coordinator.recover_lease_expired_runs(db)
        if report.requeued:
            await coordinator.redispatch(report.requeued)
        if report.scanned:
            log.warning("[ai-chat] run 启动恢复：%s", report.as_dict())
    except Exception:
        log.error("[ai-chat] run 启动恢复失败（可能有 run 卡在 running）", exc_info=True)


async def _task_run_ai_chat_health_check(_ctx: StartupContext) -> None:
    log = logging.getLogger("audit_platform")
    try:
        from app.services.ai_chat.startup_health import run_ai_chat_startup_health_check

        report = await run_ai_chat_startup_health_check()
        if report.has_violations:
            log.warning("[ai-chat] %s", report.summary())
        else:
            log.info("[ai-chat] %s", report.summary())
    except Exception as exc:
        log.error("[ai-chat] 启动健康检查异常（不阻塞）: %s", exc)


async def _task_acnr_catalog_snapshot_gc(_ctx: StartupContext) -> None:
    """Best-effort GC — exceptions propagate to executor for report status=failed."""
    from app.services.acnr.catalog_snapshot_gc import run_db_aware_gc

    gc_report = await run_db_aware_gc(keep_recent=10)
    failures = gc_report.get("failed", [])
    if failures:
        # 这条任务是 best_effort：抛出只会让 startup report 如实标 failed，不阻断服务。
        # 若在这里吞掉，unlink OSError 虽写进 report，健康页却仍显示 ok，形成假成功。
        versions = ", ".join(str(item.get("version", "?")) for item in failures[:5])
        raise RuntimeError(f"ACNR snapshot GC 删除失败 {len(failures)} 项：{versions}")
    logging.getLogger("audit_platform").info(
        "ACNR snapshot GC: total=%s deleted=%s status=%s",
        gc_report.get("total_snapshots"),
        len(gc_report.get("deleted", [])),
        gc_report.get("reference_status"),
    )


# ── ready 之后才跑的重阶段调度（实现在 app/core/startup_deferred.py）────────────────
# 行数门要求打磨让本文件变小；这一组与「冻结的启动任务有序序列」无耦合，故整体搬走。
# 这里保留原名 re-export：STARTUP_TASKS 的 run= 引用与既有测试（按 startup_registry.
# _run_workpaper_prewarm 打 monkeypatch）都不用改。
_task_schedule_workpaper_sync_prewarm = _deferred.task_schedule_workpaper_sync_prewarm
_run_workpaper_prewarm = _deferred.run_workpaper_prewarm
_task_schedule_lazy_route_verification = _deferred.task_schedule_lazy_route_verification
_task_schedule_openapi_prewarm = _deferred.task_schedule_openapi_prewarm


def _task_install_sigterm(_ctx: StartupContext) -> None:
    from app.core.graceful_shutdown import install_sigterm_handler

    install_sigterm_handler()


def _task_print_ready(ctx: StartupContext) -> None:
    print(
        f"[GT-Backend] Ready on port {os.getenv('PORT', '9980')} "
        f"(log_level={ctx.log_level})"
    )


# ---------------------------------------------------------------------------
# Workers — each has a stable name in the registry / report
# ---------------------------------------------------------------------------

async def _supervise_worker(
    run_fn: Callable[[asyncio.Event], Awaitable[None]],
    stop_event: asyncio.Event,
    worker_name: str,
    *,
    restart_delay_seconds: float = 5.0,
) -> None:
    """监督必须持续运行的耐久 worker，异常退出时有限退避后重启。

    正常 stop_event / CancelledError 是关闭信号，不重启；普通 return 或异常才视为
    意外退出。当前只由 outbox replay 使用，避免把“配置关闭即正常 return”的条件 worker
    误判成故障。
    """
    consecutive_failures = 0
    while not stop_event.is_set():
        try:
            await run_fn(stop_event)
            if stop_event.is_set():
                return
            consecutive_failures += 1
            logger.error(
                "[worker-supervisor] %s 意外结束（return），将在 %.1fs 后重启",
                worker_name,
                restart_delay_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - supervisor 必须保护应用生命周期
            consecutive_failures += 1
            logger.exception(
                "[worker-supervisor] %s 意外崩溃（第 %d 次），将在 %.1fs 后重启",
                worker_name,
                consecutive_failures,
                restart_delay_seconds,
            )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=restart_delay_seconds)
        except asyncio.TimeoutError:
            pass


async def _heartbeat_loop(
    stop_event: asyncio.Event,
    *,
    worker_name: str,
    interval_seconds: float = 20.0,
) -> None:
    """独立维持心跳，避免业务退避/长事务期间 TTL 过期。"""
    while not stop_event.is_set():
        await write_heartbeat(worker_name)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            pass


def _make_worker_starter(
    worker_import: str,
    attr: str = "run",
) -> Callable[[StartupContext], None]:
    def _start(ctx: StartupContext) -> None:
        import importlib

        mod = importlib.import_module(worker_import)
        run_fn = getattr(mod, attr)
        if worker_import == "app.workers.outbox_replay_worker":
            task = asyncio.create_task(
                _supervise_worker(run_fn, ctx.stop_event, "outbox_replay_worker")
            )
        else:
            task = asyncio.create_task(run_fn(ctx.stop_event))
        ctx.worker_tasks.append(task)

    return _start


def _start_import_job_runner(ctx: StartupContext) -> None:
    from app.services.import_job_runner import ImportJobRunner

    task = asyncio.create_task(ImportJobRunner.run_forever(stop_event=ctx.stop_event))
    ctx.worker_tasks.append(task)


#: The one worker list: (stable report name, module whose ``run(stop_event)`` is started).
#: Both the lifespan (via ``STARTUP_TASKS``) and ``start_all_workers`` build their worker
#: specs from here — add a worker here only (main.py once kept its own copy).
#:
#: TODO: Worker 多副本去重（zero-downtime-deployment Task 9.2）—— 对仍需 in-process 的
#: worker（sla/outbox/cleanup），每轮 run loop 先 ``try_acquire_leadership("worker_name")``
#: 或用 ``@with_leader_lock``（``app.workers._leader_lock``）。
_WORKER_BINDINGS: tuple[tuple[str, str], ...] = (
    ("sla_worker", "app.workers.sla_worker"),
    ("event_loop_lag_worker", "app.workers.event_loop_lag_worker"),
    # 耐久任务队列深度 / 排队年龄采样：health 不在请求里扫任务表，只读本 worker 写的快照。
    ("capacity_queue_worker", "app.workers.capacity_queue_worker"),
    ("import_recover_worker", "app.workers.import_recover_worker"),
    ("outbox_replay_worker", "app.workers.outbox_replay_worker"),
    ("audit_log_writer_worker", "app.workers.audit_log_writer_worker"),
    ("budget_alert_worker", "app.workers.budget_alert_worker"),
    ("dataset_purge_worker", "app.workers.dataset_purge_worker"),
    ("staged_orphan_cleaner", "app.workers.staged_orphan_cleaner"),
    ("export_cleanup_worker", "app.workers.export_cleanup_worker"),
    ("time_machine_cleanup_worker", "app.workers.time_machine_cleanup_worker"),
    # procedure-delegation-notification / Task 10：有序 outbox dispatcher，
    # 受 PROCEDURE_TASK_DISPATCHER_ENABLED 控制（关闭时 worker 直接退出）。
    ("procedure_dispatcher_worker", "app.workers.procedure_dispatcher_worker"),
    # visibility-isolation-go-live-hardening Task 3 / R2：epoch 失效 Redis dispatcher，
    # 受 VISIBILITY_INVALIDATION_DISPATCHER_ENABLED 控制；Redis 不可用不阻塞启动（退避重连）。
    ("invalidation_dispatcher_worker", "app.workers.invalidation_dispatcher_worker"),
    # 知识库扫描件后台 OCR（dsh-kb-ocr-local-first-routing；受 KNOWLEDGE_OCR_WORKER_ENABLED 控制）。
    ("knowledge_ocr_worker", "app.workers.knowledge_ocr_worker"),
    # 知识文档索引队列（knowledge-retrieval-quality R6；受 KNOWLEDGE_INDEX_WORKER_ENABLED 控制）。
    ("knowledge_index_worker", "app.workers.knowledge_index_worker"),
    # 附件双队列后台提取（ocr-unified-source-closure 任务 2；受 ATTACHMENT_OCR_WORKER_ENABLED 控制）。
    ("attachment_ocr_worker", "app.workers.attachment_ocr_worker"),
    # 耐久 AI 批任务（附注预填 / 底稿复核）：DB 租约围栏、重启自动接管。
    ("ai_task_worker", "app.workers.ai_task_worker"),
    # 平台通用重任务：DB claim/lease/attempt fence，首个迁移对象为 bulk-tab import。
    ("platform_job_worker", "app.workers.platform_job_worker"),
    # OO→HTML apply 中断后的重驱（writeback-followup-issue-closure R3.2；选主，一轮一条）。
    ("oo_apply_redrive_worker", "app.workers.oo_apply_redrive_worker"),
    # V240：持久合并 operation，数据库 claim + lease 使重启后可恢复。
    ("consol_operation_worker", "app.workers.consol_operation_worker"),
    # V274（operation-log-and-last-login）：登录/操作日志按保留期每日清理。
    ("log_retention_worker", "app.workers.log_retention_worker"),
    # 2026-12-23 共享库深查产出：过期编辑锁批量释放（惰性清理只覆盖被再次 acquire 的资源，
    # 没人再碰的死锁永远 released_at IS NULL，实测最老 206 天）。
    ("editing_lock_cleanup_worker", "app.workers.editing_lock_cleanup_worker"),
)

# Stable worker names (always-on workers plus the conditional ImportJobRunner) — pinned
# contract, tests assert it equals the worker phase of ``STARTUP_TASKS`` in order.
WORKER_TASK_NAMES: tuple[str, ...] = (
    "sla_worker",
    "event_loop_lag_worker",
    "capacity_queue_worker",
    "import_recover_worker",
    "outbox_replay_worker",
    "audit_log_writer_worker",
    "budget_alert_worker",
    "dataset_purge_worker",
    "staged_orphan_cleaner",
    "export_cleanup_worker",
    "time_machine_cleanup_worker",
    "procedure_dispatcher_worker",
    "invalidation_dispatcher_worker",
    "knowledge_ocr_worker",
    "knowledge_index_worker",
    "attachment_ocr_worker",
    "ai_task_worker",
    "platform_job_worker",
    "oo_apply_redrive_worker",
    "consol_operation_worker",
    "log_retention_worker",
    "editing_lock_cleanup_worker",
    "ImportJobRunner.run_forever",
)


def start_all_workers(stop_event: asyncio.Event) -> list[asyncio.Task]:
    """Batch-start all workers outside the report (``app.main._start_workers`` re-exports it).

    Runs exactly the worker specs of ``STARTUP_TASKS`` (same bindings, order and
    ImportJobRunner skip condition) — there is no second worker list to drift.
    """
    ctx = StartupContext(stop_event=stop_event)
    for spec in _worker_specs():
        if _candidate_gate.skip_reason(spec.name):
            continue
        if spec.skip_condition is not None and spec.skip_condition(ctx):
            continue
        spec.run(ctx)
    return ctx.worker_tasks


def _worker_specs() -> tuple[StartupTaskSpec, ...]:
    specs: list[StartupTaskSpec] = [
        StartupTaskSpec(
            name=name,
            phase="workers",
            criticality="critical",
            run=_make_worker_starter(mod),
            singleton=True,
        )
        for name, mod in _WORKER_BINDINGS
    ]
    specs.append(
        StartupTaskSpec(
            name="ImportJobRunner.run_forever",
            phase="workers",
            criticality="critical",
            run=_start_import_job_runner,
            skip_condition=_skip_if_import_runner_disabled,
            singleton=True,
        )
    )
    return tuple(specs)


# ---------------------------------------------------------------------------
# Ordered registry — this IS the lifespan startup sequence (app.main runs it)
# ---------------------------------------------------------------------------

STARTUP_TASKS: tuple[StartupTaskSpec, ...] = (
    StartupTaskSpec(
        name="setup_logging",
        phase="bootstrap",
        criticality="critical",
        run=_task_setup_logging,
    ),
    StartupTaskSpec(
        name="verify_candidate_tree_identity", phase="bootstrap", criticality="critical",
        run=_candidate_gate.verify_tree_identity),
    StartupTaskSpec(
        name="run_migrations",
        phase="migration",
        criticality="best_effort",
        run=_task_run_migrations,
        skip_condition=_skip_if_bootstrap_done,
    ),
    StartupTaskSpec(
        name="migration_mark_complete",
        phase="migration",
        criticality="critical",
        run=_task_migration_mark_complete,
    ),
    StartupTaskSpec(
        # 自定义函数落库（迁移 V290）：启动时把 DB 里的自定义函数灌进进程内注册表。
        # best_effort：表缺失/库不可用时降级为进程内注册（路由写接口会 503），不阻断启动。
        name="load_custom_functions",
        phase="seeds",
        criticality="best_effort",
        run=_task_load_custom_functions,
    ),
    StartupTaskSpec(
        name="acnr_redis_inject",
        phase="infrastructure",
        criticality="critical",
        run=_task_acnr_redis_inject,
    ),
    StartupTaskSpec(
        name="register_event_handlers",
        phase="handlers",
        criticality="critical",
        run=_task_register_event_handlers,
    ),
    StartupTaskSpec(
        name="register_a13_event_handlers",
        phase="handlers",
        criticality="critical",
        run=_task_register_a13_event_handlers,
    ),
    StartupTaskSpec(
        name="register_phase_handlers",
        phase="handlers",
        criticality="critical",
        run=_task_register_phase_handlers,
    ),
    StartupTaskSpec(
        name="replay_startup_events",
        phase="handlers",
        criticality="best_effort",
        run=_task_replay_startup_events,
        singleton=True,
    ),
    StartupTaskSpec(
        name="validate_grammar_on_startup",
        phase="validation",
        criticality="critical",
        run=_task_validate_grammar,
    ),
    StartupTaskSpec(
        name="check_gin_index_status",
        phase="validation",
        criticality="best_effort",
        run=_task_check_gin_index,
    ),
    StartupTaskSpec(
        name="check_libreoffice_health",
        phase="validation",
        criticality="best_effort",
        run=_task_check_libreoffice,
    ),
    StartupTaskSpec(
        name="validate_procedure_rollout_config",
        phase="validation",
        criticality="critical",
        run=_task_validate_procedure_rollout,
    ),
    StartupTaskSpec(
        name="validate_template_manifest",
        phase="validation",
        criticality="best_effort",
        run=_task_validate_template_manifest,
    ),
    StartupTaskSpec(
        name="run_schema_drift_check",
        phase="validation",
        criticality="best_effort",
        run=_task_run_schema_drift_check,
    ),
    StartupTaskSpec(name="seed_builtin_template_sets", phase="seeds", criticality="best_effort",
                    run=_task_seed_builtin_template_sets, singleton=True),
    StartupTaskSpec(
        name="warm_render_caches",
        phase="caches",
        criticality="best_effort",
        run=_task_warm_render_caches,
    ),
    StartupTaskSpec(
        name="check_attachment_security_gates",
        phase="validation",
        criticality="critical",
        run=_task_check_attachment_security_gates,
    ),
    StartupTaskSpec(
        name="start_epoch_subscriber",
        phase="acnr",
        criticality="critical",
        run=_task_start_epoch_subscriber,
    ),
    StartupTaskSpec(
        name="acnr_invalidation_outbox_start",
        phase="acnr",
        criticality="critical",
        run=_task_acnr_invalidation_outbox_start,
        singleton=True,
    ),
    StartupTaskSpec(
        name="recover_ai_chat_runs",
        phase="ai",
        criticality="best_effort",
        run=_task_recover_ai_chat_runs,
        singleton=True,
    ),
    StartupTaskSpec(
        name="run_ai_chat_health_check",
        phase="ai",
        criticality="best_effort",
        run=_task_run_ai_chat_health_check,
    ),
    StartupTaskSpec(
        name="acnr_catalog_snapshot_gc",
        phase="acnr",
        criticality="best_effort",
        run=_task_acnr_catalog_snapshot_gc,
        singleton=True,
    ),
    *_worker_specs(),
    StartupTaskSpec(
        name="warm_workpaper_sync_registry",
        phase="caches",
        criticality="best_effort",
        run=_task_schedule_workpaper_sync_prewarm,
        singleton=True,
    ),
    StartupTaskSpec(
        name="verify_lazy_routes",
        phase="caches",
        # 冷启动只安排后台任务；候选路径在这里同步验证，失败必须阻止 server.started。
        criticality="critical",
        run=_task_schedule_lazy_route_verification,
    ),
    StartupTaskSpec(
        name="prewarm_openapi_schema",
        phase="caches",
        criticality="best_effort",
        run=_task_schedule_openapi_prewarm,
        singleton=True,
    ),
    StartupTaskSpec(
        name="install_sigterm_handler",
        phase="finalize",
        criticality="critical",
        run=_task_install_sigterm,
    ),
    StartupTaskSpec(
        name="print_ready",
        phase="finalize",
        criticality="critical",
        run=_task_print_ready,
    ),
)

# Frozen sequence for mutation / sequence-lock tests (Task 10).
FROZEN_STARTUP_SEQUENCE_NAMES: tuple[str, ...] = tuple(t.name for t in STARTUP_TASKS)

FROZEN_CRITICAL_SEQUENCE_NAMES: tuple[str, ...] = tuple(
    t.name for t in STARTUP_TASKS if t.criticality == "critical"
)


def assert_sequence_matches_frozen(
    tasks: Sequence[StartupTaskSpec] | None = None,
) -> None:
    """Raise AssertionError if task name order drifts from the frozen lock."""
    names = tuple(t.name for t in (tasks if tasks is not None else STARTUP_TASKS))
    if names != FROZEN_STARTUP_SEQUENCE_NAMES:
        raise AssertionError(
            f"startup sequence drift:\n  got={names}\n  frozen={FROZEN_STARTUP_SEQUENCE_NAMES}"
        )


def assert_criticality_matches_frozen(
    tasks: Sequence[StartupTaskSpec] | None = None,
) -> None:
    """Raise if any task's criticality differs from the frozen registry."""
    specs = tasks if tasks is not None else STARTUP_TASKS
    frozen_crit = {t.name: t.criticality for t in STARTUP_TASKS}
    for spec in specs:
        expected = frozen_crit.get(spec.name)
        if expected is None:
            raise AssertionError(f"unknown startup task in mutation: {spec.name}")
        if spec.criticality != expected:
            raise AssertionError(
                f"criticality drift for {spec.name}: "
                f"got={spec.criticality} frozen={expected}"
            )
