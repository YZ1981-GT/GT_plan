"""变更传播（R8，design §8）：有效定义变化 → 事务提交后每项目一次 ``FORMULA_CONFIG_CHANGED`` → 新 handler 失效 / 重算。

* 报表：变化行 ∪ 经 ROW / SUM_ROW 直接或间接引用它们的行 → 冻结年度的 ``financial_report.is_stale``；
  有审计年度且未归档时 ``recalculate_stale_rows``，随后发 ``REPORTS_UPDATED``。
* 底稿：用到该底稿编码的底稿标 ``prefill_stale``。
* 附注：对应章节 ``is_stale``。
* 合并附注：对应章节重新填数（``fill_note_sections``）。
* 推送规则：受影响底稿重新推送（``propagate_push``，触发来源「公式规则变更」）。
* 试算表明细 / 表间审核：事件本身即通知前端刷新（SSE），下次执行即用新定义。

事件 ``extra.row_code`` 置空，旧 handler 只做反向索引失效（不再按单行 BFS）。handler 失败不影响已提交的定义（R8.4）。

报表重算整体失败、表间审核重跑失败时：过期标记照常落库、记降级日志，再抛 :class:`PropagationIncomplete`
（spec formula-management-repair-closure R1.1）—— outbox 投递据此不标 published，交重放 worker 重试，耗尽后进死信，
传播状态接口可见。此前这两处返回 ``{"error": …}`` 不抛，投递照样标 published：失败既不重试也无人可见。
"""
from __future__ import annotations

import logging
import uuid
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Iterable

import sqlalchemy as sa

from app.services.formula_grammar import ROW_PATTERN, SUM_ROW_PATTERN

logger = logging.getLogger(__name__)
ORIGIN = "formula_settings"
_session_factory: Callable[[], Any] | None = None
# 保持处理器三参接口；耐久投递在当前异步上下文中带入事件主键，不能用发布批次号替代。
_delivery_event_id: ContextVar[str | None] = ContextVar("formula_delivery_event_id", default=None)


class PropagationIncomplete(RuntimeError):
    """传播没有做完（重算 / 重跑整体失败）：已提交的过期标记保留，本次投递判失败、交重放重试。"""

    def __init__(self, domain: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.domain = domain
        self.detail = dict(detail or {})


def set_session_factory(factory: Callable[[], Any] | None) -> None:
    """测试注入；生产用 ``app.core.database.async_session``。"""
    global _session_factory
    _session_factory = factory


def _factory():
    if _session_factory is not None:
        return _session_factory
    from app.core.database import async_session

    return async_session


async def publish_events(events: Iterable[dict[str, Any]], *, domain: str, source: str,
                         token: str | None = None) -> int:
    """路由 commit 之后调用：每个有效定义变化的项目发一次事件。返回发出的事件数。"""
    from app.models.audit_platform_schemas import EventPayload, EventType
    from app.services.event_bus import event_bus

    events = list(events)
    if domain == "report" or any(ev.get("domain") == "report" for ev in events):
        # 反向索引（「谁引用了该单元格」）按 report_config 全表构建：任何报表公式写入都要失效，
        # 不论是否有项目的有效定义变化（例如全部冲突、只改了全局行）。模板事件按每条事件的域判断。
        try:
            from app.services.formula_reverse_index import invalidate_reverse_index

            invalidate_reverse_index()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[formula_settings] 反向索引失效失败: %s", exc)
    sent = 0
    for ev in events:
        slots = [s for s in (ev.get("slot_keys") or []) if s]
        if not slots:
            continue
        d = ev.get("domain") or domain
        extra: dict[str, Any] = {"origin": ORIGIN, "domain": d, "slot_keys": slots, "source": source,
                                 "row_code": "", "publish_token": token or uuid.uuid4().hex}
        if d == "report":
            extra["row_codes"] = sorted({s.partition(":")[2] for s in slots})
        try:
            await event_bus.publish(EventPayload(event_type=EventType.FORMULA_CONFIG_CHANGED,
                                                 project_id=uuid.UUID(str(ev["project_id"])), extra=extra))
            sent += 1
        except Exception as exc:  # noqa: BLE001 —— 事件失败不影响已提交的定义
            logger.warning("[formula_settings] 变更事件发布失败 project=%s: %s", ev.get("project_id"), exc)
    return sent


def report_closure(configs: Iterable[Any], changed: set[str]) -> set[str]:
    """变化行 ∪ 经 ROW / SUM_ROW（按行次区间）直接或间接引用它们的行。"""
    refs = []
    for c in configs:
        rows: set[str] = set()
        ranges: list[tuple[str, str]] = []
        for text in (c.formula, c.aje_formula, c.rje_formula):
            if text:
                rows.update(ROW_PATTERN.findall(text))
                ranges.extend(SUM_ROW_PATTERN.findall(text))
        refs.append((c.row_code, rows, ranges))
    closure = set(changed)
    grew = True
    while grew:
        grew = False
        for code, rows, ranges in refs:
            if code in closure:
                continue
            if rows & closure or any(a <= x <= b for a, b in ranges for x in closure):
                closure.add(code)
                grew = True
    return closure


async def _is_frozen(db, project_id: uuid.UUID) -> bool | None:
    from app.models.base import ProjectStatus
    from app.models.core import Project

    status = (await db.execute(sa.select(Project.status).where(
        Project.id == project_id, Project.is_deleted == sa.false()))).scalar_one_or_none()
    if status is None:
        return None
    return status == ProjectStatus.archived


async def _is_consolidated(db, project_id: uuid.UUID) -> bool:
    """项目的 report_scope 是否为 ``consolidated``（不存在 / 已删除 / 非合并均返 False）。"""
    from app.models.core import Project

    rs = (await db.execute(sa.select(Project.report_scope).where(
        Project.id == project_id, Project.is_deleted == sa.false()))).scalar_one_or_none()
    return rs == "consolidated"


async def _matches_project_year(db, project_id: uuid.UUID, year: int | None,
                                *, lock: bool = False) -> bool:
    """实际项目级写入传 lock=True；跨会话调用前的预检不持锁。"""
    from app.services.formula_settings.project_year_guard import matches_project_year

    return await matches_project_year(db, project_id, year, lock=lock)


async def mark_in_year(db, domain: str, project_id: uuid.UUID, year: int | None,
                       slot_keys: list[str]) -> dict[str, Any]:
    """入队同事务标过期；年度行显式限定 year，项目级底稿先核对年度。只 flush。"""
    if year is None:
        return {"domain": domain, "marked": 0, "skipped": "no_year"}
    if await _is_frozen(db, project_id) is not False:
        return {"domain": domain, "marked": 0, "skipped": "frozen_or_missing"}
    if domain == "report":
        from app.models.report_models import FinancialReport
        from app.services.formula_settings.effective_report import load_effective_report_configs
        from app.services.report_config_service import ReportConfigService

        standard = await ReportConfigService.resolve_applicable_standard(db, project_id)
        configs = await load_effective_report_configs(db, standard=standard, project_id=project_id)
        closure = report_closure(configs, {s.partition(":")[2] for s in slot_keys if ":" in s})
        result = await db.execute(sa.update(FinancialReport).where(
            FinancialReport.project_id == project_id, FinancialReport.year == year,
            FinancialReport.row_code.in_(sorted(closure)), FinancialReport.is_deleted == sa.false(),
        ).values(is_stale=True).execution_options(synchronize_session=False))
        return {"domain": domain, "marked": int(result.rowcount or 0), "closure": sorted(closure)}
    if domain == "wp":
        from app.services.formula_settings.stale_marks import mark_wp_stale

        if not await _matches_project_year(db, project_id, year, lock=True):
            return {"domain": domain, "marked": 0, "skipped": "year_mismatch"}
        return {"domain": domain, "marked": await mark_wp_stale(db, project_id, slot_keys)}
    sections = sorted({s.split("|", 1)[0] for s in slot_keys if s})
    if domain == "note":
        from app.services.stale_state import StaleSource, mark_note_stale

        n = await mark_note_stale(db, project_id, source=StaleSource.FORMULA_SETTINGS,
                                 sections=sections, year=year)
        return {"domain": domain, "marked": n}
    if domain == "consol_note":
        from app.services.consol_note_stale_state import ConsolNoteStaleSource, stale_values
        from app.models.consol_note_data_models import ConsolNoteData

        result = await db.execute(sa.update(ConsolNoteData).where(
            ConsolNoteData.project_id == project_id, ConsolNoteData.year == year,
            ConsolNoteData.section_id.in_(sections),
        ).values(**stale_values(ConsolNoteStaleSource.FORMULA_SETTINGS)).execution_options(synchronize_session=False))
        return {"domain": domain, "marked": int(result.rowcount or 0)}
    return {"domain": domain, "marked": 0, "reason": "no_stale_mark_for_domain"}


async def propagate_report(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    from app.models.report_models import FinancialReport
    from app.services.formula_settings.effective_report import load_effective_report_configs
    from app.services.report_config_service import ReportConfigService
    from app.services.report_engine import ReportEngine

    if year is None:
        return {"skipped": "no_year"}
    changed = {s.partition(":")[2] for s in slot_keys if ":" in s}
    async with _factory()() as db:
        frozen = await _is_frozen(db, project_id)
        if frozen is None or frozen:
            return {"skipped": "frozen" if frozen else "missing"}
        standard = await ReportConfigService.resolve_applicable_standard(db, project_id)
        configs = await load_effective_report_configs(db, standard=standard, project_id=project_id)
        closure = report_closure(configs, changed)
        marked = (await db.execute(sa.update(FinancialReport).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.row_code.in_(sorted(closure)),
            FinancialReport.is_deleted == sa.false(),
        ).values(is_stale=True).execution_options(synchronize_session=False))).rowcount or 0
        # 过期标记先单独落库：重算整体失败（抛异常）时不随重算一起回滚，保留可见的过期（R8.2）
        await db.commit()
        recalculated: dict[str, Any] | None = None
        if marked and await _is_consolidated(db, project_id):
            # 合并项目的报表由合并模块生成：单体重算按本项目试算表取数会把合并报表写成 0（ReportEngine 也会拒绝），
            # 只留过期标记，等合并全量刷新重生成时清掉
            return {"closure": sorted(closure), "marked": int(marked), "recalculated": None,
                    "recalc_skipped": "合并项目的报表由合并模块生成，过期行等合并全量刷新重算"}
        if year is not None and marked:
            try:
                recalculated = await ReportEngine(db).recalculate_stale_rows(project_id, year,
                                                                              applicable_standard=standard)
                await db.commit()
            except Exception as exc:  # noqa: BLE001 —— 定义已提交（R8.4），过期标记已落库，记可见降级后判本次未完成
                await db.rollback()
                logger.exception("[formula_settings] 报表重算失败 project=%s year=%s", project_id, year)
                _degraded("report_recalc", project_id, str(exc), {"year": year, "rows": sorted(closure)[:50]})
                raise PropagationIncomplete(
                    "report", f"报表重算失败（过期标记已保留，将自动重试）：{str(exc)[:300]}",
                    {"closure": sorted(closure), "marked": int(marked), "year": year}) from exc
    if recalculated and recalculated.get("failed_rows"):
        # 单行失败：这些行保留原金额与过期标记（recalculate_stale_rows 只清成功行），另记降级日志可查
        _degraded("report_recalc_rows", project_id, f"{recalculated.get('failed_count')} 行重算失败",
                  {"year": year, "failed_rows": recalculated["failed_rows"][:50]})
    if year is not None and marked:
        from app.models.audit_platform_schemas import EventPayload, EventType
        from app.services.event_bus import event_bus

        await event_bus.publish(EventPayload(event_type=EventType.REPORTS_UPDATED, project_id=project_id,
                                             year=year, extra={"source": ORIGIN, "row_codes": sorted(closure)}))
    return {"closure": sorted(closure), "marked": int(marked), "recalculated": recalculated}


async def propagate_wp(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    from app.models.workpaper_models import WorkingPaper, WpIndex

    codes = sorted({s.split("|", 1)[0] for s in slot_keys if s})
    async with _factory()() as db:
        if await _is_frozen(db, project_id) is not False:
            return {"skipped": True}
        if not await _matches_project_year(db, project_id, year, lock=True):
            return {"skipped": "no_year" if year is None else "year_mismatch"}
        idx = sa.select(WpIndex.id).where(
            WpIndex.project_id == project_id, WpIndex.wp_code.in_(codes),
            WpIndex.is_deleted == sa.false())
        n = (await db.execute(sa.update(WorkingPaper).where(
            WorkingPaper.project_id == project_id, WorkingPaper.wp_index_id.in_(idx),
            WorkingPaper.is_deleted == sa.false(),
        ).values(prefill_stale=True).execution_options(synchronize_session=False))).rowcount or 0
        await db.commit()
    return {"wp_codes": codes, "marked": int(n)}


async def propagate_note(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    """先物化有效公式，再经 stale_state 标记附注过期。"""
    from app.services.formula_settings.note_settings import materialize
    from app.services.stale_state import StaleSource, mark_note_stale

    sections = sorted({s.split("|", 1)[0] for s in slot_keys if s})
    if year is None:
        return {"skipped": "no_year", "sections": sections}
    async with _factory()() as db:
        if await _is_frozen(db, project_id) is not False:
            return {"skipped": True}
        materialized = await materialize(db, project_id, sections, year=year)
        n = await mark_note_stale(
            db,
            project_id,
            source=StaleSource.FORMULA_SETTINGS,
            sections=sections,
            year=year,
        )
        await db.commit()
    return {"sections": sections, "materialized": materialized, "marked": int(n)}


async def propagate_consol_note(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    """合并附注公式变化进入统一持久 operation，不再旁路只刷新附注。"""
    from app.services.consol_operation_service import request_operation
    from app.services.consol_push_service import TRIGGER_FORMULA
    from app.core.worker_wakeup import wake_worker

    sections = sorted({s.split("|", 1)[0] for s in slot_keys if s})
    if year is None:
        return {"skipped": "no_year", "sections": sections}
    async with _factory()() as db:
        if not await _is_consolidated(db, project_id):
            return {"skipped": "not_consolidated", "sections": sections}
        if await _is_frozen(db, project_id) is not False:
            return {"skipped": True, "sections": sections}
        requested = await request_operation(
            db,
            project_id=project_id,
            year=year,
            operation_type="push",
            idempotency_key=f"formula:{_delivery_event_id.get() or uuid.uuid4().hex}",
            trigger_source=TRIGGER_FORMULA,
            requested_actions=("notes",),
        )
        await db.commit()
    wake_worker("consol_operation_worker")
    return {
        "sections": sections,
        "operation_id": str(requested.operation.id),
        "status": requested.operation.status,
        "disposition": requested.disposition,
    }


async def propagate_cross_check(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    """表间审核规则变更 → 重新执行全部勾稽（内置 7 条 + 用户规则）并落库结果。

    ``execute_report_cross_checks`` 内部已集成 ``run_user_rules``（R10.2），
    严格执行并完整落库 ``cross_check_results``，技术异常或短写回滚并交耐久重试。
    正常缺数、比较不平仍返回业务失败回执，不冒充技术异常。
    此处提供独立会话、保存点与冻结检查；无审计年度则跳过。
    """
    if year is None:
        return {"skipped": "no_year", "slot_keys": slot_keys}
    async with _factory()() as db:
        frozen = await _is_frozen(db, project_id)
        if frozen is None or frozen:
            return {"skipped": "frozen" if frozen else "missing"}
        try:
            from app.services.formula_management.logic_check import execute_report_cross_checks

            async with db.begin_nested():
                result = await execute_report_cross_checks(
                    db, project_id=project_id, year=year, persist=True, strict=True,
                )
            await db.commit()
            return {
                "slot_keys": slot_keys,
                "executed": len(result.outcomes),
                "passed": sum(1 for o in result.outcomes if o.passed),
                "failed": sum(1 for o in result.outcomes if not o.passed),
                "issues": len(result.issues),
            }
        except Exception as exc:  # noqa: BLE001 —— R8.4：不回滚已提交定义；记降级后判本次未完成（交重放）
            await db.rollback()
            logger.warning("[formula_settings] 表间审核重算失败 project=%s year=%s: %s",
                           project_id, year, exc)
            _degraded("cross_check_rerun", project_id, str(exc),
                      {"year": year, "slot_keys": slot_keys[:50]})
            raise PropagationIncomplete(
                "cross_check", f"表间审核重跑失败（将自动重试）：{str(exc)[:300]}",
                {"year": year, "slot_keys": slot_keys[:50]}) from exc


async def propagate_tb_detail(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    """试算表科目明细公式变更 → 当前无消费方，不做任何写入（ADR-FHIC-22 止血）。

    tb_detail 域目前没有有效定义的读取入口（``consumers.READER_ENTRIES["tb_detail"]``
    为空元组），保存 tb_detail 不应改写任何 ``working_paper.prefill_stale``。
    当 tb_detail 有了真正的消费方后，在 ``consumers.READER_ENTRIES`` 注册并在此
    函数里实现对应的过期标记。
    """
    return {"slot_keys": slot_keys, "skipped": "no_consumer"}


async def propagate_push(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    """推送规则有效定义变化 → 对受影响底稿重新推送（spec formula-governance-coverage-closure R2.7）。

    规则编号以底稿主编码开头（``E1.tb_amount.ending``）。合并项目由 consol_push 负责、无审计年度无处可推，均跳过。
    运行记录的触发来源 = ``FORMULA_CONFIG_CHANGED``（选规则按「手动」口径：每条规则都含手动触发）。
    """
    from app.models.core import Project
    from app.services.formula_push.engine import FORMULA_CONFIG_CHANGED, PushActionError, run_and_commit
    from app.services.formula_settings.push_settings import rule_by_id

    codes = sorted({r.wp_code for r in map(rule_by_id, slot_keys) if r is not None})
    if not codes:
        return {"skipped": "no_rule", "wp_codes": []}
    if year is None:
        return {"skipped": "no_year", "wp_codes": codes}
    async with _factory()() as db:
        frozen = await _is_frozen(db, project_id)
        if frozen is None or frozen:
            return {"skipped": "frozen" if frozen else "missing", "wp_codes": codes}
        scope = (await db.execute(sa.select(Project.report_scope).where(Project.id == project_id))).scalar_one_or_none()
        if (scope or "").strip().lower() == "consolidated":
            return {"skipped": "consolidated", "wp_codes": codes}  # 合并项目由 consol_push 负责（与推送事件同口径）
        try:
            result = await run_and_commit(db, project_id=project_id, year=year, trigger=FORMULA_CONFIG_CHANGED,
                                          codes=codes)
        except PushActionError as exc:  # 业务上不可推（如年度不符），与推送事件同口径：不算故障
            return {"skipped": "not_pushable", "reason": str(exc), "wp_codes": codes}
    return {
        "wp_codes": codes, "run_id": str(result.run_id) if result.run_id else None,
        "status": result.status, "written": result.written_count, "skipped": result.skipped_count,
        "warnings": list(result.warnings), "workpapers": list(result.workpapers),
        "blocked_writes": list(result.blocked_writes),
    }


async def _notify_only(project_id: uuid.UUID, year: int | None, slot_keys: list[str]) -> dict[str, Any]:
    return {"notified": len(slot_keys)}


HANDLERS: dict[str, Callable[[uuid.UUID, int | None, list[str]], Awaitable[dict[str, Any]]]] = {
    "report": propagate_report,
    "wp": propagate_wp,
    "note": propagate_note,
    "consol_note": propagate_consol_note,
    "tb_detail": propagate_tb_detail,
    "cross_check": propagate_cross_check,
    "push": propagate_push,
}


async def on_formula_config_changed(payload: Any) -> None:
    extra = getattr(payload, "extra", None) or {}
    if extra.get("origin") != ORIGIN:
        return  # 旧发布方的事件由旧 handler 处理
    domain, project_id = extra.get("domain"), getattr(payload, "project_id", None)
    slots = list(extra.get("slot_keys") or [])
    handler = HANDLERS.get(domain or "")
    if handler is None or project_id is None or not slots:
        return
    try:
        await handler(project_id, getattr(payload, "year", None), slots)
    except PropagationIncomplete as exc:  # 处理器内已记降级日志，这里不重复记
        logger.warning("[formula_settings] 传播未完成 domain=%s project=%s: %s", domain, project_id, exc)
    except Exception as exc:  # noqa: BLE001 —— R8.4：不回滚已提交定义，记可见降级
        logger.exception("[formula_settings] 传播失败 domain=%s project=%s", domain, project_id)
        _degraded(domain or "", project_id, str(exc), {"slot_keys": slots[:50], "year": getattr(payload, "year", None)})


def _degraded(kind: str, project_id: Any, error: str, context: dict[str, Any]) -> None:
    """记一条可查的降级日志（``stale_degraded_logger``）；日志本身失败不再外抛。"""
    try:
        from app.services.stale_degraded_logger import log_stale_degraded

        log_stale_degraded(source=f"formula_settings:{kind}", target=f"project={project_id}", error=error,
                           context=context)
    except Exception:  # noqa: BLE001
        logger.warning("[formula_settings] 降级日志写入失败 kind=%s project=%s", kind, project_id)


_REGISTERED: set[int] = set()


def register_formula_settings_handlers(event_bus: Any) -> None:
    """startup_registry 的 register_phase_handlers 启动任务调用；同一总线只注册一次。"""
    from app.models.audit_platform_schemas import EventType

    if id(event_bus) in _REGISTERED:
        return
    event_bus.subscribe(EventType.FORMULA_CONFIG_CHANGED, on_formula_config_changed)
    _REGISTERED.add(id(event_bus))
    logger.info("Registered formula_settings propagation handler for FORMULA_CONFIG_CHANGED")
    # 同一启动步骤：自定义公式预设（数据库）进程内缓存 —— 启动即加载、之后定期对齐（R14.3）
    try:
        from app.services.formula_settings.custom_presets import start_refresher

        start_refresher()
    except Exception as exc:  # noqa: BLE001 —— 缓存起不来不影响启动，预设库按旧文件 + 基线
        logger.warning("自定义公式预设缓存未启动：%s", exc)
