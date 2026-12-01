"""公式全局设置 / 本项目适配 / 待确认 / 应用到其他（spec formula-global-settings-sync，design §10）。

权限（R11.1）：读全局 = 登录；读项目有效定义与待确认 = 项目 readonly；写本项目、处理待确认、应用到指定项目
= 每个目标项目 edit；写全局 / 发布 / 设为全局 / 审核候选 = admin。拒绝时零写入、零事件（R11.2）。
发布记录 = 登录，结果按查看人过滤（spec formula-hub-integrity-closure 需求 7.4，ADR-FHIC-20）。
服务层只 flush，这里 commit 之后才发变更事件（R8.1）。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access
from app.models.core import User
from app.services.formula_settings import apply_ops, project_ops
from app.services.formula_settings.definitions import DOMAINS, UnknownDomain, get_spec
from app.services.formula_settings.effective import effective_slots, upstream_records
from app.services.formula_settings.engine import Decisions
from app.services.formula_settings.errors import FormulaSettingError
from app.services.formula_settings.pending import item_to_dict, list_pending
from app.services.formula_settings.projects import VALID_STANDARDS, get_project
from app.services.formula_settings.outbox import record_changes, publish_pending
from app.services.formula_settings.publish import list_publishes, preview_global, publish_global
from app.services.formula_settings.stores import get_store
from app.services.formula_settings.template_access import Viewer

router = APIRouter(prefix="/api/formula-settings", tags=["formula-settings"])
project_router = APIRouter(prefix="/api/projects/{project_id}/formula-settings", tags=["formula-settings"])

from app.services.formula_settings.consumers import READER_ENTRIES, wired_domains as _wired_domains

#: 运行时缓存（进程内不变）
_WIRED_CACHE: set[str] | None = None


def _wired_set() -> set[str]:
    global _WIRED_CACHE  # noqa: PLW0603
    if _WIRED_CACHE is None:
        _WIRED_CACHE = _wired_domains()
    return _WIRED_CACHE
#: 界面默认选第一个作用范围：常用准则在前，enterprise 只是「项目配置不在合法集合」时的兜底口径，放最后
_STANDARD_ORDER = ["soe_standalone", "soe_consolidated", "listed_standalone", "listed_consolidated", "enterprise"]
_SCOPE_OPTIONS = {
    "standard": _STANDARD_ORDER,
    "template_type": ["soe", "listed"],
    "consolidated_template_type": ["soe", "listed"],
    "any": ["*"],
}
_SCOPE_LABELS = {
    "soe_standalone": "国企单体", "soe_consolidated": "国企合并", "listed_standalone": "上市单体",
    "listed_consolidated": "上市合并", "enterprise": "企业会计准则（通用）", "soe": "国企版", "listed": "上市版",
    "*": "全部（通用）",
}


# ── 请求体 ────────────────────────────────────────────────────────────────────


class ChangeIn(BaseModel):
    slot_key: str = Field(min_length=1, max_length=300)
    definition: dict[str, Any] | None = None
    expected_version: int | None = None
    label: str = Field("", max_length=300)
    structure: dict[str, Any] | None = None


class DecisionsIn(BaseModel):
    project_choices: dict[str, Literal["apply", "defer"]] = Field(default_factory=dict)
    conflict_choices: dict[str, Literal["adopt", "keep", "ask"]] = Field(default_factory=dict)
    default_conflict: Literal["adopt", "keep", "ask"] = "ask"

    def to_decisions(self) -> Decisions:
        return Decisions.parse(self.model_dump())


class PreviewBody(BaseModel):
    scope: str = Field(min_length=1, max_length=40)
    changes: list[ChangeIn] = Field(min_length=1, max_length=2000)


class PublishBody(PreviewBody):
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    request_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class OverrideItem(BaseModel):
    slot_key: str = Field(min_length=1, max_length=300)
    definition: dict[str, Any]
    expected_version: int | None = None
    label: str = Field("", max_length=300)
    structure: dict[str, Any] | None = None


class OverridesBody(BaseModel):
    items: list[OverrideItem] = Field(min_length=1, max_length=2000)


class ResolutionIn(BaseModel):
    item_id: str = Field(min_length=1, max_length=64)
    choice: Literal["adopt", "keep", "custom"]
    #: 列表给出的修订号（ADR-FHIC-11）：缺失由服务层判 428（这里设必填会变成 422），与当前不等 409
    revision: int | None = Field(None, ge=1)
    custom_definition: dict[str, Any] | None = None


class ResolveBody(BaseModel):
    resolutions: list[ResolutionIn] = Field(min_length=1, max_length=2000)


class ApplyBody(BaseModel):
    target: Literal["global", "candidate", "projects"]
    slot_keys: list[str] = Field(min_length=1, max_length=2000)
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    request_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class ReviewBody(BaseModel):
    approve: bool
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    note: str | None = Field(None, max_length=2000)


# ── 公共 ──────────────────────────────────────────────────────────────────────


def _is_admin(user: User) -> bool:
    from app.services.formula_settings.permissions import can_edit_global
    return can_edit_global(user)


def _require_admin(user: User) -> None:
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail={
            "error_code": "FORMULA_SETTING_FORBIDDEN", "message": "全局公式设置仅管理员可修改"})


def _domain(domain: str) -> str:
    try:
        get_spec(domain)
    except UnknownDomain:
        raise HTTPException(status_code=404, detail={
            "error_code": "FORMULA_SETTING_DOMAIN_UNKNOWN", "message": f"公式域不存在：{domain}"}) from None
    return domain


def _http(exc: FormulaSettingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.to_detail())


async def _run(db: AsyncSession, coro):
    """执行服务调用：业务错误回滚并转 HTTP；成功则 commit。"""
    try:
        result = await coro
    except FormulaSettingError as exc:
        await db.rollback()
        raise _http(exc) from None
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"error_code": "FORMULA_SETTING_INVALID",
                                                     "message": str(exc)}) from None
    return result


async def _emit(db: AsyncSession, result: dict[str, Any], *, domain: str, source: str) -> None:
    await record_changes(db, events=result.get("events") or [], domain=domain, source=source,
                         publish_id=result.get("publish_id"))
    await db.commit()
    await publish_pending(db)


def _public_result(result: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in result.items() if k != "events"} | {
        "changed_project_count": len(result.get("events") or [])}


# ── 全局 ──────────────────────────────────────────────────────────────────────


@router.get("/domains")
async def list_domains(current_user: User = Depends(get_current_user)):
    wired = _wired_set()
    domains_out = []
    for s in DOMAINS.values():
        entry = {
            "key": s.key,
            "label": s.label,
            "scope_kind": s.scope_kind,
            "wired": s.key in wired,
            "scopes": [{"value": v, "label": _SCOPE_LABELS.get(v, v)} for v in (
                _SCOPE_OPTIONS[s.scope_kind] + (["*"] if s.key == "cross_check" else []))],
            "exec_fields": list(s.exec_fields),
            "desc_fields": list(s.desc_fields),
        }
        # 未接入的域附中文说明（需求 15.4）；公式管理节点 / 应用范围弹窗 / 全局设置页原样显示
        # （spec formula-management-repair-closure R3.1）
        if not entry["wired"]:
            entry["wired_reason"] = (
                f"{s.label}目前只保存、不参与计算：还没有任何计算读取这类公式" if not READER_ENTRIES.get(s.key)
                else f"{s.label}目前只保存、不参与计算：读取入口已登记，但还没有计算调用它")
        domains_out.append(entry)
    return {"domains": domains_out, "is_admin": _is_admin(current_user)}


def _parse_publish_cursor(cursor: str | None) -> tuple[Any, uuid.UUID] | None:
    """翻页游标 ``"<published_at ISO>|<id>"`` → ``(datetime, UUID)``；坏游标 400 而不是静默当第一页。

    静默忽略会让「点下一页却又回到第一页」，用户无从判断是没有更多还是参数坏了。
    """
    if not cursor:
        return None
    head, _, tail = cursor.partition("|")
    try:
        return datetime.fromisoformat(head), uuid.UUID(tail)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail={"code": "bad_cursor", "message": "翻页游标格式无效"}) from None


@router.get("/publishes")
async def get_publishes(domain: str | None = Query(None, max_length=32), scope: str | None = Query(None, max_length=40),
                        status: Literal["published", "pending", "rejected"] | None = Query(None),
                        limit: int = Query(50, ge=1, le=200),
                        cursor: str | None = Query(None, max_length=80, description="上一页末条的 next_cursor"),
                        db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """发布记录：任何登录用户可调，结果按查看人过滤并裁掉他项目信息（需求 7.4，ADR-FHIC-20）。

    分页（R7）：游标式。``next_cursor`` 非空表示可能还有更早的记录；为空表示到底了。
    只有本页恰好满 ``limit`` 条、且末条有 ``published_at`` 时才给游标 —— 候选记录
    ``published_at`` 为空，拿不到可比较的游标，这时如实不给（不造一个会漏数据的游标）。
    """
    if domain:
        _domain(domain)
    viewer = await Viewer.load(db, current_user)
    items = await list_publishes(db, viewer=viewer, domain=domain, scope=scope, status=status,
                                 limit=limit, before=_parse_publish_cursor(cursor))
    next_cursor = None
    if len(items) == limit and items[-1].get("published_at"):
        next_cursor = f"{items[-1]['published_at']}|{items[-1]['id']}"
    return {"items": items, "next_cursor": next_cursor}


@router.post("/candidates/{publish_id}/preview")
async def preview_candidate(publish_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    try:
        return await apply_ops.candidate_preview(db, publish_id)
    except FormulaSettingError as exc:
        raise _http(exc) from None


@router.post("/candidates/{publish_id}/review")
async def review_candidate(publish_id: uuid.UUID, body: ReviewBody, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    result = await _run(db, apply_ops.review_candidate(db, publish_id=publish_id, approve=body.approve,
                                                       user_id=current_user.id,
                                                       decisions=body.decisions.to_decisions(), note=body.note))
    domain = (result.get("candidate") or {}).get("domain") or "report"
    if result.pop("custom_presets_changed", False):  # 自定义公式预设：本进程缓存立即刷新
        from app.services.formula_settings.custom_presets import refresh_cache

        await refresh_cache(db)
    await _emit(db, result, domain=domain, source="candidate")
    return _public_result(result)


@router.get("/{domain}/global")
async def get_global(domain: str, scope: str = Query(..., min_length=1, max_length=40),
                     db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    _domain(domain)
    records = await upstream_records(db, get_store(domain), scope)
    return {"domain": domain, "scope": scope, "can_edit": _is_admin(current_user), "slots": [
        {"slot_key": k, "label": r.label, "layer": r.layer or "global", "definition": _plain(r.definition),
         "version": r.version if r.layer != "preset" else None, "structure": r.structure}
        for k, r in sorted(records.items())]}


def _plain(d: dict | None) -> dict | None:
    return None if d is None else {k: v for k, v in d.items() if k != "_structure"}


@router.post("/{domain}/global/preview")
async def preview(domain: str, body: PreviewBody, db: AsyncSession = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    _domain(domain)
    try:
        return await preview_global(db, domain=domain, scope=body.scope,
                                    changes=[c.model_dump() for c in body.changes])
    except FormulaSettingError as exc:
        raise _http(exc) from None


@router.post("/{domain}/global/publish")
async def publish(domain: str, body: PublishBody, db: AsyncSession = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    _domain(domain)
    result = await _run(db, publish_global(
        db, domain=domain, scope=body.scope, changes=[c.model_dump() for c in body.changes],
        user_id=current_user.id, decisions=body.decisions.to_decisions(), request_id=body.request_id,
        source="global_edit", note=body.note))
    await _emit(db, result, domain=domain, source="global_edit")
    return _public_result(result)


# ── 项目 ──────────────────────────────────────────────────────────────────────


@project_router.get("/pending")
async def get_pending(project_id: uuid.UUID, domain: str | None = Query(None, max_length=32),
                      db: AsyncSession = Depends(get_db),
                      current_user: User = Depends(require_project_access("readonly"))):
    if domain:
        _domain(domain)
    items = [item_to_dict(i) for i in await list_pending(db, project_id, domain)]
    return {"project_id": str(project_id), "count": len(items), "items": items}


@project_router.get("/propagation")
async def get_propagation(project_id: uuid.UUID, year: int | None = Query(None, ge=1900, le=9999),
                          domain: str | None = Query(None, max_length=32),
                          publish_token: str | None = Query(None, min_length=1, max_length=200),
                          outbox_id: uuid.UUID | None = Query(None), db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(require_project_access("readonly"))):
    """项目级只读：派发状态与业务回执分开，可按年度、域或耐久事件身份精确查询。"""
    from app.services.formula_settings.propagation_status import propagation_status

    if domain is not None:
        _domain(domain)
    return await propagation_status(db, project_id, year=year, domain=domain,
                                    publish_token=publish_token, outbox_id=outbox_id)


@project_router.post("/pending/resolve")
async def resolve(project_id: uuid.UUID, body: ResolveBody, db: AsyncSession = Depends(get_db),
                  current_user: User = Depends(require_project_access("edit"))):
    """处理待确认：每条回传列表里的 ``revision``；缺 428、已被覆盖或已处理 409，整体回滚（需求 8.2）。"""
    result = await _run(db, project_ops.resolve_items(
        db, project_id=project_id, resolutions=[r.model_dump() for r in body.resolutions], user_id=current_user.id))
    events = result.get("events") or []
    for ev in events:
        await record_changes(db, events=[ev], domain=ev["domain"], source="project_resolve")
    # formula-hub-release-blockers R1.1：必须提交事务并投递传播事件，与 save_overrides / restore_global / apply 一致。
    # 缺少此步时 get_db 不自动提交，resolve_items 的全部写入会在请求结束时回滚。
    await db.commit()
    await publish_pending(db)
    # recalc_domains：有效定义真的变了、会重算的域（全选「保留本项目」时为空 ⇒ 前端不能说「会按新定义重算」）
    return {**{k: v for k, v in result.items() if k != "events"},
            "recalc_domains": sorted({ev["domain"] for ev in events})}


class PropagationRetryBody(BaseModel, extra="forbid"):
    """人工重试请求体（R5.1）：不传 ``outbox_ids`` = 重试本项目全部失败条目。"""

    outbox_ids: list[uuid.UUID] | None = Field(None, max_length=50)


class DeadLetterRequeueBody(BaseModel, extra="forbid"):
    """死信重投请求体（R5.4）：不传 ``dlq_ids`` = 重投本项目全部未处理死信。"""

    dlq_ids: list[uuid.UUID] | None = Field(None, max_length=50)


@project_router.post("/propagation/retry")
async def retry_propagation(project_id: uuid.UUID, body: PropagationRetryBody,
                            db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(require_project_access("edit"))):
    """重投本项目失败的公式联动事件（R5.1~R5.3）。

    走既有唯一派发口；不属于本项目的 ``outbox_id`` 显式拒绝（404），不静默跳过。
    """
    from app.services.formula_settings.propagation_retry import retry_failed

    result = await _run(db, retry_failed(db, project_id, outbox_ids=body.outbox_ids,
                                          user_id=current_user.id))
    await db.commit()
    return result


@project_router.post("/propagation/dead-letters/requeue")
async def requeue_propagation_dead_letters(
    project_id: uuid.UUID, body: DeadLetterRequeueBody, db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """把本项目未处理的公式域死信重新入队（R5.4）；提交后立即投递。"""
    from app.services.formula_settings.propagation_retry import requeue_dead_letters

    result = await _run(db, requeue_dead_letters(db, project_id, dlq_ids=body.dlq_ids,
                                                  user_id=current_user.id))
    await db.commit()
    await publish_pending(db)
    return result


@project_router.get("/apply-targets")
async def apply_targets(project_id: uuid.UUID, domain: str = Query("report", max_length=32),
                        db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(require_project_access("readonly"))):
    """「应用到指定项目」可选的目标：当前用户有 edit 权限、未归档的其他项目（R7.3）。"""
    from app.models.base import PermissionLevel, ProjectStatus
    from app.models.core import Project, ProjectUser

    _domain(domain)
    source = await get_project(db, domain, project_id)
    q = sa.select(Project.id, Project.name).where(Project.is_deleted == sa.false(), Project.id != project_id,
                                                  Project.status != ProjectStatus.archived)
    if not _is_admin(current_user):
        q = q.where(Project.id.in_(sa.select(ProjectUser.project_id).where(
            ProjectUser.user_id == current_user.id, ProjectUser.is_deleted == sa.false(),
            ProjectUser.permission_level == PermissionLevel.edit)))
    rows = (await db.execute(q.order_by(Project.name))).all()
    from app.services.formula_settings.projects import list_projects

    infos = {p.id: p for p in await list_projects(db, domain, ids=[r[0] for r in rows])}
    return {"items": [{"project_id": str(pid), "name": name, "scope": infos[pid].scope if pid in infos else "",
                       "same_scope": source is not None and pid in infos and infos[pid].scope == source.scope}
                      for pid, name in rows if pid in infos]}


@project_router.get("/{domain}/effective")
async def get_effective(project_id: uuid.UUID, domain: str, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(require_project_access("readonly"))):
    _domain(domain)
    project = await get_project(db, domain, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail={"error_code": "FORMULA_SETTING_NOT_FOUND",
                                                     "message": "项目不存在或已删除"})
    slots = await effective_slots(db, domain, project_id, scope=project.scope)
    return {"domain": domain, "project_id": str(project_id), "scope": project.scope, "frozen": project.frozen,
            "can_edit_global": _is_admin(current_user), "slots": [s.to_dict() for s in slots.values()]}


@project_router.put("/{domain}/overrides")
async def save_overrides(project_id: uuid.UUID, domain: str, body: OverridesBody, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(require_project_access("edit"))):
    _domain(domain)
    result = await _run(db, project_ops.save_overrides(
        db, domain=domain, project_id=project_id, items=[i.model_dump() for i in body.items],
        user_id=current_user.id))
    await _emit(db, result, domain=domain, source="project_edit")
    return {k: v for k, v in result.items() if k != "events"}


@project_router.delete("/{domain}/overrides")
async def restore_global(project_id: uuid.UUID, domain: str,
                         slot_key: list[str] = Query(..., min_length=1, max_length=2000),
                         expected_version: list[int] | None = Query(None),
                         db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(require_project_access("edit"))):
    _domain(domain)
    # ADR-FHIC-11：重复 Query 参数按序配对；缺 428、个数不等 422
    if expected_version is None:
        raise HTTPException(status_code=428, detail={
            "error_code": "FORMULA_VERSION_REQUIRED",
            "message": "删除本项目适配必须带版本号，请刷新后重试"})
    if len(expected_version) != len(slot_key):
        raise HTTPException(status_code=422, detail={
            "error_code": "FORMULA_SETTING_INVALID",
            "message": f"expected_version 个数（{len(expected_version)}）与 slot_key 个数（{len(slot_key)}）不一致"})
    result = await _run(db, project_ops.restore_global(db, domain=domain, project_id=project_id,
                                                       slot_keys=slot_key, user_id=current_user.id,
                                                       expected_versions=expected_version))
    await _emit(db, result, domain=domain, source="project_restore")
    return {k: v for k, v in result.items() if k != "events"}


async def _authorize_targets(db: AsyncSession, user: User, project_ids: list[uuid.UUID]) -> None:
    for pid in project_ids:
        try:
            await assert_project_permission(db, user, pid, "edit")
        except HTTPException as exc:
            raise HTTPException(status_code=exc.status_code, detail={
                "error_code": "FORMULA_SETTING_FORBIDDEN", "message": "没有目标项目的编辑权限",
                "project_id": str(pid)}) from None


@project_router.post("/{domain}/apply-preview")
async def apply_preview(project_id: uuid.UUID, domain: str, body: ApplyBody, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(require_project_access("edit"))):
    _domain(domain)
    try:
        if body.target == "global":
            _require_admin(current_user)
            return await apply_ops.promote_preview(db, domain=domain, project_id=project_id,
                                                   slot_keys=body.slot_keys)
        if body.target == "candidate":
            return await apply_ops.promote_preview(db, domain=domain, project_id=project_id,
                                                   slot_keys=body.slot_keys)
        if not body.project_ids:
            raise FormulaSettingError("请选择要应用到的项目")
        await _authorize_targets(db, current_user, body.project_ids)
        return await apply_ops.apply_preview(db, domain=domain, project_id=project_id, slot_keys=body.slot_keys,
                                             target_ids=body.project_ids)
    except FormulaSettingError as exc:
        raise _http(exc) from None


@project_router.post("/{domain}/apply")
async def apply(project_id: uuid.UUID, domain: str, body: ApplyBody, db: AsyncSession = Depends(get_db),
                current_user: User = Depends(require_project_access("edit"))):
    _domain(domain)
    decisions = body.decisions.to_decisions()
    if body.target in ("global", "candidate"):
        if body.target == "global":
            _require_admin(current_user)
        result = await _run(db, apply_ops.promote(
            db, domain=domain, project_id=project_id, slot_keys=body.slot_keys,
            is_admin=body.target == "global", user_id=current_user.id, decisions=decisions,
            request_id=body.request_id, note=body.note))
        await _emit(db, result, domain=domain, source="promote")
        return _public_result(result)
    if not body.project_ids:
        raise HTTPException(status_code=400, detail={"error_code": "FORMULA_SETTING_INVALID",
                                                     "message": "请选择要应用到的项目"})
    await _authorize_targets(db, current_user, body.project_ids)
    result = await _run(db, apply_ops.apply_to_projects(
        db, domain=domain, project_id=project_id, slot_keys=body.slot_keys, target_ids=body.project_ids,
        decisions=decisions, user_id=current_user.id, request_id=body.request_id))
    await _emit(db, result, domain=domain, source="apply_to_projects")
    return _public_result(result)


# ── G 批：公式依赖关系查询 ────────────────────────────────────────────────
# spec: formula-management-ux-improvements · G 批；口径修正见 formula-settings-wiring-closure R3.2


@project_router.get("/dependencies")
async def formula_dependencies(
    project_id: uuid.UUID,
    addr_id: str = Query(..., max_length=300,
                         description="report:{报表类型}:{行次} / {报表类型}:{行次} / 行次 / tb:{科目编码}"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    """一条公式的上游引用与下游被引用（按本项目有效定义精确匹配，只读）。"""
    from app.services.formula_settings.dependencies import DependencyTargetError
    from app.services.formula_settings.dependencies import formula_dependencies as resolve

    try:
        return await resolve(db, project_id, addr_id)
    except DependencyTargetError as exc:
        raise HTTPException(status_code=404, detail={"error_code": "FORMULA_DEPENDENCY_TARGET_NOT_FOUND",
                                                     "message": str(exc)}) from None


# ── P1-4：公式健康度仪表盘统计 ────────────────────────────────────────────────


@project_router.get("/health")
async def formula_health_stats(
    project_id: uuid.UUID,
    year: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    """全项目级公式健康度统计 — 按域分布、异常公式排行、跨域汇总。

    spec: formula-management-enhancements · P1-4
    """
    import sqlalchemy as sa
    from app.models.formula_setting_models import FormulaSetting
    from app.models.wp_optimization_models import CrossCheckResult as CrossCheckResultRow
    from app.services.formula_settings.effective import effective_slots

    result: dict[str, Any] = {"project_id": str(project_id)}

    # ── 报表域：通过 effective_slots 获取本项目有效定义来统计 ──
    # 统计口径：叶子取数行（formula 为空但由 report_engine 按科目映射取数）和标题行
    # 不计入"需要公式"的分母，只有汇总行和校验行才算需要公式。
    try:
        report_slots = await effective_slots(db, "report", project_id)
        report_total = len(report_slots)
        report_with_formula = 0
        report_auto = 0
        report_logic = 0
        report_reason = 0
        needs_formula = 0  # 排除标题行和纯取数行后的"需要公式"行数
        for s in report_slots.values():
            d = s.definition or {}
            f = d.get("formula", "")
            name = s.label or ""
            structure = s.structure or {}
            is_title = name.rstrip().endswith("：") or name.rstrip().endswith(":")
            is_total = structure.get("is_total_row") or any(
                w in name for w in ("合计", "小计", "总计"))
            has_formula = bool(f and f.strip())
            if has_formula:
                report_with_formula += 1
                needs_formula += 1
                cat = d.get("formula_category", "")
                if cat == "auto_calc":
                    report_auto += 1
                elif cat == "logic_check":
                    report_logic += 1
                elif cat == "reasonability":
                    report_reason += 1
            elif is_total or is_title:
                # 合计行应有公式但可能缺，标题行不需要
                if is_total:
                    needs_formula += 1
                # 标题行不计入分母
            else:
                # 叶子取数行（由 report_engine 按科目映射取数，formula 为空是正常的）
                # 不计入"需要公式"分母
                pass
    except Exception:
        report_total = report_with_formula = report_auto = report_logic = report_reason = 0
        needs_formula = 0
    result["report"] = {
        "total": report_total,
        "with_formula": report_with_formula,
        "needs_formula": needs_formula,
        "without_formula": needs_formula - report_with_formula,
        "coverage_percent": round(report_with_formula / needs_formula * 100) if needs_formula else 100,
        "by_category": {"auto_calc": report_auto, "logic_check": report_logic, "reasonability": report_reason},
    }

    # ── 表间审核域 ──
    if year:
        try:
            cross_rows = (await db.execute(
                sa.select(CrossCheckResultRow.rule_id, CrossCheckResultRow.status)
                .where(CrossCheckResultRow.project_id == project_id, CrossCheckResultRow.year == year)
            )).all()
            cross_total = len(cross_rows)
            cross_passed = sum(1 for r in cross_rows if r.status == "passed")
            cross_failed = sum(1 for r in cross_rows if r.status == "failed")
            failed_rules = [{"rule_id": r.rule_id} for r in cross_rows if r.status == "failed"]
            result["cross_check"] = {
                "total": cross_total, "passed": cross_passed, "failed": cross_failed,
                "pass_rate": round(cross_passed / cross_total * 100) if cross_total else 0,
                "failed_rules": failed_rules[:10],
            }
        except Exception:
            result["cross_check"] = None

    # ── 公式设置域（全局+项目，统计各域公式位覆盖情况）──
    setting_rows = (await db.execute(
        sa.select(FormulaSetting.domain, FormulaSetting.layer, sa.func.count().label("cnt"))
        .where(FormulaSetting.project_id == project_id, FormulaSetting.is_deleted == sa.false())
        .group_by(FormulaSetting.domain, FormulaSetting.layer)
    )).all()
    domain_stats: dict[str, dict[str, int]] = {}
    for row in setting_rows:
        d = domain_stats.setdefault(row.domain, {})
        d[row.layer] = row.cnt
    result["settings_by_domain"] = domain_stats

    # ── 公式推送域（如果有年度）──
    if year:
        from app.models.formula_push_models import FormulaPushState
        try:
            push_rows = (await db.execute(
                sa.select(FormulaPushState.state, sa.func.count().label("cnt"))
                .where(FormulaPushState.project_id == project_id, FormulaPushState.year == year)
                .group_by(FormulaPushState.state)
            )).all()
            push_stats = {r.state: r.cnt for r in push_rows}
            result["push"] = {
                "total": sum(push_stats.values()),
                "auto": push_stats.get("auto", 0),
                "manual": push_stats.get("manual", 0),
                "conflict": push_stats.get("conflict", 0),
            }
        except Exception:
            result["push"] = None

    # ── 汇总 ──
    total_formulas = report_with_formula + sum(
        sum(v.values()) for v in domain_stats.values()
    )
    result["total_formulas"] = total_formulas
    result["overall_health"] = result["report"]["coverage_percent"]

    return result


# ── P2-9：底稿公式覆盖率看板 ─────────────────────────────────────────────────


@project_router.get("/formula-coverage")
async def formula_coverage(
    project_id: uuid.UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    """底稿公式覆盖率——按审计循环统计公式推送地址的 auto/manual/conflict 分布。

    spec: formula-management-enhancements · P2-9
    """
    import re
    import sqlalchemy as sa
    from app.models.formula_push_models import FormulaPushState

    try:
        rows = (await db.execute(
            sa.select(FormulaPushState.addr_id, FormulaPushState.rule_id,
                      FormulaPushState.domain, FormulaPushState.state)
            .where(FormulaPushState.project_id == project_id, FormulaPushState.year == year)
        )).all()
    except Exception:
        # 表可能不存在（未跑推送迁移的老项目）或查询失败
        return {"project_id": str(project_id), "year": year, "total": 0, "auto": 0,
                "manual": 0, "conflict": 0, "auto_percent": 0, "by_cycle": {}, "by_domain": {}}

    # 按循环前缀聚合（取 rule_id 的第一个 "." 前的部分作为循环码，如 D1、E1、K1）
    by_cycle: dict[str, dict[str, int]] = {}
    for r in rows:
        prefix = (r.rule_id or "").split(".")[0] if r.rule_id else "other"
        # 归到大循环（取字母部分）
        cycle_match = re.match(r"^([A-Z]+)", prefix)
        cycle = cycle_match.group(1) if cycle_match else "other"
        stats = by_cycle.setdefault(cycle, {"total": 0, "auto": 0, "manual": 0, "conflict": 0})
        stats["total"] += 1
        state = r.state or "auto"
        if state in stats:
            stats[state] += 1

    # 按底稿域 / 附注域分组
    wp_total = sum(1 for r in rows if r.domain == "workpaper")
    note_total = sum(1 for r in rows if r.domain == "note")
    wp_auto = sum(1 for r in rows if r.domain == "workpaper" and r.state == "auto")
    note_auto = sum(1 for r in rows if r.domain == "note" and r.state == "auto")

    total = len(rows)
    auto_total = sum(1 for r in rows if r.state == "auto")
    manual_total = sum(1 for r in rows if r.state == "manual")
    conflict_total = sum(1 for r in rows if r.state == "conflict")

    return {
        "project_id": str(project_id),
        "year": year,
        "total": total,
        "auto": auto_total,
        "manual": manual_total,
        "conflict": conflict_total,
        "auto_percent": round(auto_total / total * 100) if total else 0,
        "by_cycle": dict(sorted(by_cycle.items())),
        "by_domain": {
            "workpaper": {"total": wp_total, "auto": wp_auto, "percent": round(wp_auto / wp_total * 100) if wp_total else 0},
            "note": {"total": note_total, "auto": note_auto, "percent": round(note_auto / note_total * 100) if note_total else 0},
        },
    }
