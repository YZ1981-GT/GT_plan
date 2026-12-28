"""公式推送引擎：读当前值 → 三态判定 → 写底稿（CAS）→ 写附注 → 目标状态 / 运行记录。

spec: chain-closure-phase2-formula-push-engine · design §五~§九 · 任务 10

一次运行 = 一个 (项目, 年度, 触发来源)：

1. 规则按触发来源过滤 → 按 wp_code 取 binding → 定位底稿（复核通过 / 已归档跳过）。
2. 读条目快照（remark + updated_at 版本）得叠加层 overlay。
3. 源值阶段 → 派生阶段：逐目标三态判定，决定写入的值落到叠加层；后续规则读叠加层，
   所以「行 → 明细合计 → 审定合计 → 语义槽 → 附注」在同一次运行里逐级生效。
4. 叠加层与快照逐条目比较，CAS 写回（adapter ``@raw`` 原文模式）。任一条目并发修改 ⇒
   整张底稿回滚到保存点、记「并发修改」、附注本次不推 —— 派生值与附注都依赖本底稿已落库
   的值，只写一部分会自相矛盾。
5. 附注阶段：按附注模板类型选章节，F2 / F3 主表逐单元格三态判定，合计按附注实际行重算。
6. 目标状态 upsert（跳过项 / 冲突项不写）+ 运行记录。

在调用方事务内执行、只 flush 不 commit；:func:`run_and_commit` 是路由与事件 handler 共用的提交包装
（成功 commit 后广播 SSE ``formula.pushed``；失败回滚并另记一条 failed 运行记录）。
引擎写入**不发布** ``WORKPAPER_SAVED``（防回环）。
"""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import uuid
import weakref
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.exc as sqlalchemy_exc
from sqlalchemy.orm.attributes import flag_modified

from app.models.formula_push_models import FormulaPushRun, FormulaPushState
from app.services.formula_warnings import collect as collect_formula_warnings, messages as formula_warning_messages
from app.services.formula_push import note_locks, note_row_insert, note_total_push, note_writer
from app.services.formula_push.js_compat import read_number
from app.services.formula_push.bindings import get_binding, registry_token, supported_wp_codes
from app.services.formula_push.persistence import (
    execute_and_commit as _execute_and_commit,
    load_states as _load_states,
    rule_inputs as _rule_inputs,
    save_states as _save_states,
)
from app.services.formula_push.policy import Decision, decide, values_equal
from app.services.formula_push.results import (
    CONFLICT, FALLBACK_TO_TOTAL, SKIPPED, PushItem, RunResult, _enum_value, record_entry_checks,
)
from app.services.formula_push.rules import (
    TRIGGERS,
    BindingSpec,
    PushRule,
    load_rules,
    note_addr_id, note_cell_addr,
    rules_for,
)
from app.services.formula_runtime.adapters.workpaper import (
    RAW_CELL,
    VersionConflict,
    WorkpaperMutationAdapter,
    _version_from_timestamp,
)
from app.services.formula_runtime.contracts import CanonicalFormulaTarget, FormulaMutation

logger = logging.getLogger(__name__)

MANUAL = "manual"
#: 推送规则有效定义变化后的重推（公式治理内核传播；选规则按「手动」口径，记录保留本值）
FORMULA_CONFIG_CHANGED = "FORMULA_CONFIG_CHANGED"
RUN_TRIGGERS = (*TRIGGERS, FORMULA_CONFIG_CHANGED)
#: 冻结底稿状态（复核通过 / 已归档 / 逐级中间态）
FROZEN_WP_STATUSES: Mapping[str, str] = {
    "review_passed": "复核通过", "archived": "已归档",
    "review_level1_passed": "一级复核通过", "review_level2_passed": "二级复核通过",
}
FROZEN_NOTE_STATUSES: frozenset[str] = frozenset({"confirmed"})
#: 期间 / 分列字段的中文名与附注写入都在 note_total_push（engine 超行数门，ADR-9 抽出）；这里重新导出兼容既有引用
PERIOD_LABELS: Mapping[str, str] = note_total_push.PERIOD_LABELS
SPLIT_FIELD_LABELS: Mapping[str, str] = note_total_push.SPLIT_FIELD_LABELS


@dataclass
class _StateWrite:
    """待落库的目标状态。"""

    addr_id: str
    rule_id: str
    domain: str
    wp_id: UUID | None
    note_section: str | None
    formula_value: Any
    current_after: Any
    state: str
    record_pushed: bool
    forced: bool
    definition_identity: Any | None = None
    inputs: list[Any] = field(default_factory=list)
    calculation_applied: bool = False
    calculation_status: str = "succeeded"


class PushActionError(ValueError):
    """用户操作不合法（采用 / 锁定的目标不存在、策略不允许等；路由转 400）。"""


class FormulaPushLockTimeout(RuntimeError):
    """拿不到本项目公式推送咨询锁（等待超过 ``ADVISORY_LOCK_TIMEOUT_MS``）。

    🔴 与「任务跑太久」区分开：这是**可重试**的忙，不是失败。耐久任务侧应把它当
    ``retryable`` 处理，而不是让 worker 白等满一整个租约周期（300s）后被
    ``_settle_exhausted`` 判成「租约过期且重试次数已耗尽」（2026-12-12 实测缺陷）。
    """


#: 咨询锁等待上限（毫秒）。取 120s：远小于 platform_jobs 的 LEASE_SECONDS=300，
#: 保证「锁忙」在租约到期前就抛出可识别错误；又足够容纳一次正常的长推送。
ADVISORY_LOCK_TIMEOUT_MS = int(os.getenv("GT_FORMULA_PUSH_LOCK_TIMEOUT_MS", "120000"))


# ── 规则 / 并发 / 年度 ────────────────────────────────────────────────────────

_SPECS_CACHE: list[Any] = []  # [registry_token(), specs]


def _binding_specs() -> dict[str, BindingSpec]:
    """构建规则校验所需的注册 binding 元信息快照（按注册表内容缓存，注册 / 撤销 binding 后重建）。

    三项元信息都是 binding 的常量。不缓存时每读一次规则清单都要把约 80 个 binding 各实例化、
    逐个方法校验签名一遍，而推送和每一节底稿披露同步都要读规则清单（2026-12-26 py-spy：
    离屏附注刷新 4 家并行时占后端 CPU 约 8%）。
    """
    token = registry_token()
    if _SPECS_CACHE and _SPECS_CACHE[0] == token:
        return dict(_SPECS_CACHE[1])
    specs: dict[str, BindingSpec] = {}
    for code in supported_wp_codes():
        binding = get_binding(code)
        specs[code] = BindingSpec(
            four_table_slots=frozenset(binding.four_table_slots),
            derivations=frozenset(binding.derivations),
            tb_columns=frozenset(binding.tb_columns),
        )
    _SPECS_CACHE[:] = [token, specs]
    return dict(specs)


def known_derivations() -> frozenset[str]:
    """兼容旧调用方：返回注册 binding 的派生名并集。"""
    names: set[str] = set()
    for spec in _binding_specs().values():
        names |= set(spec.derivations)
    return frozenset(names)


def load_push_rules() -> tuple[PushRule, ...]:
    """规则清单按每个 binding 自己的槽名、派生名和试算表列校验。"""
    return load_rules(binding_specs=_binding_specs())


_PROCESS_LOCKS: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


def _process_lock(project_id: UUID, year: int) -> asyncio.Lock:
    """同进程按 (项目, 年度) 串行。"""
    key = (id(asyncio.get_running_loop()), str(project_id), int(year))
    lock = _PROCESS_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _PROCESS_LOCKS[key] = lock
    return lock


def _dialect(db) -> str:
    return db.get_bind().dialect.name


async def _advisory_lock(db, project_id: UUID, year: int) -> None:
    """跨进程串行：PG 咨询锁；SQLite 跳过。

    🔴 ``pg_advisory_xact_lock`` 是**阻塞式**的，无上限等待会让调用方白跑满一整个
    platform_jobs 租约周期（LEASE_SECONDS=300）才被 ``_settle_exhausted`` 判死——
    2026-12-12 实测：统一刷新 job 2e490fac 卡在 push_formulas 整 300.17s 后
    以「worker 租约过期且重试次数已耗尽」失败，原样重试 8s 就成功（前一次 push
    的事务尚未释放锁）。故这里必须自带等待上限：
      - ``lock_timeout``：PG 侧等待上限（``ADVISORY_LOCK_TIMEOUT_MS``，默认 120s），
        超时报 55P03 ⇒ 抛 ``FormulaPushLockTimeout``，调用方可按「稍后重试」处理，
        而不是把任务拖到租约超时。
    """
    if _dialect(db) != "postgresql":
        return
    await db.execute(
        sa.text("SELECT set_config('lock_timeout', :timeout_ms, true)"),
        {"timeout_ms": str(int(ADVISORY_LOCK_TIMEOUT_MS))},
    )
    try:
        await db.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"formula_push:{project_id}:{year}"},
        )
    except sqlalchemy_exc.DBAPIError as exc:
        orig = getattr(exc, "orig", None)
        if getattr(orig, "sqlstate", None) == "55P03" or "lock timeout" in str(exc).lower():
            raise FormulaPushLockTimeout(
                f"公式推送锁忙（等待超过 {ADVISORY_LOCK_TIMEOUT_MS}ms）："
                "另有推送/刷新正在写本项目，请稍后重试"
            ) from exc
        raise
    finally:
        # 还原为会话默认（true = 只作用当前事务，事务结束即失效；此处显式复位以便复用连接）
        try:
            await db.execute(sa.text("SELECT set_config('lock_timeout', '0', true)"))
        except Exception:  # noqa: BLE001 - 复位失败不影响主流程
            pass


async def _project_audit_year(db, project_id: UUID) -> tuple[bool, int | None]:
    """(项目存在且未删除, 审计年度)。"""
    from app.models.core import Project
    from app.services.project_audit_year import resolve_project_audit_year

    project = await db.get(Project, project_id)
    if project is None or getattr(project, "is_deleted", False):
        return False, None
    return True, resolve_project_audit_year(project)


# ── 读 ────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Paper:
    id: UUID
    status: str | None
    paper_code: str | None = None


def frozen_reason(status: Any) -> str | None:
    label = FROZEN_WP_STATUSES.get(str(_enum_value(status) or ""))
    return f"底稿已{label}，公式推送不改写（重新打开编辑后下次推送纳入）" if label else None


async def _find_workpapers_for_codes(
    db,
    project_id: UUID,
    wp_codes: Iterable[str],
) -> dict[str, list[_Paper]]:
    """一次查询定位全部目标编码；每个项目/编码仍强制至多一张底稿。"""
    codes = list(dict.fromkeys(str(code) for code in wp_codes if str(code)))
    if not codes:
        return {}
    stmt = sa.text(
        "SELECT wp.id, wp.status, wi.wp_code FROM working_paper wp "
        "JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "WHERE wp.project_id = :pid AND wi.project_id = :pid "
        "AND wi.wp_code IN :codes "
        "AND wp.is_deleted = false AND wi.is_deleted = false "
        "ORDER BY wi.wp_code, wp.id"
    ).bindparams(sa.bindparam("codes", expanding=True))
    rows = (await db.execute(
        stmt,
        {"pid": str(project_id), "codes": codes},
    )).all()
    grouped: dict[str, list[_Paper]] = {code: [] for code in codes}
    for row in rows:
        code = str(row[2])
        grouped.setdefault(code, []).append(
            _Paper(
                id=UUID(str(row[0])),
                status=_enum_value(row[1]),
                paper_code=code,
            )
        )
    for code, papers in grouped.items():
        if len(papers) > 1:
            raise RuntimeError(
                f"项目 {project_id} 有 {len(papers)} 张 {code} 底稿，"
                "违反唯一约束，公式推送中止"
            )
    return grouped


async def _find_workpapers(db, project_id: UUID, wp_code: str) -> list[_Paper]:
    """兼容单编码调用；运行计划使用批量定位。"""
    return (await _find_workpapers_for_codes(db, project_id, [wp_code])).get(
        wp_code,
        [],
    )


async def _read_entries(
    db, wp_id: UUID, wp_code: str, storage_field: str = "remark",
) -> dict[str, tuple[Any, str]]:
    """条目快照 ``item_id → (column_value, CAS 版本)``。

    ``storage_field`` 选择从 ``remark`` 或 ``conclusion`` 列读取。
    """
    if storage_field == "conclusion":
        sql = (
            "SELECT item_id, conclusion, updated_at FROM checklist_responses "
            "WHERE wp_id = :wp_id AND item_id LIKE :prefix"
        )
    else:
        sql = (
            "SELECT item_id, remark, updated_at FROM checklist_responses "
            "WHERE wp_id = :wp_id AND item_id LIKE :prefix"
        )
    rows = (await db.execute(
        sa.text(sql),
        {"wp_id": str(wp_id), "prefix": f"{wp_code}-%"},
    )).all()
    return {r[0]: (r[1], _version_from_timestamp(r[2])) for r in rows}


@dataclass
class _Ctx:
    """一次运行的共享状态。"""

    db: Any
    project_id: UUID
    year: int
    triggered_by: UUID | None
    force: frozenset[str]
    now: datetime
    states: dict[str, FormulaPushState]
    result: RunResult
    ruleset_hash: str | None = None
    state_writes: list[_StateWrite] = field(default_factory=list)
    suppress_note_overwrite_warning: bool = False

    def skip(self, rule_id: str, stage: str, domain: str, addr_id: str | None, reason: str) -> None:
        self.result.items.append(PushItem(rule_id, stage, domain, addr_id, SKIPPED, reason=reason))

    def decide(
        self, policy: str, *, addr_id: str, formula_value: Any, current_value: Any,
    ) -> Decision:
        """底稿目标三态判定；「采用公式值」（force）直接写入并转 auto。"""
        if addr_id in self.force and policy == "editable":
            if values_equal(current_value, formula_value):
                return Decision("unchanged", "auto", differs=False, record_pushed=True)
            return Decision("write", "auto", differs=True, record_pushed=True)
        row = self.states.get(addr_id)
        return decide(
            policy,
            formula_value=formula_value,
            current_value=current_value,
            last_pushed_value=row.last_pushed_value if row is not None else None,
            prior_state=row.state if row is not None else None,
        )


# ── 运行 ──────────────────────────────────────────────────────────────────────


async def run(
    db,
    *,
    project_id: UUID,
    year: int,
    trigger: str,
    triggered_by: UUID | None = None,
    wp_id: UUID | None = None,
    codes: Iterable[str] | None = None,
    dry_run: bool = False,
    force_addr_ids: Iterable[str] = (),
    note_stage: bool = True,
    suppress_note_overwrite_warning: bool = False,
) -> RunResult:
    """执行一次推送（调用方事务内，只 flush 不 commit）。``note_stage=False`` 只推底稿规则、不推附注（附注刷新的准备阶段）。"""
    if trigger not in RUN_TRIGGERS:
        raise ValueError(f"未知触发来源 {trigger!r}（可选 {RUN_TRIGGERS}）")
    force = frozenset(str(a) for a in force_addr_ids)
    selected_codes = frozenset(str(code).strip() for code in codes or () if str(code).strip()) if codes is not None else None
    async with _process_lock(project_id, year):
        await _advisory_lock(db, project_id, year)
        if not dry_run:
            return await _execute(
                db, project_id=project_id, year=year, trigger=trigger,
                triggered_by=triggered_by, wp_id=wp_id, codes=selected_codes, force=force, note_stage=note_stage,
                suppress_note_overwrite_warning=suppress_note_overwrite_warning,
            )
        savepoint = await db.begin_nested()
        try:
            result = await _execute(
                db, project_id=project_id, year=year, trigger=trigger,
                triggered_by=triggered_by, wp_id=wp_id, codes=selected_codes, force=force, note_stage=note_stage,
                suppress_note_overwrite_warning=suppress_note_overwrite_warning,
            )
        finally:
            await savepoint.rollback()
        result.dry_run = True
        result.run_id = None
        return result


async def _execute(
    db, *, project_id: UUID, year: int, trigger: str, triggered_by: UUID | None,
    wp_id: UUID | None, codes: frozenset[str] | None, force: frozenset[str], note_stage: bool = True,
    suppress_note_overwrite_warning: bool = False,
) -> RunResult:
    result = RunResult(project_id=project_id, year=year, trigger=trigger, forced=sorted(force))
    exists, audit_year = await _project_audit_year(db, project_id)
    if not exists:
        raise PushActionError("项目不存在或已删除")
    if audit_year != year:
        # 底稿 / 附注只属于项目审计年度；把上年试算表（比较数导入等）推进本年底稿是错数
        msg = f"公式推送只作用于项目审计年度（{audit_year or '未设置'}），本次为 {year} 年度，未推送"
        if trigger == MANUAL:
            raise PushActionError(msg)
        result.add_warning(msg)
        return result

    # 本项目有效规则（规则清单 ⊕ 公式治理内核的全局 / 模板 / 本项目定义）；失效定义跳过并写明原因
    from app.services.formula_settings.push_settings import effective_push_rules

    rules, rule_issues = await effective_push_rules(db, project_id)
    from app.services.formula_provenance import push_rule_snapshot, sha256_canonical
    ruleset_hash = sha256_canonical([push_rule_snapshot(rule) for rule in rules])
    code_of = {r.rule_id: r.wp_code for r in rules}
    for rid, msg in rule_issues:
        if codes is None or code_of.get(rid) in codes:
            result.add_warning(msg)
    pick = MANUAL if trigger == FORMULA_CONFIG_CHANGED else trigger
    candidates: list[tuple[str, Any, tuple[PushRule, ...], tuple[str, ...]]] = []
    all_paper_codes: list[str] = []
    for code in supported_wp_codes():
        if codes is not None and code not in codes:
            continue
        code_rules = rules_for(rules, wp_code=code, trigger=pick)
        if not code_rules:
            continue
        binding = get_binding(code)
        paper_codes = tuple(getattr(binding, "paper_codes", None) or (code,))
        candidates.append((code, binding, code_rules, paper_codes))
        all_paper_codes.extend(paper_codes)

    located = await _find_workpapers_for_codes(
        db,
        project_id,
        all_paper_codes,
    )
    plan: list[tuple[str, Any, tuple[PushRule, ...], list[_Paper], list[str]]] = []
    for code, binding, code_rules, paper_codes in candidates:
        papers = [paper for pc in paper_codes for paper in located.get(pc, [])]
        missing = [pc for pc in paper_codes if not located.get(pc)]
        if wp_id is not None:
            # 事件指向具体底稿：只推命中的那一张（分册也算命中），其余册本次不动
            papers = [p for p in papers if p.id == wp_id]
            missing = []
            if not papers:
                continue  # 事件指向的底稿不是本 binding 在用的任一底稿
        if papers or missing:
            plan.append((code, binding, code_rules, papers, missing))
    if not plan and trigger != MANUAL:
        return result  # 事件触发且无目标底稿：不落运行记录（避免每次重算都记一条空记录）

    now = datetime.now(timezone.utc)
    run_row = FormulaPushRun(
        id=uuid.uuid4(), project_id=project_id, year=year, trigger_source=trigger,
        triggered_by=triggered_by, status="running", detail={}, started_at=now,
    )
    db.add(run_row)
    await db.flush()
    result.run_id = run_row.id
    ctx = _Ctx(
        db=db, project_id=project_id, year=year, triggered_by=triggered_by, force=force,
        now=now, states=await _load_states(db, project_id, year), result=result,
        ruleset_hash=ruleset_hash, suppress_note_overwrite_warning=suppress_note_overwrite_warning,
    )
    if not plan:
        result.add_warning("本项目没有已接入公式推送的底稿（当前接入：" + "、".join(supported_wp_codes()) + "）")
    for code, binding, code_rules, papers, missing_codes in plan:
        # 声明了分册但该分册不存在 ⇒ 跳过并说明（ADR-FPA-008），不建保存点、不报错
        for mc in missing_codes:
            ctx.skip("*", "source", "workpaper", None,
                     f"binding 声明的分册 {mc} 在本项目不存在，未推送（项目创建该底稿后下次推送纳入）")
        # 附注 owner = 声明顺序首张实际底稿；frozen 则附注本次不推（真多册附注留给分册 canary 验证）
        note_owner_id: UUID | None = papers[0].id if papers else None
        for paper in papers:
            is_note_owner = paper.id == note_owner_id
            checkpoint = _workpaper_checkpoint(ctx)
            savepoint = await db.begin_nested()
            try:
                await _push_workpaper(
                    ctx, wp_code=code, binding=binding, rules=code_rules,
                    paper=paper, push_note=is_note_owner and note_stage,
                )
            except Exception as exc:  # noqa: BLE001 — 单张底稿隔离
                await savepoint.rollback()
                _restore_workpaper_checkpoint(ctx, checkpoint)
                paper_label = paper.paper_code or code
                reason = _workpaper_failure_reason(paper_label, exc)
                result.status = "partial"
                result.add_warning(reason)
                result.workpapers.append({
                    "wp_id": str(paper.id), "wp_code": code,
                    "paper_code": paper.paper_code or code,
                    "status": "failed", "reason": reason,
                })
                logger.warning(
                    "formula_push: 底稿失败，已回滚保存点并继续 project=%s year=%s wp=%s paper=%s",
                    ctx.project_id, ctx.year, code, paper.paper_code, exc_info=True,
                )
            else:
                await savepoint.commit()
    touched = {i.addr_id for i in result.items}
    for addr in sorted(force - touched):
        result.add_warning(f"目标 {addr} 本次没有产生推送（行已删除或来源缺失），未采用")

    await _save_states(ctx, run_row.id)
    run_row.status = result.status
    run_row.written_count = result.written_count
    run_row.unchanged_count = result.unchanged_count
    run_row.kept_count = result.kept_count
    run_row.skipped_count = result.skipped_count
    run_row.detail = result.detail()
    run_row.finished_at = datetime.now(timezone.utc)
    await db.flush()
    return result


@dataclass(frozen=True)
class _WorkpaperCheckpoint:
    """底稿保存点外的共享结果快照。"""

    item_count: int
    warning_count: int
    workpaper_count: int
    changed_item_count: int
    note_section_count: int
    wp_id_count: int
    state_write_count: int
    blocked_write_count: int = 0
    check_count: int = 0


def _workpaper_checkpoint(ctx: _Ctx) -> _WorkpaperCheckpoint:
    result = ctx.result
    return _WorkpaperCheckpoint(
        item_count=len(result.items),
        warning_count=len(result.warnings),
        workpaper_count=len(result.workpapers),
        changed_item_count=len(result.changed_items),
        note_section_count=len(result.note_sections),
        wp_id_count=len(result.wp_ids),
        state_write_count=len(ctx.state_writes),
        blocked_write_count=len(result.blocked_writes),
        check_count=len(result.checks),
    )


def _restore_workpaper_checkpoint(ctx: _Ctx, checkpoint: _WorkpaperCheckpoint) -> None:
    result = ctx.result
    del result.items[checkpoint.item_count:]
    del result.warnings[checkpoint.warning_count:]
    del result.workpapers[checkpoint.workpaper_count:]
    del result.changed_items[checkpoint.changed_item_count:]
    del result.note_sections[checkpoint.note_section_count:]
    del result.wp_ids[checkpoint.wp_id_count:]
    del ctx.state_writes[checkpoint.state_write_count:]
    del result.blocked_writes[checkpoint.blocked_write_count:]
    del result.checks[checkpoint.check_count:]


def _workpaper_failure_reason(wp_code: str, error: BaseException) -> str:
    detail = str(error).strip() or type(error).__name__
    return f"底稿 {wp_code} 公式推送失败，已回滚本底稿写入：{detail}"[:2000]


async def _push_workpaper(
    ctx: _Ctx, *, wp_code: str, binding: Any, rules: tuple[PushRule, ...], paper: _Paper,
    push_note: bool = True,
) -> None:
    from app.services.formula_provenance import push_rule_identity

    result = ctx.result
    paper_code = paper.paper_code or wp_code

    def _remap(addr: str | None) -> str | None:
        """将 binding 返回地址的首段从主编码替换为实际册编码（单册时恒等）。"""
        if addr is None or paper_code == wp_code:
            return addr
        # 地址格式 "{wp_code}/..." → "{paper_code}/..."
        if addr.startswith(f"{wp_code}/"):
            return paper_code + addr[len(wp_code):]
        return addr

    frozen = frozen_reason(paper.status)
    if frozen:
        ctx.skip("*", "source", "workpaper", _remap(wp_code), frozen)
        result.workpapers.append({
            "wp_id": str(paper.id), "wp_code": wp_code, "paper_code": paper_code,
            "status": "frozen", "reason": frozen,
        })
        return
    with collect_formula_warnings() as fetch_warnings:  # 取数告警（ADR-FHIC-03）并入结果，失败回滚时按检查点撤下
        sources = await binding.load_sources(ctx.db, ctx.project_id, ctx.year, paper.id)
    for text in [*sources.warnings, *formula_warning_messages(fetch_warnings)]:
        result.add_warning(text)
    # 从 binding 获取存储列（默认 remark，N3 等使用 conclusion）
    storage_field = getattr(binding, "storage_field", "remark")
    snapshot = await _read_entries(ctx.db, paper.id, wp_code, storage_field=storage_field)
    entries = {item: col_val for item, (col_val, _) in snapshot.items()}
    overlay: dict[str, Any] = dict(entries)
    pending: list[tuple[str, PushItem, _StateWrite]] = []
    effective_items: set[str] = set()
    for stage in ("source", "derived"):
        for rule in (r for r in rules if r.stage == stage):
            from app.services.formula_inputs import collect as collect_formula_inputs
            with collect_formula_inputs() as rule_inputs:
                targets, skips = binding.workpaper_targets(rule, overlay, sources)
            for s in skips:
                ctx.skip(rule.rule_id, stage, "workpaper", _remap(s.addr_id), s.reason)
            for t in targets:
                addr = _remap(t.addr_id)
                decision = ctx.decide(
                    rule.policy, addr_id=addr, formula_value=t.formula_value, current_value=t.current_value,
                )
                action = decision.action
                if decision.writes:
                    if binding.apply(overlay, t, t.formula_value):
                        effective_items.add(t.item_id)
                    else:
                        action = "unchanged"
                item = PushItem(rule.rule_id, stage, "workpaper", addr, action, decision.state,
                                formula=t.formula_value, current=t.current_value)
                pending.append((t.item_id, item, _StateWrite(
                    addr_id=addr, rule_id=rule.rule_id, domain="workpaper", wp_id=paper.id,
                    note_section=None, formula_value=t.formula_value,
                    current_after=t.formula_value if decision.writes else t.current_value,
                    state=decision.state, record_pushed=decision.record_pushed, forced=addr in ctx.force,
                    definition_identity=push_rule_identity(rule, ctx.ruleset_hash),
                    inputs=_rule_inputs(rule, rule_inputs, t.formula_value, wp_id=paper.id),
                    calculation_applied=decision.record_pushed and t.formula_value is not None,
                )))
    for text in binding.entry_warnings(overlay):
        result.add_warning(text)
    # 结构化勾稽进 detail.checks：只在附注 owner（声明顺序首张实际底稿）上跑一次——F 系勾稽依赖的
    # 条目可能挂在拆分子底稿（binding.check_context 合并），逐张跑会重复产出；主编码科目单张时恒等。
    # （spec f-cycle-formula-second-tier-closure 任务 6）
    if push_note:
        record_entry_checks(result, binding, overlay, wp_code)

    changed = sorted(effective_items)
    conflict = await _write_entries(
        ctx, paper.id, paper_code, changed, overlay, snapshot,
        storage_field=storage_field,
    )
    if conflict is not None:
        reason = f"并发修改：条目「{conflict}」在推送期间被保存，本底稿本次未写入（下次推送重新计算）"
        for _, item, _ in pending:
            item.action, item.state, item.reason = CONFLICT, None, reason
            result.items.append(item)
        if push_note:
            for rule in (r for r in rules if r.stage == "note"):
                ctx.skip(rule.rule_id, "note", "note", None, "底稿并发修改，附注本次未推送")
        result.status = "partial"
        result.workpapers.append({
            "wp_id": str(paper.id), "wp_code": wp_code, "paper_code": paper_code,
            "status": "conflict", "reason": reason,
        })
        return

    for _, item, state_write in pending:
        result.items.append(item)
        ctx.state_writes.append(state_write)
    result.changed_items.extend(changed)
    if changed:
        result.wp_ids.append(str(paper.id))

    sections: list[str] = []
    if push_note:
        # 🔴 取任何 disclosure_notes 行锁之前先整批拿章节 advisory 锁（伴生 note_locks，见其模块说明）
        await note_locks.acquire_for_rules(ctx.db, ctx.project_id, ctx.year, rules, sources)
        for rule in (r for r in rules if r.stage == "note"):
            from app.services.formula_inputs import collect as collect_formula_inputs
            write_start = len(ctx.state_writes)
            with collect_formula_inputs() as note_inputs:
                section = await _push_note(ctx, rule=rule, binding=binding, overlay=overlay, sources=sources, paper=paper)
            for state_write in ctx.state_writes[write_start:]:
                state_write.inputs = _rule_inputs(rule, note_inputs, state_write.formula_value, addr_id=state_write.addr_id, wp_id=paper.id)
            if section:
                sections.append(section)
    result.workpapers.append({
        "wp_id": str(paper.id), "wp_code": wp_code, "paper_code": paper_code,
        "status": "pushed", "changed_items": changed, "note_sections": sections,
    })


async def _write_entries(
    ctx: _Ctx, wp_id: UUID, paper_code: str, changed: list[str],
    overlay: Mapping[str, Any], snapshot: Mapping[str, tuple[Any, str]],
    storage_field: str = "remark",
) -> str | None:
    """逐条目 CAS 写回；返回冲突条目 id（None = 全部成功）。``paper_code`` 用于地址首段。"""
    if not changed:
        return None
    adapter = WorkpaperMutationAdapter(ctx.db)
    mutations: list[FormulaMutation] = []
    for item_id in changed:
        before, version = snapshot.get(item_id, (None, _version_from_timestamp(None)))
        target = CanonicalFormulaTarget(
            domain="workpaper", project_id=ctx.project_id, year=ctx.year,
            addr_id=f"{paper_code}/*/{item_id}",
            locator={
                "wp_id": str(wp_id), "item": item_id, "cell": RAW_CELL,
                "storage_field": storage_field,
            },
            wp_id=wp_id,
        )
        mutations.append(FormulaMutation(
            target=target, before_value=before, after_value=overlay[item_id], expected_version=version,
        ))
    savepoint = await ctx.db.begin_nested()
    try:
        await adapter.apply_many(mutations)
    except VersionConflict as exc:
        await savepoint.rollback()
        return str(exc.target.locator.get("item"))
    except BaseException:
        await savepoint.rollback()
        raise
    await savepoint.commit()
    return None


async def _push_note(
    ctx: _Ctx, *, rule: PushRule, binding: Any, overlay: Mapping[str, Any], sources: Any, paper: _Paper,
) -> str | None:
    """附注主表推送；返回有写入的章节号。"""
    from app.models.report_models import DisclosureNote

    table_name = rule.target.resolve_table(sources.template_type) or rule.target.table
    # section_title 校验用的名称（见 _expected_section_title）
    _title_check_name = _expected_section_title(rule, sources.template_type, table_name)
    template_type = sources.template_type
    section = rule.target.sections.get(template_type) if template_type else None
    if section is None:
        ctx.skip(rule.rule_id, "note", "note", None,
                 f"附注模板类型「{template_type or '未设置'}」没有对应的附注章节，未推送附注")
        return None
    section_addr = f"note://{section}/{table_name}"
    note = (await ctx.db.execute(
        sa.select(DisclosureNote).where(
            DisclosureNote.project_id == ctx.project_id,
            DisclosureNote.year == ctx.year,
            DisclosureNote.note_section == section,
            DisclosureNote.is_deleted == sa.false(),
        ).with_for_update()
    )).scalar_one_or_none()
    reason = None
    # 子表规则（``*.note.subtable_*``）只认本章节里精确同名的那张表：不回退首表、不按章节标题改投到别的章节、缺表不建骨架
    # （原先回退首表 / 改投会把科目合计写进别的表；spec note-pull-followup-closure R2.3）
    is_subtable = ".note.subtable_" in rule.rule_id
    if note is None:
        reason = f"附注尚未生成「{section} {table_name}」章节（在附注模块生成后下次推送纳入）"
    elif is_subtable:
        if not note_writer.has_table(note.table_data, table_name):
            data = note.table_data
            if (isinstance(data, dict) and data.get('sub_table_data')
                    and note_writer.has_table({'_tables': data.get('_tables')}, table_name)):
                reason = (f"附注 {section}「{note.section_title or ''}」的底稿同步结果里没有「{table_name}」表，"
                          f"仅旧模板中存在，请核对 {rule.rule_id.split('.')[0]} 披露明细并重新同步，未推送")
            else:
                reason = f"附注 {section}「{note.section_title or ''}」里没有「{table_name}」表（子表规则只按表名精确定位），未推送"
    elif not is_subtable and (note.section_title or "").strip() != _title_check_name:
        # ── 章节号不匹配：主表规则按章节标题反查（spec: formula-push-note-skip-reduction · 需求 3.1） ──
        _section_prefix = section.split("、")[0] + "、" if "、" in section else section[:1]
        # 🔴 定位查询**不取行锁**（spec formula-push-note-lock-and-diagnosability R1.2）：它只为「按标题
        # 找出真实章节号」，而 `LIKE` 会命中多行、锁定顺序不定，且此时还没持有这些章节的 advisory 锁
        # ⇒ 原先的 `with_for_update()` 正是章节锁序之外的裸行锁，与附注侧并发即成环。
        fallback_rows = (await ctx.db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.project_id == ctx.project_id,
                DisclosureNote.year == ctx.year,
                DisclosureNote.section_title == _title_check_name,
                DisclosureNote.is_deleted == sa.false(),
                DisclosureNote.note_section.like(f"{_section_prefix}%"),
            )
        )).scalars().all()
        if len(fallback_rows) == 1:
            logger.info(
                "formula_push: 章节号动态定位 %s → %s（规则声明 %s）",
                _title_check_name, fallback_rows[0].note_section, section,
            )
            section = fallback_rows[0].note_section
            section_addr = f"note://{section}/{table_name}"
            # 真实章节号不在进循环前取的那批里 ⇒ 补一把 advisory 锁，再按它重取带行锁的行
            # （事务级锁幂等；此刻尚未持有该章节行锁，补取不与已持有的 advisory 成环）
            note = await note_locks.relock_section(ctx.db, ctx.project_id, ctx.year, section)
            if note is None:
                reason = f"附注 {section}「{_title_check_name}」章节在定位后已不存在，未推送"
        else:
            reason = f"附注 {section} 是「{note.section_title}」章节，不是「{_title_check_name}」，未推送"
    if reason is None and note is not None and str(_enum_value(note.status)) in FROZEN_NOTE_STATUSES:
        reason = "附注章节已确认，公式推送不改写"
    table_data = copy.deepcopy(note.table_data) if note is not None else None
    table = None
    require_named_table = rule.rule_id in {'H2.note.main', 'H4.note.main', 'I6.note.main', 'K6.note.main'}
    if reason is None and require_named_table and table_data and not note_writer.has_table(table_data, table_name):
        ctx.skip(rule.rule_id, 'note', 'note', section_addr,
                 f'附注 {section}「{note.section_title}」里没有「{table_name}」表，不改写其他表')
        return None
    if reason is None:
        table, reason = note_writer.locate_table(table_data, table_name, exact=is_subtable or require_named_table)

    # ── 缺表时尝试建骨架（需求 5.1；子表规则宁缺勿造，不建） ──────────────────
    skeleton_built = False
    if not is_subtable and table is None and reason and "没有" in reason and table_data is not None:
        # _source 为 workpaper/workpaper_html 或 None（旧格式未标记）都允许建骨架
        source = table_data.get("_source")
        if source in note_writer.WORKPAPER_SOURCES or source is None:
            # 遮挡数据检查（需求 5.2）：原表格有非空非零数值或人工/锁定单元格 → 跳过
            blocked = note_writer.has_obscured_data(table_data, table_name)
            if blocked:
                ctx.skip(rule.rule_id, "note", "note", section_addr,
                         f"附注 {section} 章节已有自定义数据（{blocked}），建骨架会遮挡原数据，跳过")
                return None
            skeleton = note_writer.build_main_skeleton(template_type, section, table_name,
                                                       fields=rule.target.fields)
            if skeleton is None:
                ctx.skip(rule.rule_id, "note", "note", section_addr,
                         f"附注模板「{template_type}」中没有「{table_name}」表定义，无法建骨架")
                return None
            # 浅合并：保留其余子表、叙述、原有 rows/_tables（需求 5.3）
            sub = table_data.setdefault("sub_table_data", {})
            sub[table_name] = skeleton.rows
            cols = table_data.setdefault("_sub_table_columns", {})
            cols[table_name] = skeleton.columns
            # `_source` 是结构来源，不是本次动作来源；先完成骨架定位，成功写入后才为
            # 本次新建且尚无来源的结构补标。既有 workpaper_html 必须原样保留。
            # 缺省 _current_standard（引擎按项目模板类型选章节，此时该字段可能未设）
            if "_current_standard" not in table_data:
                table_data["_current_standard"] = template_type
            # 重新定位
            table, reason = note_writer.locate_table(table_data, table_name)
            if table is not None:
                skeleton_built = True
                logger.info(
                    "formula_push: 为附注 %s 建「%s」主表骨架（%d 行），template_type=%s",
                    section, table_name, len(skeleton.rows), template_type,
                )

    if table is None:
        ctx.skip(rule.rule_id, "note", "note", section_addr, reason or "附注表格无法定位")
        return None
    table = note_total_push.with_ownership(table, template_type=template_type, section=section, table_key=table_name,
                                           table_data=table_data)

    wrote = False
    any_data_row_matched = False
    # spec: formula-push-note-row-matching · 需求 1.2 — (addr_id, reason, 字段) 延迟记录
    pending_row_skips: list[tuple[str, str, str]] = []
    # 缓存 note_rows 结果，避免重复调用（消除隐式一致性依赖）
    all_note_rows = note_total_push.applicable_note_rows(binding.note_rows(overlay, template_type, rule), table)
    data_rows = [r for r in all_note_rows if not r["is_total"] and not r["is_memo"]]
    # 按实际内容出行后没有数的模板行不在附注里：有值的取数行按行标题库补回原位（R9）
    inserted_rows = note_row_insert.insert_missing_rows(
        table, table_data=table_data, table_name=table_name, template_type=template_type, section=section,
        data_rows=data_rows, fields=rule.target.fields)
    # 合计按附注实际行重算（见 _push_note_total）；「其中：」备注行不由底稿取数
    targets = [
        note_total_push.find_total_by_label(table.rows, r["note_label"]) if r.get("match_total")
        else note_writer.find_row(table.rows, [r["note_label"], r["label"]])
        for r in data_rows
    ]
    # 分段合计行（如 I1「一、原价合计」）由取数按行名直接写：写了就不再按「合计 = 上方各行」重算
    # （首个合计行在表头时上方没有行，会被重算成 0；spec formula-fetch-followup-defect-closure R6.3）
    explicit_totals = any(r.get("match_total") and i is not None for r, i in zip(data_rows, targets))
    # 撞行：多条取数行（不同 note_label）对上附注同一行 ⇒ 原来逐条覆盖写、后写的留下（实测 H1 的 固定资产_1601 /
    # _1602 / _1603 三行都对上「固定资产」，留下的是 1603 的 0）。同一格不知道该写哪条 ⇒ 都不写、逐格说明
    claims: dict[int, list[str]] = {}
    for r, index in zip(data_rows, targets):
        if index is not None:
            claims.setdefault(index, []).append(r["note_label"])  # 按取数行计（同名两行也是两条来源）
    for row, index in zip(data_rows, targets):
        if index is not None:
            any_data_row_matched = True
        collided = index is not None and len(claims[index]) > 1
        for field_name in rule.target.fields:
            value_key, period = note_writer.NOTE_FIELDS[field_name]
            addr = note_cell_addr(rule, section, table_name, row["note_label"], field_name)
            if index is None:
                # spec: formula-push-note-row-matching · 需求 1.2
                # 延迟记录：合计行兜底成功后将重分类为 fallback_to_total
                _val = read_number(row.get(value_key)) if row.get(f"{value_key}_resolved") else None
                if _val is None:
                    _why = row.get(f"{value_key}_reason") or "底稿未取到该行数值"
                else:
                    _why = "取数为 0，按实际内容出行，不补空行" if _val == 0 else "公式推送不新建行"
                pending_row_skips.append((addr, f"附注「{table_name}」表中没有「{row['note_label']}」行（{_why}）",
                                          field_name))
            elif collided:
                ctx.skip(rule.rule_id, "note", "note", addr,
                         f"取数行「{'」「'.join(dict.fromkeys(claims[index]))}」都对上附注「{note_writer.row_label(table.rows[index])}」"
                         "行，同一格不能由多条取数覆盖写，附注保持原值")
            elif f"{value_key}_resolved" not in row:
                # 取数行没有这个值（子表字段如「坏账准备」「比例」不由本底稿取数）：原来 KeyError 让整张底稿回滚
                # （spec note-pull-followup-closure R2.3）
                ctx.skip(rule.rule_id, "note", "note", addr,
                         f"取数行没有「{field_name}」的值（本底稿取数只有期末 / 期初数），附注保持原值")
            elif not row[f"{value_key}_resolved"]:
                # 科目不存在是真正 skip，不参与延迟；取数行带了原因（如损益类上期取不到上年数据）就用它的
                ctx.skip(rule.rule_id, "note", "note", addr,
                         row.get(f"{value_key}_reason") or "底稿未取到该行数值（本项目无此科目），附注保持原值")
            else:
                wrote |= _push_note_cell(ctx, rule=rule, section=section, addr=addr, table=table,
                                         row=table.rows[index], field_name=field_name,
                                         value=row[value_key], paper=paper)

    # ── 合计行兜底（spec: formula-push-note-skip-reduction · 需求 2.3） ──
    # 所有数据行都未命中附注行 → 把审定数写入合计行
    skip_total_recalc = False
    fallback_wrote = False  # spec: formula-push-note-row-matching · 需求 1.3
    fallback_ambiguity: str | None = None
    unresolved_fields: dict[str, str] = {}
    if not any_data_row_matched:
        # 多汇总行的取舍见 note_total_push.pick_fallback_total（有「减：…准备」行时科目余额写它之前的账面余额合计；
        # 分段合计表仍不兜底）。spec note-table-structure-formula-pull-closure R12 / ADR-8。
        total_idx, fallback_ambiguity = note_total_push.fallback_target(table, all_note_rows, rule, binding)
        if fallback_ambiguity:
            skip_total_recalc = True
        if total_idx is not None:
            # 单科目：用唯一数据行（is_total=False）的值
            # 多科目：用 is_total 行的汇总值
            # 已缓存在 all_note_rows 中，不再重复调用 binding.note_rows()
            is_single = hasattr(binding, "account_prefixes") and len(binding.account_prefixes) == 1
            if is_single:
                source_row = next((r for r in all_note_rows if not r.get("is_total") and not r.get("is_memo")), None)
            else:
                source_row = next((r for r in all_note_rows if r.get("is_total")), None)
            if source_row is not None:
                total_row = table.rows[total_idx]
                total_label = note_writer.row_label(total_row) or "合计"
                fallback_cell_called = False
                for field_name in rule.target.fields:
                    value_key, period = note_writer.NOTE_FIELDS[field_name]
                    if source_row.get(f"{value_key}_resolved"):
                        addr = note_cell_addr(rule, section, table_name, total_label, field_name)
                        wrote |= _push_note_cell(ctx, rule=rule, section=section, addr=addr, table=table,
                                                 row=total_row, field_name=field_name,
                                                 value=source_row[value_key], paper=paper)
                        fallback_cell_called = True
                    else:
                        # 这一格取不到（如损益类上期没有上年数据）：合计格不写，该字段的逐行记录如实记跳过
                        unresolved_fields[field_name] = (source_row.get(f"{value_key}_reason")
                                                         or "底稿未取到该行数值（本项目无此科目）")
                # 兜底写的是账面余额合计（「减：…准备」之前）时：备抵科目写准备行，并重算最终合计（账面价值）
                wrote |= note_total_push.push_contra_row(
                    ctx, rule=rule, section=section, table_name=table_name, table=table, note_rows=all_note_rows,
                    total_idx=total_idx, paper=paper, record=_record_note, note_addr_id=note_addr_id)
                skip_total_recalc = True  # 已直接写入合计行，跳过后续重算
                # fallback_wrote 仅在至少一个字段真正调用了 _push_note_cell 时为 True
                # （所有 resolved=False 时兜底路径进入但没写——per-row skip 应保持 skipped）
                fallback_wrote = fallback_cell_called

    # spec: formula-push-note-row-matching · 需求 1.4
    # 统一 flush 延迟的 per-row skip 记录：兜底成功 → fallback_to_total；未成功 → skipped
    for _paddr, _preason, _pfield in pending_row_skips:
        _paction = FALLBACK_TO_TOTAL if fallback_wrote else SKIPPED
        _unresolved = unresolved_fields.get(_pfield)
        if _unresolved:
            _paction = SKIPPED
            if _unresolved not in _preason:
                _preason += f"；{_unresolved}"
            _preason += "，附注保持原值"
        if fallback_ambiguity:
            _preason = f"{_preason}；{fallback_ambiguity}，附注保持原值"
        ctx.result.items.append(PushItem(
            rule.rule_id, "note", "note", _paddr, _paction, reason=_preason
        ))

    if not skip_total_recalc and not explicit_totals:
        wrote |= _push_note_total(ctx, rule=rule, section=section, table_name=table_name, table=table, paper=paper)

    pruned_rows = note_row_insert.prune_after_push(table_data, table)  # 推送后按实际内容出行（补的行已有数，不会被去掉）
    if not wrote and (skeleton_built or not pruned_rows):  # 值没变但还有全空骨架行：也要落库，否则旧骨架永远留着
        return None
    if inserted_rows:
        logger.info("formula_push: 附注 %s「%s」按行标题库补行 %s", section, table_name, inserted_rows)
    # JSON `_source` 只描述 sub_table_data 的投影结构（ADR-NRG-007）。原生 `_tables`
    # 写入保持原值；只有本次真正建成骨架且发生写入时，才为缺失的结构来源补标。
    if skeleton_built and table_data.get("_source") is None:
        table_data["_source"] = "workpaper"
    # 推送不写同步指纹（``_last_sync_wp_id`` / ``_last_sync_at``）：指纹只表示「底稿披露表同步过」，离屏同步据此判断
    # 「已有人工填写不覆盖」；推送写了它，推送过的章节就冒充同步过（spec note-pull-followup-closure R3.2 / ADR-3）。
    # 推送的来源记在 ``last_sync_source`` 与推送状态表。
    note_writer.sync_first_table_mirror(table_data)  # 旧格式写的是 _tables[0] ⇒ 顶层镜像跟着改
    note.table_data = table_data
    flag_modified(note, "table_data")
    # spec note-formula-disclosure-chain-closure R4：通道竞争可发现性。
    # 本次推送在覆写一个「最近由底稿同步（workpaper）」的章节 ⇒ 推送数据可能陈旧
    # （底稿披露表已有更新的值，本次推送按规则旧值覆盖）。只做可发现性告警，不做自动仲裁。
    # 判据：覆写前 last_sync_source=='workpaper' 且本次确实写入了值（wrote）——避免纯 unchanged 噪音。
    _prior_source = note.last_sync_source
    _prior_sync_at = note.last_sync_at
    if wrote and _prior_source in ("workpaper", "workpaper_html") and not ctx.suppress_note_overwrite_warning:
        _prior_ts = _prior_sync_at.strftime("%Y-%m-%d %H:%M") if _prior_sync_at else "未知时间"
        ctx.result.add_warning(
            f"附注 {section}「{note.section_title or ''}」最近由底稿同步于 {_prior_ts}，"
            f"本次公式推送在覆盖底稿数据（规则 {rule.rule_id}），请确认推送值未陈旧"
        )
    note.last_sync_source = "formula_push"
    note.last_sync_wp_id = paper.id
    note.last_sync_at = ctx.now
    note.last_sync_user_id = ctx.triggered_by
    from app.services.stale_state import StaleSource, clear_note_stale

    await clear_note_stale(
        ctx.db,
        note.project_id,
        sections=[section],
        year=note.year,
        preserve_sources=[StaleSource.NOTE_GENERATE_PENDING],
    )
    # 「最近一次编辑」：用户点推送记操作人；事件触发的推送没有操作人，不动编辑人（原来直接赋 None，
    # 把上一位编辑人清空；spec disclosure-note-template-word-realignment Task 18）
    if ctx.triggered_by is not None:
        note.updated_by = ctx.triggered_by
    note.updated_at = ctx.now
    await ctx.db.flush()
    ctx.result.note_sections.append(section)
    return section


def _expected_section_title(rule: PushRule, template_type: str | None, table_name: str) -> str:
    """主表规则校验章节标题（及章节号对不上时按标题反查）用的名称。

    规则按准则声明了表名（``table_by_template``）⇒ 主表名一般不是章节名，取该准则种子在规则章节号上的章节标题：国企
    八、64「营业收入、营业成本」（规则通用表名是上市章节名「营业收入和营业成本」）、八、12「持有待售资产」（通用表名
    「持有待售资产和持有待售负债」）、八、5「应收账款」（D2 主表名「（1）按账龄披露应收账款」）。原来一律拿通用表名比，
    这几条规则在国企项目恒「不是…章节」跳过，跳过原因里印的又是准则表名，看着与章节名一模一样（2026-10-31 三个真实
    项目 八、64 / 八、12 / 八、5 都是）。种子里没有该章节时沿用通用表名；没声明 ``table_by_template`` 的规则主表名即
    章节名，照旧按表名比。spec disclosure-note-template-word-realignment Task 34/35。
    """
    if not rule.target.table_by_template:
        return table_name
    section = rule.target.sections.get(template_type) if template_type else None
    return note_writer.template_section_title(template_type, section) or rule.target.table


def _push_note_cell(
    ctx: _Ctx, *, rule: PushRule, section: str, addr: str, table: note_writer.NoteTable,
    row: dict, field_name: str, value: float, paper: _Paper,
) -> bool:
    return note_total_push.push_note_cell(ctx, rule=rule, section=section, addr=addr, table=table, row=row,
                                          field_name=field_name, value=value, paper=paper, record=_record_note)


def _push_note_total(
    ctx: _Ctx, *, rule: PushRule, section: str, table_name: str, table: note_writer.NoteTable, paper: _Paper,
) -> bool:
    return note_total_push.push_note_total(ctx, rule=rule, section=section, table_name=table_name, table=table,
                                           paper=paper, record=_record_note, note_addr_id=note_addr_id)


def _record_note(
    ctx: _Ctx, rule: PushRule, section: str, addr: str, decision: Decision,
    value: Any, current: Any, paper: _Paper, reason: str | None,
) -> None:
    from app.services.formula_provenance import push_rule_identity

    ctx.result.items.append(PushItem(
        rule.rule_id, "note", "note", addr, decision.action, decision.state,
        formula=value, current=current, reason=reason,
    ))
    ctx.state_writes.append(_StateWrite(
        addr_id=addr, rule_id=rule.rule_id, domain="note", wp_id=paper.id, note_section=section,
        formula_value=value, current_after=value if decision.writes else current,
        state=decision.state, record_pushed=decision.record_pushed, forced=addr in ctx.force,
        definition_identity=push_rule_identity(rule, ctx.ruleset_hash),
        calculation_applied=decision.record_pushed and value is not None,
    ))


# ── 提交包装（路由与事件 handler 共用）────────────────────────────────────────


async def run_and_commit(
    db,
    *,
    project_id: UUID,
    year: int,
    trigger: str,
    triggered_by: UUID | None = None,
    wp_id: UUID | None = None,
    codes: Iterable[str] | None = None,
    dry_run: bool = False,
    force_addr_ids: Iterable[str] = (),
    skip_note_followup: bool = False, note_stage: bool = True,
    suppress_note_overwrite_warning: bool = False,
) -> RunResult:
    """执行并提交；dry_run 只回滚不提交。

    提交后对写入的附注章节执行一次附注公式（R20，在 ``persistence.execute_and_commit`` 里，调用方不要再调）；
    ``skip_note_followup=True`` 跳过这一步 —— 只给附注刷新链路用：它在回填之后自己最后执行公式。
    """
    async def rebuild_e1_after_commit(result: RunResult) -> None:
        touches_e1 = any(
            str(item.get("wp_code") or "").split("-")[0].upper() == "E1"
            and item.get("status") == "pushed"
            for item in getattr(result, "workpapers", ()) if isinstance(item, dict)
        )
        if not touches_e1:
            return
        try:
            from app.services.formula_hub.linkage_e1 import rebuild_e1_sources

            outcome = await rebuild_e1_sources(project_id, year, triggered_by)
            if outcome.get("status") == "failed":
                result.add_warning(f"E1 值来源刷新失败：{outcome.get('reason') or '未知原因'}")
        except Exception as exc:  # noqa: BLE001 — 主推送已经提交，来源失败只告警并由 health 暴露
            logger.exception("公式推送后重建 E1 值来源失败 project=%s year=%s", project_id, year)
            result.add_warning(f"E1 值来源刷新失败：{type(exc).__name__}")

    return await _execute_and_commit(
        run, PushActionError, db, project_id=project_id, year=year, trigger=trigger,
        triggered_by=triggered_by, wp_id=wp_id, codes=codes,
        dry_run=dry_run, force_addr_ids=force_addr_ids, note_stage=note_stage,
        suppress_note_overwrite_warning=suppress_note_overwrite_warning,
        _skip_note_followup=skip_note_followup, _after_commit=rebuild_e1_after_commit,
    )

