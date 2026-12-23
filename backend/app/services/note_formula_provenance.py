"""附注公式来源信封、运行记录与手工值保护（S5；承接 S2 ADR-CCN-02）。"""
from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import weakref
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from collections.abc import Mapping
from typing import Any, Awaitable, Callable
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _same_amount(left: Any, right: Any) -> bool:
    a, b = _decimal(left), _decimal(right)
    return a is not None and b is not None and abs(a - b) <= Decimal("0.005")


def quantize_amount(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def as_decimal(value: Any) -> Decimal | None:
    return _decimal(value)


def same_amount(left: Any, right: Any) -> bool:
    return _same_amount(left, right)


def _dialect_name(db: Any) -> str | None:
    try:
        bind = db.get_bind()
        if inspect.isawaitable(bind):
            close = getattr(bind, "close", None)
            if callable(close):
                close()
            return None
        return str(bind.dialect.name)
    except Exception:
        return None


async def table_available(db: AsyncSession, table: str) -> bool:
    dialect = _dialect_name(db)
    if dialect == "postgresql":
        return True
    if dialect != "sqlite":
        return False
    try:
        result = await db.execute(sa.text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"
        ), {"name": table})
        return result.scalar_one_or_none() == 1
    except Exception:
        return False


#: ``note_formula_run`` 可选列的可用性缓存（每进程一次，键 = 列名）
_COLUMN_AVAILABLE: dict[str, bool] = {}


async def run_column_available(db: AsyncSession, column: str) -> bool:
    """``note_formula_run`` 上某个可选列是否已存在（迁移可能还没落库）。

    🔴 必须查：平台铁律「开发服务器热重载不跑迁移」—— 新加的列在重启前不在库里，而给 ORM 实例的
    该属性赋值会在 flush 时报 ``UndefinedColumnError``，**让整个章节公式执行失败**（2026-12-22 实测：
    V294 未落库时附注公式四个章节全崩）。可选诊断列绝不能拖垮主流程（R2.3）。
    查不出来按「不可用」处理（宁可不写明细，也不要冒 flush 失败的风险）。
    """
    cached = _COLUMN_AVAILABLE.get(column)
    if cached is not None:
        return cached
    dialect = _dialect_name(db)
    available = False
    try:
        if dialect == "postgresql":
            available = bool((await db.execute(sa.text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'note_formula_run' AND column_name = :col"
            ), {"col": column})).scalar_one_or_none())
        elif dialect == "sqlite":
            rows = (await db.execute(sa.text("PRAGMA table_info(note_formula_run)"))).all()
            available = any(str(r[1]) == column for r in rows)
    except Exception:  # noqa: BLE001 — 查不出来按不可用，绝不让诊断列拖垮主流程
        logger.warning("note_formula_run 列可用性查询失败 column=%s", column, exc_info=True)
        available = False
    _COLUMN_AVAILABLE[column] = available
    return available


def note_formula_identity(
    note_section: str, key: str, formula_def: dict[str, Any], effective_slots: dict[str, Any],
) -> Any:
    from app.services.formula_provenance import definition_identity, note_definition_identity

    for slot_key in (f"{note_section}|{key}", key):
        slot = effective_slots.get(slot_key)
        if slot is not None:
            return note_definition_identity(slot)
    snapshot = {
        field: formula_def.get(field)
        for field in ("expression", "type", "category", "source", "binding_id")
        if formula_def.get(field) is not None
    }
    return definition_identity(
        version=int(formula_def.get("version") or 1),
        layer="project" if formula_def.get("source") in {"user", "user_formula"} else "preset",
        kind="formula_setting" if formula_def.get("source") in {"user", "user_formula"} else "preset",
        source_id=f"{note_section}:{key}",
        snapshot=snapshot or {"expression": str(formula_def.get("expression") or "")},
    )


def make_note_attempt(
    *, note_section: str, key: str, formula_def: dict[str, Any], effective_slots: dict[str, Any],
    run_id: UUID, computed_by: UUID | None, value: Any, status: str, error_code: str | None,
    inputs: list[Any],
) -> Any:
    from app.services.formula_provenance import build_attempt

    return build_attempt(
        domain="note",
        identity=note_formula_identity(note_section, key, formula_def, effective_slots),
        run_id=run_id,
        computed_at=datetime.now(timezone.utc),
        computed_by=computed_by,
        calc_version="note:1",
        inputs=inputs,
        calculated_value=value if status == "succeeded" else None,
        calculation_status=status,
        error_code=error_code,
    )


def save_note_final_provenance(
    provenance: dict[str, Any], addr_id: str, attempt: Any, *, value_state: str, applied: bool,
) -> None:
    from app.services.formula_provenance import advance_final_value

    provenance[addr_id] = advance_final_value(
        provenance.get(addr_id), value_slot="current", value_state=value_state,
        attempt=attempt, calculation_applied=applied,
    ).model_dump(mode="json")


def note_check_outcome(
    *, key: str, formula_def: dict[str, Any], expected: Decimal | None,
    actual: Any, reason: str | None,
) -> dict[str, Any]:
    from app.services.check_outcome import failed, not_executed, passed

    source = "note_formula"
    severity = str(formula_def.get("severity") or "warning")
    actual_value = _decimal(actual)
    if expected is None:
        return not_executed(
            rule_id=key, source=source, reason=reason or "公式未返回结果", severity=severity,
        ).to_dict()
    if actual_value is None:
        return not_executed(
            rule_id=key, source=source, reason="目标单元格没有可比较数值", severity=severity,
        ).to_dict()
    diff = abs(expected - actual_value)
    common = {
        "left": float(expected), "right": float(actual_value), "diff": float(diff),
        "severity": severity,
    }
    if diff <= Decimal("0.005"):
        return passed(rule_id=key, source=source, reason="校对一致", **common).to_dict()
    return failed(
        rule_id=key, source=source, reason="公式结果与当前值不一致", **common,
    ).to_dict()


def _stored_last_value(td: dict[str, Any], key: str, formula_def: dict[str, Any]) -> Decimal | None:
    direct = _decimal(formula_def.get("last_value"))
    if direct is not None:
        return direct
    values = td.get("_formula_last_values")
    return _decimal(values.get(key)) if isinstance(values, dict) else None


def matches_last_value(td: dict[str, Any], key: str, current: Any, formula_def: dict[str, Any]) -> bool:
    return _same_amount(current, _stored_last_value(td, key, formula_def))


def record_formula_last_value(
    td: dict[str, Any], key: str, formula_def: dict[str, Any], value: float,
) -> None:
    formula_def["last_value"] = value
    td.setdefault("_formula_last_values", {})[key] = value
    stored = td.get("_formulas")
    if isinstance(stored, dict) and isinstance(stored.get(key), dict):
        stored[key]["last_value"] = value
    users = td.get("_user_formulas")
    if isinstance(users, list):
        from app.services.note_formula_tables import formula_key, parse_formula_key
        for rec in users:
            if not isinstance(rec, dict):
                continue
            parsed = parse_formula_key(rec.get("target") or rec.get("target_cell"))
            if parsed is not None and formula_key(*parsed) == key:
                rec["last_value"] = value


_NOTE_RUN_LOCKS: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


# spec note-formula-disclosure-chain-closure R2：设计性跳过 reason 枚举（与
# note_formula_generator.py / note_formula_tables.py 的 reason 字面量一一对应，
# 守卫 test_note_formula_run_skip_taxonomy.py 钉死一致性，执行器加新 reason 须同步）。
# 前缀匹配覆盖动态 reason（「章节没有第 N 张表」/「取不到 X」/「底稿披露表的值 … 不一致」）。
_DESIGN_SKIPPED_REASONS: frozenset[str] = frozenset({
    # note_formula_generator.py 静态 reason
    "公式为空",
    "公式之间循环引用",
    "目标行超出表格",
    "本行金额为空，不算比例",
    "审核类公式不回填单元格",
    "除数为 0",
    "算式写法无法识别（支持 cell(行,列)、SUM(起:止, 列)、数字与 + - * / 括号及跨表取数）",
    "引用的单元格都没有数",
    # note_formula_tables.py evaluate() 动态 reason 的前缀
    "章节没有第",       # f"章节没有第 {n} 张表"
    "取不到",           # f"取不到 {'、'.join(missing)}"
    "底稿披露表的值",   # f"底稿披露表的值 {old} 与预设公式结果 {new} 不一致，保留底稿值"
    "找不到这一格",     # "找不到这一格在底稿披露表里的存储位置，未写入"
})


def _is_design_skip_reason(reason: str) -> bool:
    """reason 是否命中设计性跳过枚举（精确或前缀）。"""
    if not reason:
        return False
    return any(reason.startswith(prefix) for prefix in _DESIGN_SKIPPED_REASONS)


#: ``failed_details.items`` 的条数上限：一节几千格时不把 jsonb 撑爆，超限截断并标注总数
FAILED_DETAIL_CAP = 50
#: 单条 reason 截断长度（整条明细是诊断线索，不是完整日志）
_FAILED_REASON_MAX = 300


def _append_failed_item(sink: list[dict[str, Any]], item: Mapping[str, Any], status: Any) -> None:
    """收一格失败明细（到上限就不再收，总数由调用方的计数负责）。"""
    if len(sink) >= FAILED_DETAIL_CAP:
        return
    sink.append({
        "cell": str(item.get("cell") or ""),
        "status": str(status or ""),
        "reason": str(item.get("reason") or "")[:_FAILED_REASON_MAX],
    })


def failed_details_payload(items: list[dict[str, Any]], total: int) -> dict[str, Any] | None:
    """``note_formula_run.failed_details`` 的值；没有真失败 ⇒ ``None``（列留空，不写 ``{}``）。

    ``total`` 是 ``failed_count``（含被上限截掉的），``listed`` 是实际列出的条数；两者不等时标 ``truncated``，
    使读的人知道「还有没列出的」而不是以为就这些。
    """
    if not items:
        return None
    payload: dict[str, Any] = {"items": items, "total": int(total), "listed": len(items)}
    if len(items) < total:
        payload["truncated"] = True
    return payload


def _note_run_lock(project_id: UUID, year: int, section: str) -> asyncio.Lock:
    key = (id(asyncio.get_running_loop()), str(project_id), int(year), section)
    lock = _NOTE_RUN_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _NOTE_RUN_LOCKS[key] = lock
    return lock


async def _advisory_lock(db: AsyncSession, project_id: UUID, year: int, section: str) -> None:
    """章节级 advisory 锁；与 note_section_write_kernel 同一命名空间与 key（spec
    note-formula-disclosure-chain-closure R3）。

    🔴 历史上本函数用独立 key ``note_formula:{pid}:{year}:{section}`` + 无 namespace 的
    ``hashtextextended``，与 write_kernel 的 ``note_section:{pid}:{year}:{section}``
    （namespace 0x6E6F7465）互不可见 —— 公式执行器与底稿同步/用户编辑三把锁各锁各的，
    ``UPDATE disclosure_notes`` 结构性死锁（真库 25 次 failed 全是它）。统一进 write_kernel
    的锁命名空间后，所有附注写者在同一把 advisory 上串行，锁序铁律 = 先 kernel advisory
    → 再行锁 → 再写。
    """
    from app.services.disclosure.note_section_write_kernel import _ADVISORY_NAMESPACE

    if _dialect_name(db) != "postgresql":
        return
    key = f"note_section:{project_id}:{year}:{section}"
    await db.execute(
        sa.text("SELECT pg_advisory_xact_lock(:ns, hashtext(:key))"),
        {"ns": _ADVISORY_NAMESPACE, "key": key},
    )


async def record_run_failure(
    *,
    project_id: UUID,
    year: int,
    note_section: str,
    trigger: str,
    triggered_by: UUID | None,
    error: BaseException,
    superseded_run_id: UUID | None = None,
) -> bool:
    """在独立会话里记一条失败运行记录，使调用方回滚后仍查得到；返回是否写成功。

    与 ``formula_push.persistence.record_failure`` 同形，差别只在这里**必须另开会话**：
    推送那条路径由 ``execute_and_commit`` 先 ``rollback`` 再复用同一 session 留痕，而附注执行器
    运行在调用方事务内、无权替调用方决定回滚（调用方可能持有自己的保存点或已提交的部分工作）。

    🔴 留痕失败绝不掩盖原异常：本函数自身吞掉所有异常并只记日志，由调用方继续 ``raise`` 原异常
    （验收标准 R4.2）。返回值仅供测试与诊断，调用方不据此改变控制流。
    """
    from app.core.database import async_session
    from app.models.note_formula_models import NoteFormulaRun

    now = datetime.now(timezone.utc)
    summary = f"{type(error).__name__}: {error}"
    if superseded_run_id is not None:
        summary = f"{summary}（原运行记录 {superseded_run_id} 随调用方事务回滚）"
    try:
        async with async_session() as session:
            if not await table_available(session, "note_formula_run"):
                return False
            session.add(NoteFormulaRun(
                project_id=project_id, year=year, note_section=note_section,
                trigger=trigger, triggered_by=triggered_by,
                status="failed", failed_count=1,
                started_at=now, finished_at=now,
                error_summary=summary[:4000],
            ))
            await session.commit()
        return True
    except Exception:  # noqa: BLE001 — 留痕是尽力而为，不能替换掉原始失败
        logger.exception(
            "附注公式失败留痕写入失败 project=%s year=%s section=%s",
            project_id, year, note_section,
        )
        return False


async def execute_with_run(
    body: Callable[..., Awaitable[dict[str, Any]]],
    db: AsyncSession,
    project_id: UUID,
    year: int,
    note_section: str,
    *,
    affected_addr_ids: set[str] | None,
    cross_data: dict[str, Any] | None,
    regenerate: bool,
    triggered_by: UUID | None,
    trigger: str,
) -> dict[str, Any]:
    """按章节加 fence，并在调用方事务内登记可查询运行记录。"""
    from app.models.note_formula_models import NoteFormulaRun

    async with _note_run_lock(project_id, year, note_section):
        await _advisory_lock(db, project_id, year, note_section)
        run = None
        if await table_available(db, "note_formula_run"):
            run = NoteFormulaRun(
                project_id=project_id, year=year, note_section=note_section,
                trigger=trigger, triggered_by=triggered_by,
                started_at=datetime.now(timezone.utc),
            )
            db.add(run)
            await db.flush()
        try:
            result = await body(
                db, project_id, year, note_section,
                affected_addr_ids=affected_addr_ids,
                cross_data=cross_data,
                regenerate=regenerate,
                provenance_run_id=run.id if run is not None else None,
                provenance_computed_by=triggered_by,
            )
        except Exception as exc:
            # 🔴 失败留痕必须走**独立会话**：本函数运行在调用方事务内，异常上抛后调用方会回滚，
            # 原事务里那条 run 随之消失 —— 这正是真库 `note_formula_run` 里 failed 恒为 0 的原因
            # （2,460 次运行 partial 1,734 / succeeded 726 / failed 0），"为什么算不出来"查无实据。
            # 同时**不在原事务上再做任何写操作**：PG 上异常往往已使事务 aborted，此时 flush /
            # delete 会二次报错并掩盖原异常。原事务那条 run 的归宿交给调用方 —— 回滚即消失（常见），
            # 提交则以 `running` 留存（语义 = 开始了没正常收尾，不计入 failed 统计）。
            # 与公式推送 `formula_push/persistence.record_failure` 同形（spec
            # formula-explainability-and-operability-closure R4 / ADR-FEO-03）。
            await record_run_failure(
                project_id=project_id, year=year, note_section=note_section,
                trigger=trigger, triggered_by=triggered_by, error=exc,
                superseded_run_id=run.id if run is not None else None,
            )
            raise
        if run is None:
            return result
        rows = result.get("results") or []
        run.executed_count = int(result.get("executed") or 0)
        run.updated_count = int(result.get("updated") or 0)
        # spec note-formula-disclosure-chain-closure R2：失败口径分层。
        # failed_count 只计真缺陷（执行异常 / 死锁 / 回填失败 / 未知原因跳过）；
        # 设计性跳过（_DESIGN_SKIPPED_* 枚举）计 skipped_count，不再混入失败。
        # 重药安徽真库 36623 个「失败」单元大半是设计性不产出（投影空行 / 行超界 /
        # 循环引用 / 空行不算比例 / 审核类不回填），与真缺陷混在一起无法治理。
        failed = skipped = 0
        failed_items: list[dict[str, Any]] = []
        for item in rows:
            status = item.get("status")
            if status in {"failed", "error"}:
                failed += 1
                _append_failed_item(failed_items, item, status)
            elif status == "skipped":
                reason = str(item.get("reason") or "")
                if reason in _DESIGN_SKIPPED_REASONS or _is_design_skip_reason(reason):
                    skipped += 1
                else:
                    failed += 1  # 未知原因保守计失败
                    _append_failed_item(failed_items, item, status)
            elif status == "skipped_manual":
                # 「当前值不是本执行器上次写入值，按人工值保留」是设计性保护，不是缺陷
                skipped += 1
        run.failed_count = failed
        run.skipped_count = skipped
        details = failed_details_payload(failed_items, failed)
        # 可选诊断列：V294 未落库时赋值会让 flush 报 UndefinedColumn、整节公式执行失败（R2.3）
        if details is not None and await run_column_available(db, "failed_details"):
            run.failed_details = details
        run.status = "partial" if run.failed_count else "succeeded"
        run.finished_at = datetime.now(timezone.utc)
        await db.flush()
        result["run_id"] = str(run.id)
        result["skipped"] = skipped
        return result


class NoteProvenanceRecorder:
    """把执行器各分支的来源写入收口成一个调用，避免分支复制信封构造。"""

    def __init__(
        self, provenance: dict[str, Any] | None, *, note_section: str,
        effective_slots: dict[str, Any], run_id: UUID | None, computed_by: UUID | None,
    ) -> None:
        self.provenance = provenance
        self.note_section = note_section
        self.effective_slots = effective_slots
        self.run_id = run_id
        self.computed_by = computed_by

    @property
    def active(self) -> bool:
        return self.provenance is not None and self.run_id is not None

    def record(
        self, *, key: str, formula_def: dict[str, Any], addr_id: str,
        value: Any, status: str, error_code: str | None, inputs: list[Any],
        value_state: str, applied: bool,
    ) -> bool:
        if not self.active:
            return False
        attempt = make_note_attempt(
            note_section=self.note_section, key=key, formula_def=formula_def,
            effective_slots=self.effective_slots, run_id=self.run_id,
            computed_by=self.computed_by, value=value, status=status,
            error_code=error_code, inputs=inputs,
        )
        save_note_final_provenance(
            self.provenance, addr_id, attempt, value_state=value_state, applied=applied,
        )
        return True


#: 公式运行写进 table_data 的服务端伴生字段：编辑器保存的载荷没带它们时沿用库里的
SERVER_OWNED_SIDECARS: tuple[str, ...] = ("_formula_provenance", "_formula_last_values")


def replace_keeping_server_sidecars(workspace: dict[str, Any], incoming: dict[str, Any]) -> None:
    """整体换成编辑器载荷，但载荷里没有的服务端伴生字段（来源信封 / 末次公式值）沿用原值。"""
    kept = {key: workspace[key] for key in SERVER_OWNED_SIDECARS if key in workspace}
    workspace.clear()
    workspace.update(incoming)
    for key, value in kept.items():
        workspace.setdefault(key, copy.deepcopy(value))
