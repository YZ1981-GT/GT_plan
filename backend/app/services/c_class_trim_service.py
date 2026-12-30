"""C 类一键裁剪：弹窗计划、预览与执行（spec c-class-one-click-trim R2 / R3）。

- 目标集合 T = 弹窗勾选的可改键（锁定键、其他原因已裁的键忽略；子程序表组内其余全裁才随组裁）。
- 表级：T 与现有表级记录求差，新增插行、去掉的软删（记 deleted_by）。
- 整行：一条程序行管的清单键全部在 T 且当前执行 ⇒ 走现有粗裁裁成不适用（理由码 ``c_class_simplified``，同一预览
  凭证、回收站、级联取消、审计轨迹）；本功能裁掉的行有键不在 T ⇒ 恢复执行。其他原因裁掉的行不动。
- ``plan_digest`` = (清单版本, T, 理由, 实际变更：表级增删 + 整行条目) 摘要：预览后勾选、可改范围或现状变了
  （例如另一人先执行了）⇒ 409 重新预览，确认框之外的变更一律不写。摘要不符但现状已经就是目标（同一请求重试、
  或别人刚做了同样的修改）⇒ 没有要写的，按无变化成功返回。
只 flush 不 commit，事务归路由。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.procedure_models import ProcedureInstance, WorkpaperSheetTrim
from app.models.workpaper_models import WorkingPaper, WpIndex
from app.services.audit_logger_enhanced import audit_logger
from app.services.c_class_trim_profile import CYCLES, Profile, account_of_table, is_sheet_code, load_profile
from app.services.procedure_scope_retention import TrimmedScope, lock_project_procedure_scope, normalize_code
from app.services.procedure_task_transition_service import SCOPE_TRIMMED_STATUSES
from app.services.procedure_trim_engine import TrimReasonCode
from app.services.project_classification import SCENARIO_LABELS, ProjectClassification, load_project_classification
from app.services.sheet_trim_state import C_CLASS_SOURCE, clear_trim_caches, load_active_sheet_trims

C_CLASS_REASON_CODE = TrimReasonCode.C_CLASS_SIMPLIFIED.value
SOURCE = C_CLASS_SOURCE
MAX_REASON_LENGTH = 500
PLAN_CHANGED = "c_class_plan_changed"
NOT_ELIGIBLE = "c_class_not_eligible"
PROFILE_UNAVAILABLE = "c_class_profile_unavailable"


@dataclass(frozen=True)
class _Row:
    code: str
    cycle: str
    name: str
    status: str
    reason: str
    reason_code: str | None

    @property
    def trimmed(self) -> bool:
        return self.status in SCOPE_TRIMMED_STATUSES

    @property
    def by_c_class(self) -> bool:
        return self.trimmed and self.reason_code == C_CLASS_REASON_CODE


@dataclass
class _Context:
    profile: Profile
    rows: dict[str, _Row]                 # 程序行编码 → 行（D~N，非自定义）
    trims: dict[str, WorkpaperSheetTrim]  # 活跃表级记录
    owner: dict[str, str]                 # 清单表编码 → 归属程序行编码
    actual: TrimmedScope                  # 按程序行真实状态
    classification: ProjectClassification

    def probe(self, key: str) -> str:
        item = self.profile.items.get(key)
        return item.group[0] if item is not None and item.category == "subprogram" and item.group else key

    def row_lock(self, key: str) -> _Row | None:
        """管这张表的程序行已因其他原因裁掉 ⇒ 该行（这张表在弹窗里锁定，显示原理由）。"""
        row = self.rows.get(self.owner.get(key, ""))
        return row if row is not None and row.trimmed and not row.by_c_class else None

    @property
    def eligible(self) -> bool:
        """未填分类的项目不能按 C 类裁剪（R5）：未填时 ``resolve`` 按 C 组判定，只用于其他模块的默认取值。"""
        c = self.classification
        return not c.defaulted and c.category_group == "C" and not c.is_capital_market

    def eligibility_message(self) -> str:
        c = self.classification
        if c.defaulted:
            return "项目未填写质控业务分类，请先在项目信息里填写 A / B / C 分类，再执行 C 类一键裁剪（撤销不受影响）"
        if c.category_group != "C":
            return f"项目质控业务分类为 {c.category_code or c.category_group} 类，不适用 C 类一键裁剪"
        if c.is_capital_market:
            return "项目属上市 / IPO 等资本市场场景，不适用 C 类一键裁剪"
        return "项目为 C 类（一般审计业务）"


async def _parent_warning(db: AsyncSession, project_id: UUID) -> str | None:
    """上级合并项目为 A 类或资本市场场景 ⇒ 提醒按集团审计指令确认能否简化（不阻断，R5）。"""
    from app.models.core import Project

    parent_id = (await db.execute(
        sa.select(Project.parent_project_id).where(Project.id == project_id))).scalar_one_or_none()
    if parent_id is None:
        return None
    name = (await db.execute(sa.select(Project.name).where(Project.id == parent_id))).scalar_one_or_none()
    parent = await load_project_classification(db, parent_id)
    a_group = not parent.defaulted and parent.category_group == "A"
    if not (a_group or parent.is_capital_market):
        return None
    labels = ([f"{parent.category_code} 类"] if a_group else []) + (
        [SCENARIO_LABELS[parent.scenario]] if parent.scenario in SCENARIO_LABELS and parent.scenario != "normal"
        else ["资本市场场景"] if parent.is_capital_market else [])
    text = "、".join(labels)
    return (f"上级合并项目「{name or parent_id}」为{' ' if text[:1].isascii() else ''}{text}：本企业作为组成部分时，"
            "按 C 类简化前请确认集团审计指令的要求（重要组成部分通常不能简化）")


def _profile() -> Profile:
    try:
        return load_profile()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={
            "error": PROFILE_UNAVAILABLE, "message": f"C 类裁剪清单读取失败：{exc}"}) from exc


async def _load_context(db: AsyncSession, project_id: UUID) -> _Context:
    profile = _profile()
    result = await db.execute(sa.select(
        sa.func.coalesce(ProcedureInstance.wp_code, ProcedureInstance.procedure_code),
        ProcedureInstance.audit_cycle, ProcedureInstance.procedure_name, ProcedureInstance.status,
        ProcedureInstance.skip_reason, ProcedureInstance.suggestion_state,
    ).where(
        ProcedureInstance.project_id == project_id, ProcedureInstance.is_deleted == sa.false(),
        ProcedureInstance.is_custom == sa.false(), ProcedureInstance.audit_cycle.in_(list(CYCLES)),
    ))
    rows: dict[str, _Row] = {}
    for code, cycle, name, status, reason, state in result.all():
        norm = normalize_code(code)
        if norm:
            rows[norm] = _Row(norm, str(cycle or ""), str(name or ""), str(status or "execute").strip().lower(),
                              (reason or "").strip(), (state or {}).get("reason_code") if isinstance(state, dict) else None)
    ownership = TrimmedScope.from_rows((c, "execute") for c in rows)
    ctx = _Context(profile, rows, await load_active_sheet_trims(db, project_id), {},
                   TrimmedScope.from_rows((r.code, r.status) for r in rows.values()),
                   await load_project_classification(db, project_id))
    for key, item in profile.items.items():
        if item.kind == "sheet" and (verdict := ownership.decided_by(ctx.probe(key))) is not None:
            ctx.owner[key] = verdict[0]
    return ctx


def _target(ctx: _Context, requested: list[str]) -> set[str]:
    allowed = {k for k, item in ctx.profile.items.items() if not item.locked and ctx.row_lock(k) is None}
    target = {str(k).strip() for k in requested} & allowed
    # 子程序表属锁定分类，请求里带了也进不来，只在组内其余表全部进目标时随组加入（组内不嵌套子程序表）
    return target | {k for k, item in ctx.profile.items.items()
                     if item.category == "subprogram" and item.group and all(g in target for g in item.group)}


@dataclass
class _Plan:
    target: set[str]
    add: list[str]
    remove: list[str]
    trim_rows: list[_Row]
    restore_rows: list[_Row]
    reason: str
    digest: str = ""

    @property
    def unchanged(self) -> bool:
        return not (self.add or self.remove or self.trim_rows or self.restore_rows)

    def sign(self, profile: Profile) -> None:
        """摘要含实际变更：预览后现状变了（如另一人先执行），即使勾选相同也对不上，执行时 409。"""
        payload = json.dumps({
            "version": profile.version, "keys": sorted(self.target), "reason": self.reason,
            "add": self.add, "remove": self.remove,
            "trim_rows": [r.code for r in self.trim_rows], "restore_rows": [r.code for r in self.restore_rows],
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def entries(self) -> list[dict]:
        """现有粗裁的 canonical scope 条目（与程序裁剪页保存同一格式）。"""
        out = [{"kind": "scope", "cycle": r.cycle, "wp_index_code": r.code, "target_status": "not_applicable",
                "skip_reason": self.reason, "reason_code": C_CLASS_REASON_CODE} for r in self.trim_rows]
        out += [{"kind": "scope", "cycle": r.cycle, "wp_index_code": r.code, "target_status": "execute"}
                for r in self.restore_rows]
        return out


def _build_plan(ctx: _Context, requested: list[str], reason: str) -> _Plan:
    target = _target(ctx, requested)
    reason = str(reason or "").strip()
    if len(reason) > MAX_REASON_LENGTH:
        raise HTTPException(status_code=422, detail=f"裁剪理由不能超过 {MAX_REASON_LENGTH} 字")
    current = set(ctx.trims)
    owned: dict[str, list[str]] = {}
    for key, code in ctx.owner.items():
        owned.setdefault(code, []).append(key)
    trim_rows: list[_Row] = []
    restore_rows: list[_Row] = []
    for code in sorted(owned):
        row = ctx.rows.get(code)
        if row is None:
            continue
        full = all(k in target for k in owned[code])
        if full and not row.trimmed:
            trim_rows.append(row)
        elif not full and row.by_c_class:
            restore_rows.append(row)
    plan = _Plan(target, sorted(target - current), sorted(current - target), trim_rows, restore_rows, reason)
    plan.sign(ctx.profile)
    if (plan.add or plan.trim_rows) and not reason:
        raise HTTPException(status_code=422, detail="裁剪理由不能为空")
    if (plan.add or plan.trim_rows) and not ctx.eligible:
        raise HTTPException(status_code=409, detail={"error": NOT_ELIGIBLE, "message": ctx.eligibility_message()})
    return plan


def _split_kinds(ctx: _Context, keys: list[str]) -> tuple[list[str], list[str]]:
    sheets = [k for k in keys if is_sheet_code(k)]
    return sheets, [k for k in keys if not is_sheet_code(k)]


def _plan_summary(ctx: _Context, plan: _Plan) -> dict:
    add_sheets, add_rows = _split_kinds(ctx, plan.add)
    remove_sheets, remove_rows = _split_kinds(ctx, plan.remove)
    return {
        "plan_digest": plan.digest,
        "sheets_to_trim": add_sheets, "sheets_to_restore": remove_sheets,
        "program_rows_to_trim": add_rows, "program_rows_to_restore": remove_rows,
        "rows_to_trim": [{"code": r.code, "cycle": r.cycle, "name": r.name} for r in plan.trim_rows],
        "rows_to_restore": [{"code": r.code, "cycle": r.cycle, "name": r.name} for r in plan.restore_rows],
        "unchanged": plan.unchanged,
    }


_EMPTY_RECYCLE = {"to_recycle": [], "substantive": [], "to_restore": [], "to_reopen_tasks": 0}


async def preview(db: AsyncSession, project_id: UUID, *, actor_user_id: UUID, trim_keys: list[str], reason: str) -> dict:
    """预览：算目标与整行条目；有整行条目时建现有粗裁的一次性凭证（只 flush）。"""
    from app.services.procedure_trim_service import ProcedureTrimService

    ctx = await _load_context(db, project_id)
    plan = _build_plan(ctx, trim_keys, reason)
    out = {**_plan_summary(ctx, plan), "preview_id": None, "recycle_preview": dict(_EMPTY_RECYCLE)}
    if plan.entries():
        coarse = await ProcedureTrimService(db).preview_scheme(project_id, actor_user_id=actor_user_id,
                                                               entries=plan.entries())
        out["preview_id"] = coarse["preview_id"]
        out["recycle_preview"] = coarse.get("recycle_preview") or dict(_EMPTY_RECYCLE)
        out["conflicts"] = coarse.get("conflicts") or []
    return out


async def apply(
    db: AsyncSession, project_id: UUID, *, actor_user_id: UUID, trim_keys: list[str], reason: str, plan_digest: str,
    preview_id: UUID | None, request_id: str, confirm_substantive_recycle: bool = False,
) -> dict:
    """执行：重算计划核对摘要 → 整行部分走现有粗裁（消费凭证）→ 写表级增删；同一事务、只 flush。"""
    from app.services.procedure_trim_service import ProcedureTrimService

    await lock_project_procedure_scope(db, project_id)
    ctx = await _load_context(db, project_id)
    plan = _build_plan(ctx, trim_keys, reason)
    if plan.digest != str(plan_digest or ""):
        if not plan.unchanged:
            raise HTTPException(status_code=409, detail={
                "error": PLAN_CHANGED, "message": "勾选或项目数据已变化（可能有其他人刚执行过），请重新预览"})
        return _apply_result(ctx, plan, {})  # 现状已是目标：同一请求重试，或别人刚做了同样的修改
    coarse: dict = {}
    if plan.entries():
        if preview_id is None:
            raise HTTPException(status_code=409, detail={"error": PLAN_CHANGED, "message": "程序行状态已变化，请重新预览"})
        coarse = await ProcedureTrimService(db).apply_scheme(
            project_id, actor_user_id=actor_user_id, preview_id=preview_id, request_id=request_id,
            entries=plan.entries(), confirm_substantive_recycle=confirm_substantive_recycle)
    now = datetime.now(timezone.utc)
    for key in plan.add:
        item = ctx.profile.items[key]
        db.add(WorkpaperSheetTrim(
            project_id=project_id, trim_key=key, kind=item.kind, account_code=item.account, reason=plan.reason,
            reason_code=C_CLASS_REASON_CODE, source=SOURCE, profile_version=ctx.profile.version,
            created_by=actor_user_id))
    for key in plan.remove:
        record = ctx.trims[key]
        record.is_deleted, record.deleted_at, record.deleted_by = True, now, actor_user_id
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail={
            "error": PLAN_CHANGED, "message": "其他人同时修改了 C 类裁剪，请重新预览"}) from exc
    clear_trim_caches(db)  # 同一会话里之后的渲染与整张底稿判定按新记录
    if not plan.unchanged:
        await _log_apply(project_id, actor_user_id, ctx.profile, plan, request_id)
    return _apply_result(ctx, plan, coarse)


def _apply_result(ctx: _Context, plan: _Plan, coarse: dict) -> dict:
    add_sheets, add_rows = _split_kinds(ctx, plan.add)
    remove_sheets, remove_rows = _split_kinds(ctx, plan.remove)
    return {
        "sheets_trimmed": len(add_sheets), "sheets_restored": len(remove_sheets),
        "program_rows_trimmed": len(add_rows), "program_rows_restored": len(remove_rows),
        "rows_trimmed": [r.code for r in plan.trim_rows], "rows_restored": [r.code for r in plan.restore_rows],
        "recycled_codes": coarse.get("recycled_codes") or [], "restored_codes": coarse.get("restored_codes") or [],
        "active_count": len(plan.target),
    }


ACTION_APPLIED = "project.c_class_trim_applied"


async def _log_apply(project_id: UUID, actor_user_id: UUID, profile: Profile, plan: _Plan, request_id: str) -> None:
    """统一操作日志（与程序表逐行裁剪同一出口）：裁 / 恢复了哪些表与程序行。写不进去只告警，不影响执行。"""
    try:
        await audit_logger.log_action(
            user_id=actor_user_id, action=ACTION_APPLIED, object_type="project", object_id=project_id,
            project_id=project_id, request_id=request_id,
            details={
                "trimmed_keys": plan.add, "restored_keys": plan.remove,
                "rows_trimmed": [r.code for r in plan.trim_rows], "rows_restored": [r.code for r in plan.restore_rows],
                "reason": plan.reason, "reason_code": C_CLASS_REASON_CODE, "profile_version": profile.version,
            })
    except Exception as exc:  # noqa: BLE001 — 日志是旁路，失败不回滚裁剪
        import logging

        logging.getLogger(__name__).warning("C 类裁剪操作日志写入失败 project=%s: %s", project_id, exc)


def _lock_reason(ctx: _Context, key: str) -> str | None:
    item = ctx.profile.items.get(key)
    if item is None:
        return "固定保留"
    if (row := ctx.row_lock(key)) is not None:
        return f"已在程序裁剪页随程序行 {row.code} 裁剪：{row.reason or '未填写理由'}"
    if item.category == "subprogram":
        return "随组处理：组内其余表全部裁剪时一起裁剪"
    return "固定保留" if item.locked else None


async def _generated_accounts(db: AsyncSession, project_id: UUID) -> set[str]:
    """本项目生成了底稿（未删除、未进回收站）的科目：D2-6 → D2、I1A → I1、K10-1 → K10。"""
    stmt = sa.select(WpIndex.wp_code).join(WorkingPaper, WorkingPaper.wp_index_id == WpIndex.id).where(
        WorkingPaper.project_id == project_id, WorkingPaper.is_deleted == sa.false(), WpIndex.is_deleted == sa.false())
    codes = (await db.execute(stmt)).scalars().all()
    return {account_of_table(c) for c in codes} - {""}


async def status_view(db: AsyncSession, project_id: UUID) -> dict:
    """只读：项目有没有生效的 C 类一键裁剪（有 ⇒ 程序裁剪页已裁剪的行默认隐藏，R4.5）。"""
    active = (await db.execute(sa.select(sa.exists().where(
        WorkpaperSheetTrim.project_id == project_id, WorkpaperSheetTrim.is_deleted == sa.false(),
        WorkpaperSheetTrim.source == SOURCE)))).scalar()
    return {"active": bool(active)}


async def plan_view(db: AsyncSession, project_id: UUID) -> dict:
    """弹窗数据：分类与资格、默认理由、已执行情况、按循环 / 科目的表与程序行及当前状态（含科目是否已生成底稿）。"""
    from app.services.c_class_trim_hints import load_trim_hints

    ctx = await _load_context(db, project_id)
    generated = await _generated_accounts(db, project_id)
    hints = await load_trim_hints(db, project_id)
    by_cycle: dict[str, list[dict]] = {}
    for account in ctx.profile.accounts:
        sheets = []
        for sheet in account.get("sheets") or []:
            key = sheet["key"]
            item = ctx.profile.items.get(key)
            active = key in ctx.trims
            coarse = item is not None and ctx.actual.is_trimmed(ctx.probe(key))
            lock = _lock_reason(ctx, key)
            # 按项目数据建议保留的表（R4）默认不裁；锁定的表不受建议影响
            keep_hint = hints.keep.get(key) if hints is not None and lock is None else None
            sheets.append({
                "key": key, "names": sheet.get("names") or [], "category": sheet["category"],
                "category_label": ctx.profile.category_label(sheet["category"]), "note": sheet.get("note") or "",
                "default_trim": bool(item and item.trim) and keep_hint is None, "keep_hint": keep_hint,
                "trimmed": active or coarse, "recorded": active,
                "locked": lock is not None, "lock_reason": lock, "owner_row": ctx.owner.get(key),
                "group": list(item.group) if item else [],
            })
        rows = [{"key": r["key"], "table": r["table"], "seq": r["seq"], "content": r.get("content") or "",
                 "note": r.get("note") or "", "default_trim": bool(r.get("trim")), "trimmed": r["key"] in ctx.trims,
                 "recorded": r["key"] in ctx.trims, "locked": False, "lock_reason": None}
                for r in account.get("program_rows") or []]
        by_cycle.setdefault(account["cycle"], []).append(
            {"code": account["code"], "name": account["name"], "generated": account["code"] in generated,
             "all_zero": hints.all_zero.get(account["code"]) if hints is not None else None,
             "sheets": sheets, "program_rows": rows})
    created = [t.created_at for t in ctx.trims.values() if t.created_at is not None]
    return {
        "classification": {
            "category": ctx.classification.category_group, "category_code": ctx.classification.category_code,
            "defaulted": ctx.classification.defaulted, "eligible": ctx.eligible,
            "message": ctx.eligibility_message(),
            "parent_warning": await _parent_warning(db, project_id),
        },
        "hints": {"available": hints is not None, "notes": list(hints.notes) if hints is not None else []},
        "profile_version": ctx.profile.version,
        "default_reason": ctx.profile.default_reason,
        "categories": ctx.profile.raw.get("categories") or {},
        "applied": {
            "count": len(ctx.trims),
            "sheet_count": sum(1 for k in ctx.trims if is_sheet_code(k)),
            "program_row_count": sum(1 for k in ctx.trims if not is_sheet_code(k)),
            "last_applied_at": max(created).isoformat() if created else None,
            "c_class_rows": sorted(r.code for r in ctx.rows.values() if r.by_c_class),
        },
        "cycles": [{"code": c, "accounts": by_cycle[c]} for c in CYCLES if c in by_cycle],
    }
