"""统一刷新（spec formula-hub-data-chain-closure R1）：唯一一套刷新编排，以耐久任务执行。

步骤可勾选，依赖自动补齐；每步独立会话 + 提交（步骤间结果不互相回滚），某步失败只跳过依赖它的步骤。
同项目同年度同时只跑一个：任务期间持数据库会话级咨询锁（跨进程有效；SQLite 测试跳过）。

步骤实现复用既有服务（不复制计算）：试算表 / 生成 / 推送取 ``ChainOrchestrator`` 的步骤函数，
公式运行时应用取 ``DraftRefreshOrchestrator``，附注从底稿刷新取离屏刷新 ``run_headless_refresh``，
表间关联取 ``formula_hub.table_linkage``。

合并项目（``report_scope='consolidated'``，由 executor 读出后传入）跳过 :data:`CONSOLIDATED_SKIP_REASONS`
里只适用于单体的步骤，每步写明中文原因并指向合并模块全量刷新；不在这里转调合并刷新（批量并发时合并项目
可能先于子企业跑完，顺序另议）。
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)

STEPS: tuple[str, ...] = (
    "recalc_tb", "generate_workpapers", "generate_reports", "generate_notes",
    "link_workpapers", "push_formulas", "apply_runtime", "refresh_notes",
)
STEP_LABELS: dict[str, str] = {
    "recalc_tb": "重算试算表（四表 → 未审数 → 调整 → 审定数）",
    "generate_workpapers": "生成底稿",
    "generate_reports": "生成报表",
    "generate_notes": "生成附注",
    "link_workpapers": "底稿表间关联（明细表 → 审定表）",
    "push_formulas": "公式推送（试算表 → 底稿 → 附注）",
    "apply_runtime": "应用公式运行时（底稿 / 审定表 / 附注公式）",
    "refresh_notes": "附注从底稿披露表刷新",
}
DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "generate_workpapers": ("recalc_tb",),
    "generate_reports": ("recalc_tb",),
    "generate_notes": ("generate_reports",),
    "link_workpapers": ("recalc_tb",),
    "push_formulas": ("recalc_tb",),
    "apply_runtime": ("recalc_tb", "push_formulas"),
    "refresh_notes": ("recalc_tb", "push_formulas"),
}
DEFAULT_STEPS: tuple[str, ...] = ("recalc_tb", "generate_reports", "link_workpapers", "push_formulas", "refresh_notes")

#: 合并项目上只适用于单体的步骤 → 为什么不适用。这些步骤按本项目自己的四表库 / 试算表取数、写单体那一层；
#: 合并项目的试算表、报表、附注由合并模块生成（consol_trial、financial_report 合并槽位、consol_note_data）。
#: generate_reports 照常执行会把与单体共用的 financial_report 槽位写成 0（2026-12-21 重庆医药集团实测 420 行全 0）。
#: 生成底稿（按 consolidated / group_audit 旗标匹配模板）与底稿表间关联（底稿内部明细 → 审定表）
#: 合并项目也可以有，照常执行。
CONSOLIDATED_SKIP_REASONS: dict[str, str] = {
    "recalc_tb": "合并项目的试算表是合并试算（各子企业审定数汇总），不按本项目四表库重算",
    "generate_reports": "单体报表生成按本项目试算表取数，合并项目没有自己的试算表，会把合并报表写成 0",
    "generate_notes": "单体附注生成不适用于合并项目，合并附注由合并模块生成",
    "push_formulas": "公式推送只服务单体项目，合并项目的取数推送由合并模块负责",
    "apply_runtime": "公式运行时按本项目四表库与单体报表口径应用，不适用于合并项目",
    "refresh_notes": "附注从底稿披露表刷新只写单体附注，合并附注由合并模块生成",
}
#: 合并项目按设计跳过的步骤带这个标记：重试不会把它们当失败重跑（结果只会一样）
CONSOLIDATED_SKIP_CODE = "consolidated_project"


class RefreshRequestError(ValueError):
    pass


class RefreshBusy(RuntimeError):
    pass


def resolve_steps(requested: Iterable[str] | None) -> list[str]:
    """校验步骤名并补齐依赖，按规范顺序返回。"""
    wanted = list(requested) if requested else list(DEFAULT_STEPS)
    unknown = [s for s in wanted if s not in STEPS]
    if unknown:
        raise RefreshRequestError(f"未知刷新步骤：{'、'.join(unknown)}")
    resolved = set(wanted)
    grew = True
    while grew:
        grew = False
        for step in list(resolved):
            for dep in DEPENDENCIES.get(step, ()):
                if dep not in resolved:
                    resolved.add(dep)
                    grew = True
    return [s for s in STEPS if s in resolved]


@asynccontextmanager
async def project_refresh_lock(project_id: uuid.UUID, year: int):
    """会话级咨询锁：拿不到 ⇒ ``RefreshBusy``。SQLite（测试）不加锁。"""
    from app.core.database import engine

    if engine.dialect.name != "postgresql":
        yield
        return
    key = f"formula_hub_refresh:{project_id}:{year}"
    async with engine.connect() as conn:
        got = (await conn.execute(sa.text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), {"k": key})).scalar()
        await conn.commit()
        if not got:
            raise RefreshBusy("本项目本年度正在刷新，请等待完成后再试")
        try:
            yield
        finally:
            await conn.execute(sa.text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), {"k": key})
            await conn.commit()


# ── 步骤实现 ─────────────────────────────────────────────────────────────────


async def _load_user(db: Any, user_id: uuid.UUID):
    from app.models.core import User

    user = (await db.execute(sa.select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise RefreshRequestError("刷新任务发起人已不存在")
    return user


async def _chain_step(name: str, db: Any, project_id: uuid.UUID, year: int, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.services.chain_orchestrator import ChainOrchestrator

    return await getattr(ChainOrchestrator(), f"_step_{name}")(db, project_id, year)


async def _link_step(db: Any, project_id: uuid.UUID, year: int, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.services.formula_hub.table_linkage import run_linkage

    summary = await run_linkage(db, project_id, year, triggered_by=ctx["actor_id"])
    # 冲突/单科目失败会导致旧审定表仍在位；禁止同批推送把旧值传播到附注。
    summary = _mark_linkage_partial(summary)
    from app.services.formula_hub.linkage_e1 import run_e1_checklist_sources

    # E1 不做审定表行同步（不在关联注册表里），只把检查表派生值写进值来源库
    summary["e1_checklist_sources"] = await run_e1_checklist_sources(db, project_id, year,
                                                                     triggered_by=ctx["actor_id"])
    # F 循环（F2 / F3 …）同 E1：无审定表行同步，只记检查表派生值来源（循环清单见 f_cycle_registry）
    from app.services.formula_hub.linkage_fcycle import run_f_checklist_sources

    summary["f_checklist_sources"] = await run_f_checklist_sources(db, project_id, year,
                                                                   triggered_by=ctx["actor_id"])
    # H 循环（H2~H10）同 F 循环：无审定表行同步，只记前端已存审定标量与行清单重算值（循环清单见 h_cycle_registry）
    from app.services.formula_hub.linkage_hcycle import run_h_checklist_sources

    summary["h_checklist_sources"] = await run_h_checklist_sources(db, project_id, year,
                                                                   triggered_by=ctx["actor_id"])
    # G 循环（G2~G5/G8~G11）同 F 循环：无审定表行同步，只记前端已存审定结论键（循环清单见 g_cycle_registry）
    from app.services.formula_hub.linkage_gcyc import run_g_checklist_sources

    summary["g_checklist_sources"] = await run_g_checklist_sources(db, project_id, year,
                                                                   triggered_by=ctx["actor_id"])
    # I 循环（I1~I6）同 F 循环：无审定表行同步，只记检查表派生值来源（循环清单见 i_cycle_registry）
    from app.services.formula_hub.linkage_i import run_i_checklist_sources

    summary["i_checklist_sources"] = await run_i_checklist_sources(db, project_id, year,
                                                                   triggered_by=ctx["actor_id"])
    # J/K 循环（J1/J2/K1~K13）同 F 循环：无审定表行同步，只记检查表派生值来源（循环清单见 jk_cycle_registry）
    from app.services.formula_hub.linkage_jk import run_jk_checklist_sources

    summary["jk_checklist_sources"] = await run_jk_checklist_sources(db, project_id, year,
                                                                    triggered_by=ctx["actor_id"])
    # L 循环（L1~L8）同 F 循环：无审定表行同步，只记检查表派生值来源（循环清单见 l_cycle_registry）
    from app.services.formula_hub.linkage_l import run_l_checklist_sources

    summary["l_checklist_sources"] = await run_l_checklist_sources(db, project_id, year,
                                                                   triggered_by=ctx["actor_id"])
    # M/N 循环（M1~M10/N1~N5）同 F 循环：无审定表行同步，只记检查表派生值来源（循环清单见 mn_cycle_registry）
    from app.services.formula_hub.linkage_mn import run_mn_checklist_sources

    summary["mn_checklist_sources"] = await run_mn_checklist_sources(db, project_id, year,
                                                                     triggered_by=ctx["actor_id"])
    return _mark_linkage_partial(summary)


def _mark_linkage_partial(summary: dict[str, Any]) -> dict[str, Any]:
    """冲突/单科目失败会留下旧审定值，标记其下游同步为不安全。"""
    blocking = [
        result for result in summary.get("results", [])
        if result.get("status") in {"conflict", "failed"}
    ]
    if blocking:
        summary["blocking_wp_codes"] = sorted({str(item.get("wp_code") or "?") for item in blocking})
        summary["linkage_status"] = "partially_failed"
    return summary


async def _runtime_step(db: Any, project_id: uuid.UUID, year: int, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.services.draft_refresh_service import DraftRefreshService
    from app.services.event_bus import event_bus
    from app.services.formula_management.draft_refresh_orchestrator import DraftRefreshOrchestrator

    scopes = list(ctx.get("runtime_scopes") or [])
    if not scopes:
        return {"skipped": True, "reason": "未勾选公式运行时范围"}
    precheck = await DraftRefreshService().precheck(db, project_id=project_id, year=year)
    if not precheck.can_refresh:
        raise RefreshRequestError("四表库数据不完整，不能应用公式运行时")
    user = await _load_user(db, ctx["actor_id"])
    result, _application = await DraftRefreshOrchestrator(db).generate(
        project_id=project_id, year=year, operator=user, scopes=scopes,
        confirm_overwrite=bool(ctx.get("confirm_overwrite")), transaction_mode="all_or_nothing",
        idempotency_key=ctx.get("idempotency_key"),
    )
    data = result.to_dict() if hasattr(result, "to_dict") else {}
    if data.get("outcome") == "failed":
        await db.rollback()
        raise RefreshRequestError("公式运行时应用失败：" + "；".join(str(f) for f in data.get("failures", [])[:5]))
    await db.commit()
    for event in getattr(result, "post_commit_events", None) or []:
        try:
            await event_bus.publish_immediate(event)
        except Exception:  # noqa: BLE001 —— 已提交，事件失败只记日志
            logger.exception("公式运行时应用已提交，事件投递失败")
    return {k: data.get(k) for k in ("status", "outcome", "run_id", "applied_count", "recomputed_count",
                                     "draft_marked_count", "failed_count", "warnings") if k in data}


def _note_skip_category(status: str, message: str) -> str | None:
    """附注离屏结果归到和公式推送同一套跳过分层（口径只在 skip_classification 维护）。"""
    if status == "synced":
        return None
    if status == "failed":
        return "other"
    from app.services.formula_push.skip_classification import classify_skip_reason

    return classify_skip_reason(message)


def _note_refresh_summary(result: dict[str, Any]) -> dict[str, Any]:
    """离屏刷新回执只留计数，不把逐章节 outcomes 塞进任务结果。"""
    outcomes = result.get("outcomes") or []
    seen: set[str] = set()
    synced: set[str] = set()
    cats: dict[str, int] = {}
    for item in outcomes:
        if not isinstance(item, dict):
            continue
        section = str(item.get("section") or "")
        if section:
            seen.add(section)
        status = str(item.get("status") or "")
        if status == "synced" and section:
            synced.add(section)
            continue
        key = _note_skip_category(status, str(item.get("message") or ""))
        if key:
            cats[key] = cats.get(key, 0) + 1
    pending = result.get("pending") or []
    if pending:
        cats["config"] = cats.get("config", 0) + len(pending)
    summary: dict[str, Any] = {
        "elapsed_ms": result.get("elapsed_ms"),
        "provider_count": len(outcomes),
        "pending_count": len(pending),
        "section_count": len(seen),
        "synced_sections": len(synced),
        "skip_categories": {k: v for k, v in cats.items() if v},
    }
    return summary


async def _notes_step(db: Any, project_id: uuid.UUID, year: int, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.core.config import settings
    from app.services.note_headless_refresh_service import (
        HeadlessRefreshBusy, loopback_api_base, run_headless_refresh,
    )

    api_base = loopback_api_base(None, default_port=int(getattr(settings, "PORT", 9980)))
    # 批量刷新并发时多个项目的 refresh_notes 同时起子进程，撞上离屏刷新并发上限
    # （note_headless_refresh_service.MAX_CONCURRENT_RUNS）会直接拒 —— 改等待重试（上限 10 分钟），
    # 别让并发把步骤打失败。
    deadline = time.monotonic() + 600
    while True:
        try:
            result = await run_headless_refresh(
                project_id=project_id, year=year, user_id=ctx["actor_id"], section=None, api_base=api_base,
            )
            break
        except HeadlessRefreshBusy:
            if time.monotonic() >= deadline:
                raise
            await asyncio.sleep(2)
    if not result.get("ok"):
        raise RefreshRequestError(result.get("error") or "附注离屏刷新未全部成功")
    summary = _note_refresh_summary(result)
    if result.get("rebuilt") or result.get("rebuild_reused"):  # 产物过期时自动重建过（spec real-project-eval R5）
        summary.update({k: result[k] for k in ("rebuilt", "rebuild_ms", "rebuild_reused") if k in result})
        summary["notices"] = ["离屏执行器构建产物已过期，本次已自动重建"
                              + (f"（耗时 {round(result['rebuild_ms'] / 1000)} 秒）" if result.get("rebuild_ms") else "")]
    return summary


StepFn = Callable[[Any, uuid.UUID, int, dict[str, Any]], Awaitable[dict[str, Any]]]


async def _audited_digest(project_id: uuid.UUID, year: int, session_factory: Callable[[], Any]) -> str | None:
    """本项目试算表审定数摘要；读失败返回 None（按「可能变了」照常通知，宁可多标不漏标）。"""
    from app.services.consol_trial_stale_handler import audited_digest

    try:
        async with session_factory() as db:
            return await audited_digest(db, project_id, year)
    except Exception as exc:  # noqa: BLE001
        logger.warning("统一刷新读取审定数摘要失败 project=%s year=%s：%s", project_id, year, exc)
        return None


async def _notify_consol_parents(
    project_id: uuid.UUID, year: int, summary: Any, session_factory: Callable[[], Any],
    tb_before: str | None = None,
) -> Any:
    """试算表已重算并提交 ⇒ 上级合并项目标待更新（spec consol-standalone-linkage-gaps R1）。

    不发 ``TRIAL_BALANCE_UPDATED``：其公式推送订阅者会在后台再推一遍，与本任务的推送步骤争锁。
    ``tb_before`` 是重算前的审定数摘要：重算后摘要相同 ⇒ 审定数没变，不通知（合并只读审定数，
    原先每次刷新都把合并试算与正式报表整体标过期）。通知失败只写进摘要，不让重算步骤失败。
    """
    from app.services.consol_trial_stale_handler import notify_consol_parents_tb_changed

    out = dict(summary) if isinstance(summary, dict) else {}
    if tb_before is not None and await _audited_digest(project_id, year, session_factory) == tb_before:
        out["consol_parents_notified"] = 0
        out["consol_notify_skipped"] = "审定数未变化，未通知上级合并项目"
        return out
    try:
        parents = await notify_consol_parents_tb_changed(project_id, year, session_factory=session_factory)
        out["consol_parents_notified"] = len(parents)
    except Exception as exc:  # noqa: BLE001 —— 试算表已提交，通知失败不回退
        logger.warning("统一刷新通知上级合并项目失败 project=%s year=%s：%s", project_id, year, exc)
        out["consol_notify_error"] = f"{type(exc).__name__}：{str(exc)[:200]}"
    return out


async def _pl_carryforward_notice(
    project_id: uuid.UUID, year: int, summary: Any, session_factory: Callable[[], Any],
) -> Any:
    """试算表重算后检查损益调整是否已结转到未分配利润，待结转时把提示放进摘要 ``notices``（R7）。

    只读、不写试算表（审定数入试算表只走显式发布门）。计算失败只记日志，不让重算步骤失败。
    """
    from app.services.formula_hub.pl_carryforward import carryforward_notices

    out = dict(summary) if isinstance(summary, dict) else {}
    async with session_factory() as db:
        notices = await carryforward_notices(db, project_id, year)
    if notices:
        out["notices"] = list(out.get("notices") or []) + notices
    return out


async def _push_step(db: Any, project_id: uuid.UUID, year: int, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.services.chain_orchestrator import ChainOrchestrator

    # 链路后面会跑 refresh_notes：推送先覆盖再被底稿同步，抑制“推送覆盖底稿数据”的重复告警；
    # 单独只跑推送（没选 refresh_notes）时仍保留告警。
    return await ChainOrchestrator()._step_push_formulas(
        db, project_id, year,
        suppress_note_overwrite_warning="refresh_notes" in set(ctx.get("steps") or ()),
    )


def _step_fns() -> dict[str, StepFn]:
    def chain(name: str) -> StepFn:
        async def run(db, pid, year, ctx):
            return await _chain_step(name, db, pid, year, ctx)
        return run

    return {
        "recalc_tb": chain("recalc_tb"),
        "generate_workpapers": chain("generate_workpapers"),
        "generate_reports": chain("generate_reports"),
        "generate_notes": chain("generate_notes"),
        "link_workpapers": _link_step,
        "push_formulas": _push_step,
        "apply_runtime": _runtime_step,
        "refresh_notes": _notes_step,
    }


# ── 编排 ────────────────────────────────────────────────────────────────────

ProgressFn = Callable[[int, int, str, str], Awaitable[bool]]


def _consolidated_skip(step: str, project_id: uuid.UUID, year: int) -> dict[str, Any]:
    """合并项目跳过单体步骤的结果：原因写进 ``reason``（前端「说明」列直接显示）与 ``summary``。"""
    from app.services.project_report_scope import consol_refresh_all_endpoint, consolidated_refresh_hint

    reason = f"{CONSOLIDATED_SKIP_REASONS[step]}；{consolidated_refresh_hint(project_id, year)}"
    return {
        "status": "skipped", "reason": reason, "skip_code": CONSOLIDATED_SKIP_CODE, "duration_ms": 0,
        "summary": {"skipped": True, "reason": reason, "report_scope": "consolidated",
                    "consolidated_refresh_endpoint": consol_refresh_all_endpoint(project_id, year)},
    }


async def run_refresh(
    *,
    project_id: uuid.UUID,
    year: int,
    actor_id: uuid.UUID,
    steps: Sequence[str],
    runtime_scopes: Sequence[str] = (),
    confirm_overwrite: bool = False,
    idempotency_key: str | None = None,
    progress: ProgressFn | None = None,
    session_factory: Callable[[], Any] | None = None,
    step_fns: dict[str, StepFn] | None = None,
    report_scope: str | None = None,
) -> dict[str, Any]:
    """按顺序执行；返回 ``{status, steps: {step: {...}}, total_duration_ms}``。不抛步骤内异常。

    ``report_scope`` 由 executor 从项目读出后传入；合并项目跳过 :data:`CONSOLIDATED_SKIP_REASONS` 里的步骤，
    返回值另带 ``consolidated_notice``。不传 ⇒ 按单体执行（原行为）。
    """
    from app.services.project_report_scope import consolidated_refresh_hint, is_consolidated_scope

    if session_factory is None:
        from app.core.database import async_session as session_factory  # type: ignore[no-redef]
    fns = step_fns or _step_fns()
    ordered = resolve_steps(steps)
    consolidated = is_consolidated_scope(report_scope)
    ctx = {"actor_id": actor_id, "runtime_scopes": list(runtime_scopes), "confirm_overwrite": confirm_overwrite,
           "idempotency_key": idempotency_key, "steps": list(ordered)}
    results: dict[str, dict[str, Any]] = {s: {"status": "pending", "label": STEP_LABELS[s]} for s in ordered}
    failed: set[str] = set()
    started = time.monotonic()
    for index, step in enumerate(ordered):
        if progress is not None and not await progress(index, len(ordered), STEP_LABELS[step], step):
            results[step].update(status="cancelled", reason="任务租约已失效或已取消")
            break
        if consolidated and step in CONSOLIDATED_SKIP_REASONS:
            results[step].update(_consolidated_skip(step, project_id, year))
            continue
        if any(dep in failed for dep in DEPENDENCIES.get(step, ())):
            results[step].update(status="skipped", reason="依赖的步骤失败")
            failed.add(step)
            continue
        if step in {"push_formulas", "apply_runtime", "refresh_notes"}:
            linkage = results.get("link_workpapers", {})
            if linkage.get("status") in {"failed", "partially_failed"}:
                results[step].update(status="skipped", reason="底稿关联有冲突或失败，禁止传播旧值")
                failed.add(step)
                continue
        tb_before = await _audited_digest(project_id, year, session_factory) if step == "recalc_tb" else None
        step_started = time.monotonic()
        results[step].update(status="running", started_at=datetime.now(timezone.utc).isoformat())
        try:
            async with session_factory() as db:
                summary = await fns[step](db, project_id, year, ctx)
                if step == "link_workpapers" and isinstance(summary, dict):
                    summary = _mark_linkage_partial(summary)
                await db.commit()
            if step == "link_workpapers" and isinstance(summary, dict):
                from app.services.formula_hub.table_linkage import broadcast_linked

                broadcast_linked(project_id, year, summary.get("results"), source="formula_hub_refresh")
            # 只认步骤主动声明的「跳过」（``{"skipped": True}``）：公式推送的摘要里 ``skipped`` 是跳过的格数，
            # 原先按真值判，推送跑完也被标成「已跳过」（重药安徽实测 skipped=95 / written=12），重试还会把它当未完成重跑
            skipped = isinstance(summary, dict) and summary.get("skipped") is True
            business_partial = (step == "link_workpapers" and isinstance(summary, dict)
                                and summary.get("linkage_status") == "partially_failed")
            if step == "recalc_tb" and not skipped:
                summary = await _notify_consol_parents(project_id, year, summary, session_factory, tb_before)
                summary = await _pl_carryforward_notice(project_id, year, summary, session_factory)
            results[step].update(status="partially_failed" if business_partial else "skipped" if skipped else "completed",
                                 summary=summary, reason=summary.get("reason") if skipped else None)
            if business_partial:
                failed.add(step)
        except RefreshBusy:
            raise
        except Exception as exc:  # noqa: BLE001 —— 单步失败只记录并跳过依赖步
            from app.services.formula_push.engine import FormulaPushLockTimeout

            if isinstance(exc, FormulaPushLockTimeout):
                # 🔴 锁忙是「稍后可重试」而非本步失败：吞成 partially_failed 会让耐久任务
                # 报 succeeded、用户只看到一行推送失败，无从知道该重试（2026-12-12 实测）。
                # 冒泡成 RefreshBusy ⇒ executor 按可重试收口。
                logger.warning("统一刷新步骤遇公式推送锁忙 step=%s project=%s：%s", step, project_id, exc)
                raise RefreshBusy(str(exc)) from exc
            logger.exception("统一刷新步骤失败 step=%s project=%s year=%s", step, project_id, year)
            failed.add(step)
            results[step].update(status="failed", error=f"{type(exc).__name__}：{str(exc)[:500]}")
        results[step]["duration_ms"] = int((time.monotonic() - step_started) * 1000)
    statuses = [r["status"] for r in results.values()]
    if all(s in ("completed", "skipped") for s in statuses) and "failed" not in statuses:
        status = "completed"
    elif all(s in ("failed", "skipped", "cancelled", "pending") for s in statuses):
        status = "failed"
    else:
        status = "partially_failed"
    out = {"status": status, "steps": results, "order": ordered,
           "total_duration_ms": int((time.monotonic() - started) * 1000)}
    if consolidated:
        out.update(report_scope="consolidated", consolidated_notice=consolidated_refresh_hint(project_id, year))
    return out
