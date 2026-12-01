"""公式模板（R13，design §16.4）。

权限：列表 / 详情 / 版本 = 可见即可（不可见按不存在 404）；订阅者、改名、删除、发布新版本、保留模板 = 所有者或 admin；
创建事务所模板 = admin，项目组 / 集团模板 = 所属项目 edit；从项目保存 = 来源项目 readonly；
设为全局 = admin（其他可见者 = 提交全局候选）；订阅 / 退订 = 目标项目 edit。
服务层只 flush，这里 commit 之后才发变更事件。模板操作只写模板层与本项目层，绝不写全局行（全局只经发布）。
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access
from app.models.core import User
from app.models.formula_setting_models import FormulaTemplate, FormulaTemplateSubscription
from app.routers.formula_settings import DecisionsIn, _http, _public_result, _run
from app.services.formula_settings import template_service as svc
from app.services.formula_settings import template_sync as sync
from app.services.formula_settings.errors import (
    Forbidden, FormulaSettingError, VersionConflict, VersionRequired,
)
from app.services.formula_settings.outbox import record_changes, publish_pending
from app.services.formula_settings.template_access import Viewer, get_managed, get_visible, list_visible

router = APIRouter(prefix="/api/formula-templates", tags=["formula-templates"])
project_router = APIRouter(prefix="/api/projects/{project_id}/formula-templates", tags=["formula-templates"])


class ManualItem(BaseModel):
    domain: str = Field(min_length=1, max_length=32)
    slot_key: str = Field(min_length=1, max_length=300)
    definition: dict[str, Any]
    label: str = Field("", max_length=300)


class CreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    share_scope: Literal["personal", "team", "group", "firm"] = "personal"
    owner_project_id: uuid.UUID | None = None
    applicable_scope: str = Field("", max_length=40)
    source: Literal["project", "global", "manual"]
    source_project_id: uuid.UUID | None = None
    domains: list[str] = Field(default_factory=list, max_length=10)
    slot_keys: dict[str, list[str]] | None = None
    items: list[ManualItem] = Field(default_factory=list, max_length=5000)
    note: str | None = Field(None, max_length=2000)


class UpdateBody(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    share_scope: Literal["personal", "team", "group", "firm"] | None = None
    owner_project_id: uuid.UUID | None = None
    applicable_scope: str | None = Field(None, max_length=40)


class TemplateChange(BaseModel):
    domain: str = Field(min_length=1, max_length=32)
    slot_key: str = Field(min_length=1, max_length=300)
    definition: dict[str, Any] | None = None


class PublishBody(BaseModel):
    expected_version: int | None = None
    preview_fingerprint: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    changes: list[TemplateChange] = Field(min_length=1, max_length=5000)
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    request_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class RollbackBody(BaseModel):
    target_version: int = Field(ge=1)
    expected_version: int | None = None
    preview_fingerprint: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    request_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class KeepItem(BaseModel):
    domain: str = Field(min_length=1, max_length=32)
    slot_key: str = Field(min_length=1, max_length=300)
    #: 提示里看到的当前全局版本（全局已删 = None）；之后全局又变 ⇒ 409
    expected_global_version: int | None = None


class KeepBody(BaseModel):
    expected_version: int | None = None
    items: list[KeepItem] = Field(min_length=1, max_length=5000)


class PromoteBody(BaseModel):
    domain: str = Field(min_length=1, max_length=32)
    slot_keys: list[str] | None = Field(None, max_length=5000)
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)
    request_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class SubscribeBody(BaseModel):
    template_id: uuid.UUID
    domain: str = Field(min_length=1, max_length=32)
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)


class UnsubscribeBody(BaseModel):
    domain: str = Field(min_length=1, max_length=32)
    mode: Literal["keep", "global"] = "global"
    decisions: DecisionsIn = Field(default_factory=DecisionsIn)


async def _viewer(db: AsyncSession, user: User) -> Viewer:
    return await Viewer.load(db, user)


async def _call(coro):
    """只读调用：业务错误转 HTTP。"""
    try:
        return await coro
    except FormulaSettingError as exc:
        raise _http(exc) from None


async def _emit(db: AsyncSession, result: dict[str, Any], source: str) -> dict[str, Any]:
    await record_changes(db, events=result.get("events") or [], domain="template", source=source,
                         publish_id=result.get("publish_id"))
    await db.commit()
    await publish_pending(db)
    return _public_result(result)


# ── 模板 ──────────────────────────────────────────────────────────────────────


@router.get("")
async def list_templates(domain: str | None = Query(None, max_length=32), scope: str | None = Query(None, max_length=40),
                         db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    rows = await list_visible(db, viewer, domain=domain, scope=scope)
    # 批量统计每个模板的活跃订阅数（优化建议 #4：模板发现与推荐增强）
    sub_counts: dict[str, int] = {}
    if rows:
        tpl_ids = [t.id for t in rows]
        count_rows = (await db.execute(
            sa.select(
                FormulaTemplateSubscription.template_id,
                sa.func.count().label("cnt"),
            ).where(
                FormulaTemplateSubscription.template_id.in_(tpl_ids),
                FormulaTemplateSubscription.is_active == sa.true(),
            ).group_by(FormulaTemplateSubscription.template_id)
        )).all()
        sub_counts = {str(r[0]): r[1] for r in count_rows}
    items = []
    for t in rows:
        d = svc.template_to_dict(t, viewer=viewer)
        d["subscriber_count"] = sub_counts.get(str(t.id), 0)
        items.append(d)
    return {"items": items, "is_admin": viewer.admin}


@router.get("/catalog")
async def template_catalog(
    keyword: str | None = Query(None, max_length=100, description="搜索关键词（名称/说明）"),
    domain: str | None = Query(None, max_length=32, description="按域筛选"),
    scope: str | None = Query(None, max_length=40, description="按适用准则筛选"),
    sort: str = Query("subscribers", description="排序方式：subscribers / updated / name"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """公式模板目录 — 面向全事务所的可发现模板市场。

    与 ``GET /`` 的区别：目录视角按热度排序、带汇总统计、支持搜索，
    供「浏览和选用模板」场景使用；列表视角供「管理我的模板」使用。
    """
    viewer = await _viewer(db, current_user)
    all_templates = await list_visible(db, viewer, domain=domain, scope=scope)

    # 关键词搜索（名称或说明模糊匹配）
    if keyword:
        kw = keyword.lower()
        all_templates = [t for t in all_templates if kw in (t.name or "").lower()
                         or kw in (t.description or "").lower()]

    # 批量统计订阅数
    sub_counts: dict[str, int] = {}
    if all_templates:
        tpl_ids = [t.id for t in all_templates]
        count_rows = (await db.execute(
            sa.select(
                FormulaTemplateSubscription.template_id,
                sa.func.count().label("cnt"),
            ).where(
                FormulaTemplateSubscription.template_id.in_(tpl_ids),
                FormulaTemplateSubscription.is_active == sa.true(),
            ).group_by(FormulaTemplateSubscription.template_id)
        )).all()
        sub_counts = {str(r[0]): r[1] for r in count_rows}

    # 批量统计版本数
    version_counts: dict[str, int] = {}
    if all_templates:
        from app.models.formula_setting_models import FormulaTemplateVersion
        ver_rows = (await db.execute(
            sa.select(
                FormulaTemplateVersion.template_id,
                sa.func.count().label("cnt"),
            ).where(FormulaTemplateVersion.template_id.in_(tpl_ids))
            .group_by(FormulaTemplateVersion.template_id)
        )).all()
        version_counts = {str(r[0]): r[1] for r in ver_rows}

    # 排序
    def _sort_key(t):
        tid = str(t.id)
        if sort == "subscribers":
            return (-sub_counts.get(tid, 0), -(t.updated_at or t.created_at).timestamp())
        if sort == "name":
            return (t.name or "", -(t.updated_at or t.created_at).timestamp())
        # updated（默认回退）
        return (-(t.updated_at or t.created_at).timestamp(),)

    all_templates.sort(key=_sort_key)

    # 按域分组统计
    domain_summary: dict[str, int] = {}
    scope_summary: dict[str, int] = {}
    for t in all_templates:
        for d in (t.domains or []):
            domain_summary[d] = domain_summary.get(d, 0) + 1
        s = t.applicable_scope or "*"
        scope_summary[s] = scope_summary.get(s, 0) + 1

    items = []
    for t in all_templates:
        tid = str(t.id)
        d = svc.template_to_dict(t, viewer=viewer)
        d["subscriber_count"] = sub_counts.get(tid, 0)
        d["version_count"] = version_counts.get(tid, 0)
        items.append(d)

    return {
        "items": items,
        "total": len(items),
        "domain_summary": domain_summary,
        "scope_summary": scope_summary,
        "is_admin": viewer.admin,
    }


@router.post("", status_code=201)
async def create_template(body: CreateBody, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    if body.share_scope in ("team", "group") and body.owner_project_id is not None:
        await assert_project_permission(db, current_user, body.owner_project_id, "edit")
    if body.source == "project" and body.source_project_id is not None:
        await assert_project_permission(db, current_user, body.source_project_id, "readonly")
    viewer = await _viewer(db, current_user)
    tpl = await _run(db, svc.create_template(
        db, viewer=viewer, name=body.name, description=body.description, share_scope=body.share_scope,
        owner_project_id=body.owner_project_id, applicable_scope=body.applicable_scope, source=body.source,
        domains=body.domains or sorted({i.domain for i in body.items}), source_project_id=body.source_project_id,
        slot_keys=body.slot_keys, items=[i.model_dump() for i in body.items], note=body.note))
    await db.commit()
    return await _call(svc.template_detail(db, tpl, viewer=viewer))


@router.get("/{template_id}")
async def get_template(template_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    tpl = await _call(get_visible(db, viewer, template_id))
    return await _call(svc.template_detail(db, tpl, viewer=viewer))


@router.get("/{template_id}/versions")
async def get_versions(template_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    tpl = await _call(get_visible(db, await _viewer(db, current_user), template_id))
    return {"items": await svc.template_versions(db, tpl)}


@router.get("/{template_id}/diff")
async def get_diff(template_id: uuid.UUID, from_version: int = Query(..., alias="from", ge=1),
                   to_version: int | None = Query(None, alias="to", ge=1),
                   db: AsyncSession = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    tpl = await _call(get_visible(db, viewer, template_id))
    return await _call(svc.template_diff(db, tpl, from_version=from_version, to_version=to_version))


@router.get("/{template_id}/subscribers")
async def get_subscribers(template_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    return {"items": await svc.template_subscribers(db, tpl)}


@router.put("/{template_id}")
async def update_template(template_id: uuid.UUID, body: UpdateBody, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    tpl = await _call(get_managed(db, viewer, template_id))
    changes = body.model_dump(exclude_unset=True)
    owner = changes.get("owner_project_id", tpl.owner_project_id)
    if changes.get("share_scope", tpl.share_scope) in ("team", "group") and owner is not None and (
            "share_scope" in changes or "owner_project_id" in changes):
        await assert_project_permission(db, current_user, owner, "edit")
    await _run(db, svc.update_meta(db, tpl, viewer=viewer, changes=changes))
    await db.commit()
    return await _call(svc.template_detail(db, tpl, viewer=viewer))


@router.delete("/{template_id}")
async def delete_template(template_id: uuid.UUID,
                          expected_version: int | None = Query(None),
                          db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    # ADR-FHIC-11：删除模板强制 CAS；缺 428、不符 409
    if expected_version is None:
        raise HTTPException(status_code=428, detail={
            "error_code": "FORMULA_VERSION_REQUIRED",
            "message": "删除模板必须带当前版本号，请刷新后重试"})
    if tpl.version != expected_version:
        raise HTTPException(status_code=409, detail={
            "error_code": "FORMULA_VERSION_CONFLICT",
            "message": "模板已被他人修改，请刷新后重试",
            "expected": expected_version, "actual": tpl.version})
    await _run(db, svc.delete_template(db, tpl, user_id=current_user.id))
    await db.commit()
    return {"id": str(template_id), "deleted": True}


@router.post("/{template_id}/publish-preview")
async def publish_preview(template_id: uuid.UUID, body: PublishBody, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    return await _call(sync.publish_preview(db, tpl, changes=[c.model_dump() for c in body.changes],
                                            expected_version=body.expected_version))


def _rollback_cas(tpl: FormulaTemplate, expected_version: int | None) -> None:
    """回滚的 CAS 前置校验：必须先于任何内容判断。

    🔴 次序有业务含义：客户端拿着过期版本号来回滚时，必须收到 428 / 409「请刷新后重试」，
    而不是先按自己这份过期视图算差集、再得到「没有可回滚的变化」422 —— 后者会让用户
    以为目标版本没差异，实际是他看到的版本已经不是当前版本（S6 Task 4 UAT 7.6 实测）。
    """
    if expected_version is None:
        raise VersionRequired("回滚模板必须带当前版本号，请刷新后重试")
    if int(expected_version) != tpl.version:
        raise VersionConflict("模板已被他人修改，请刷新后重试",
                              detail={"expected_version": expected_version, "current_version": tpl.version})


@router.post("/{template_id}/rollback-preview")
async def rollback_preview(template_id: uuid.UUID, body: RollbackBody, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    try:
        _rollback_cas(tpl, body.expected_version)
    except FormulaSettingError as exc:
        raise _http(exc) from None
    diff, changes = await _call(svc.rollback_changes(db, tpl, body.target_version))
    if not changes:
        raise _http(FormulaSettingError("目标版本与当前版本没有可回滚的定义变化",
                                       code="FORMULA_TEMPLATE_ROLLBACK_EMPTY", status_code=422))
    preview = await _call(sync.publish_preview(db, tpl, changes=changes, expected_version=body.expected_version))
    return {**preview, "target_version": body.target_version, "rollback_changes": diff["changes"]}


@router.post("/{template_id}/rollback")
async def rollback(template_id: uuid.UUID, body: RollbackBody, db: AsyncSession = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    try:
        _rollback_cas(tpl, body.expected_version)
    except FormulaSettingError as exc:
        raise _http(exc) from None
    _diff, changes = await _call(svc.rollback_changes(db, tpl, body.target_version))
    if not changes and not body.request_id:
        raise _http(FormulaSettingError("目标版本与当前版本没有可回滚的定义变化",
                                       code="FORMULA_TEMPLATE_ROLLBACK_EMPTY", status_code=422))
    result = await _run(db, sync.publish_template(
        db, tpl, changes=changes, expected_version=body.expected_version, user_id=current_user.id,
        decisions=body.decisions.to_decisions(), request_id=body.request_id, note=body.note,
        preview_fingerprint=body.preview_fingerprint,
        publish_source="template_rollback", item_action="template_rollback",
        audit_action="template_rollback",
        audit_details={"source_version": body.target_version},
    ))
    return await _emit(db, result, "template_rollback")


@router.post("/{template_id}/publish")
async def publish(template_id: uuid.UUID, body: PublishBody, db: AsyncSession = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    result = await _run(db, sync.publish_template(
        db, tpl, changes=[c.model_dump() for c in body.changes], expected_version=body.expected_version,
        user_id=current_user.id, decisions=body.decisions.to_decisions(), request_id=body.request_id,
        note=body.note, preview_fingerprint=body.preview_fingerprint))
    return await _emit(db, result, "template_publish")


@router.post("/{template_id}/global-hints/keep")
async def keep_baseline(template_id: uuid.UUID, body: KeepBody, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """「保留模板」：只把基线换成当前全局，提示消失；不发新版本、不影响订阅项目（所有者或 admin；R6.2）。"""
    tpl = await _call(get_managed(db, await _viewer(db, current_user), template_id))
    result = await _run(db, sync.keep_template_baseline(
        db, tpl, expected_version=body.expected_version, items=[i.model_dump() for i in body.items],
        user_id=current_user.id))
    await db.commit()
    return result


@router.post("/{template_id}/promote-preview")
async def promote_preview(template_id: uuid.UUID, body: PromoteBody, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    if not viewer.admin:
        raise _http(Forbidden("设为全局仅管理员可操作；其他人可提交为全局候选"))
    tpl = await _call(get_visible(db, viewer, template_id))
    return await _call(svc.promote_preview(db, tpl, domain=body.domain, slot_keys=body.slot_keys))


@router.post("/{template_id}/promote")
async def promote(template_id: uuid.UUID, body: PromoteBody, db: AsyncSession = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    viewer = await _viewer(db, current_user)
    tpl = await _call(get_visible(db, viewer, template_id))
    result = await _run(db, svc.promote(db, tpl, viewer=viewer, domain=body.domain, slot_keys=body.slot_keys,
                                        decisions=body.decisions.to_decisions(), request_id=body.request_id,
                                        note=body.note))
    await record_changes(db, events=result.get("events") or [], domain=body.domain, source="template_promote",
                         publish_id=result.get("publish_id"))
    await db.commit()
    return _public_result(result)


# ── 项目订阅 ──────────────────────────────────────────────────────────────────


@project_router.get("/subscriptions")
async def list_subscriptions(project_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(require_project_access("readonly"))):
    rows = (await db.execute(sa.select(FormulaTemplateSubscription, FormulaTemplate).join(
        FormulaTemplate, FormulaTemplate.id == FormulaTemplateSubscription.template_id).where(
        FormulaTemplateSubscription.project_id == project_id,
        FormulaTemplateSubscription.is_active == sa.true()))).all()
    return {"items": [{"domain": s.domain, "template_id": str(t.id), "template_name": t.name,
                       "template_version": s.template_version, "current_version": t.version, "pinned": s.pinned,
                       "behind": s.template_version < t.version} for s, t in rows]}


@project_router.post("/subscribe-preview")
async def subscribe_preview(project_id: uuid.UUID, body: SubscribeBody, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(require_project_access("edit"))):
    tpl = await _call(get_visible(db, await _viewer(db, current_user), body.template_id))
    return await _call(sync.subscribe_preview(db, project_id=project_id, tpl=tpl, domain=body.domain))


@project_router.post("/subscribe")
async def subscribe(project_id: uuid.UUID, body: SubscribeBody, db: AsyncSession = Depends(get_db),
                    current_user: User = Depends(require_project_access("edit"))):
    tpl = await _call(get_visible(db, await _viewer(db, current_user), body.template_id))
    result = await _run(db, sync.subscribe(db, project_id=project_id, tpl=tpl, domain=body.domain,
                                           decisions=body.decisions.to_decisions(), user_id=current_user.id))
    return await _emit(db, result, "template_subscribe")


@project_router.post("/unsubscribe-preview")
async def unsubscribe_preview(project_id: uuid.UUID, body: UnsubscribeBody, db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(require_project_access("edit"))):
    return await _call(sync.unsubscribe_preview(db, project_id=project_id, domain=body.domain, mode=body.mode))


@project_router.post("/unsubscribe")
async def unsubscribe(project_id: uuid.UUID, body: UnsubscribeBody, db: AsyncSession = Depends(get_db),
                      current_user: User = Depends(require_project_access("edit"))):
    result = await _run(db, sync.unsubscribe(db, project_id=project_id, domain=body.domain, mode=body.mode,
                                             decisions=body.decisions.to_decisions(), user_id=current_user.id))
    return await _emit(db, result, "template_unsubscribe")
