"""合并附注明细模板与绑定 API

spec: consol-note-detail-template-and-mapping Phase 1 Task 4 + Phase 2 Task 12~13

模板 CRUD：
  POST   /api/consol-note-templates                          — 创建模板（附首版本）
  GET    /api/consol-note-templates                          — 列表
  GET    /api/consol-note-templates/{id}                     — 详情
  POST   /api/consol-note-templates/{id}/versions            — 追加版本
  GET    /api/consol-note-templates/{id}/versions            — 版本历史
  PUT    /api/consol-note-templates/{id}/visibility          — 改可见范围
  DELETE /api/consol-note-templates/{id}                     — 软删除
  POST   /api/consol-note-templates/{id}/check-row-deletion  — 检测删除行影响

绑定：
  PUT    /api/projects/{pid}/consol-note-template-binding/{section_id}  — 绑定/切换
  GET    /api/projects/{pid}/consol-note-template-binding               — 列表
  GET    /api/projects/{pid}/consol-note-template-binding/{section_id}  — 单个

刷新预览与建议（Phase 2）：
  POST   /api/projects/{pid}/consol-note-detail-refresh/preview           — 预览
  POST   /api/projects/{pid}/consol-note-detail-refresh/suggest-template  — 模板建议
  POST   /api/projects/{pid}/consol-note-detail-refresh/auto-map          — ⚡ 自动映射（建模板 + 确认可自动确认的组）
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, check_consol_lock, get_current_user, require_project_access
from app.models.core import User
from app.services.consol_note_detail_template_service import (
    TemplateServiceError,
    add_version,
    bind_template_version,
    change_visibility,
    check_row_deletion_impact,
    create_template,
    get_binding,
    get_bindings,
    get_template,
    get_versions,
    list_templates,
    soft_delete_template,
)

router = APIRouter(tags=["consol-note-detail-templates"])


# ─── Request Models ──────────────────────────────────────────────────────────


class CreateTemplateRequest(BaseModel):
    template_type: str
    section_id: str
    name: str = ""
    visibility: str = "project"
    rows: list[dict] = Field(default_factory=list)
    change_note: str | None = None


class AddVersionRequest(BaseModel):
    rows: list[dict]
    change_note: str | None = None


class ChangeVisibilityRequest(BaseModel):
    visibility: str


class CheckRowDeletionRequest(BaseModel):
    target_row_ids: list[str]


class BindTemplateRequest(BaseModel):
    template_version_id: str
    confirm: bool = False


# ─── 错误转 HTTP ─────────────────────────────────────────────────────────────


def _raise(exc: TemplateServiceError) -> None:
    raise HTTPException(status_code=exc.status, detail={
        "error_code": exc.code,
        "message": exc.message,
        "detail": exc.detail,
    })


# ─── 模板写门禁（DFIX 八-8：模板 CRUD 端点原先只要求登录） ─────────────────────
#
# 模板本身不挂 project_id，项目经「绑定」关联：consol_note_template_binding.project_id
# → template_version_id → version.template_id。写端点按模板反查绑定项目后走生产门禁
# assert_project_permission（与绑定端点 require_project_access("edit") 同一实现）。
# 未被任何项目绑定的模板（新建草稿 / firm 草稿）只许创建者本人或 admin 改——
# 否则任何登录用户都能删别人还没绑定的模板。


async def _bound_project_ids(db: AsyncSession, template_id: UUID) -> list[UUID]:
    """模板被哪些项目绑定（经版本中转）。"""
    from app.models.consol_note_mapping_models import (
        ConsolNoteDetailTemplateVersion,
        ConsolNoteTemplateBinding,
    )

    rows = await db.execute(
        sa.select(ConsolNoteTemplateBinding.project_id)
        .join(
            ConsolNoteDetailTemplateVersion,
            ConsolNoteDetailTemplateVersion.id == ConsolNoteTemplateBinding.template_version_id,
        )
        .where(ConsolNoteDetailTemplateVersion.template_id == template_id)
        .distinct()
    )
    return [row[0] for row in rows.all()]


async def _gate_template_write(
    db: AsyncSession,
    template_id: UUID,
    user: User,
    *,
    min_permission: str = "edit",
) -> None:
    """模板写端点门禁：绑定项目 ⇒ 项目级判定；未绑定 ⇒ 仅创建者本人或 admin。

    绑定项目可能不止一个（同一模板版本被多项目绑定），任一绑定项目放行即可——
    与「模板是跨项目共享资产、绑定端点已按项目判权」的既有语义一致。
    """
    from app.models.consol_note_mapping_models import ConsolNoteDetailTemplate

    tmpl = (await db.execute(
        sa.select(ConsolNoteDetailTemplate).where(ConsolNoteDetailTemplate.id == template_id)
    )).scalar_one_or_none()
    if tmpl is None:
        raise HTTPException(status_code=404, detail="模板不存在")

    project_ids = await _bound_project_ids(db, template_id)
    if not project_ids:
        # 未绑定任何项目：只许创建者本人或 admin
        if user.role.value == "admin" or (tmpl.created_by is not None and tmpl.created_by == user.id):
            return
        raise HTTPException(status_code=403, detail="该模板未绑定项目，仅创建者或管理员可修改")

    # 任一绑定项目达到所需级别即放行
    if user.role.value == "admin":
        return
    for pid in project_ids:
        try:
            await assert_project_permission(db, user, pid, min_permission)
            return
        except HTTPException as exc:
            if exc.status_code != 403:
                raise  # 归档 423 等非权限错误如实上抛
    raise HTTPException(status_code=403, detail="权限不足")


# ─── 模板 CRUD ───────────────────────────────────────────────────────────────


@router.post("/api/consol-note-templates")
async def api_create_template(
    body: CreateTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """创建合并附注明细模板（附首版本 v1）。"""
    try:
        result = await create_template(
            db,
            template_type=body.template_type,
            section_id=body.section_id,
            name=body.name,
            visibility=body.visibility,
            rows=body.rows,
            change_note=body.change_note,
            created_by=user.id,
        )
        await db.commit()
        return result
    except TemplateServiceError as exc:
        await db.rollback()
        _raise(exc)


@router.get("/api/consol-note-templates")
async def api_list_templates(
    template_type: str | None = Query(None),
    section_id: str | None = Query(None),
    visibility: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """列出合并附注明细模板。"""
    return await list_templates(
        db,
        template_type=template_type,
        section_id=section_id,
        visibility=visibility,
    )


@router.get("/api/consol-note-templates/{template_id}")
async def api_get_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取单个合并附注明细模板详情。"""
    result = await get_template(db, template_id)
    if result is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    return result


@router.post("/api/consol-note-templates/{template_id}/versions")
async def api_add_version(
    template_id: UUID,
    body: AddVersionRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """追加模板新版本（不可变）。"""
    await _gate_template_write(db, template_id, user)
    try:
        result = await add_version(
            db, template_id,
            rows=body.rows,
            change_note=body.change_note,
            created_by=user.id,
        )
        await db.commit()
        return result
    except TemplateServiceError as exc:
        await db.rollback()
        _raise(exc)


@router.get("/api/consol-note-templates/{template_id}/versions")
async def api_get_versions(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """查看模板版本历史。"""
    try:
        return await get_versions(db, template_id)
    except TemplateServiceError as exc:
        _raise(exc)


@router.put("/api/consol-note-templates/{template_id}/visibility")
async def api_change_visibility(
    template_id: UUID,
    body: ChangeVisibilityRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """修改模板可见范围。"""
    await _gate_template_write(db, template_id, user)
    try:
        result = await change_visibility(db, template_id, visibility=body.visibility)
        await db.commit()
        return result
    except TemplateServiceError as exc:
        await db.rollback()
        _raise(exc)


@router.delete("/api/consol-note-templates/{template_id}")
async def api_delete_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """软删除模板。"""
    await _gate_template_write(db, template_id, user)
    try:
        result = await soft_delete_template(db, template_id)
        await db.commit()
        return result
    except TemplateServiceError as exc:
        await db.rollback()
        _raise(exc)


@router.post("/api/consol-note-templates/{template_id}/check-row-deletion")
async def api_check_row_deletion(
    template_id: UUID,
    body: CheckRowDeletionRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """检测删除模板行的影响（受影响规则数和企业数）。"""
    await _gate_template_write(db, template_id, user, min_permission="readonly")
    return await check_row_deletion_impact(db, template_id, body.target_row_ids)


# ─── 模板绑定 ────────────────────────────────────────────────────────────────


@router.put("/api/projects/{project_id}/consol-note-template-binding/{section_id}")
async def api_bind_template_version(
    project_id: UUID,
    section_id: str,
    body: BindTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """项目绑定/切换合并附注明细模板版本。切换已有绑定需 confirm=true。"""
    try:
        result = await bind_template_version(
            db,
            project_id=project_id,
            section_id=section_id,
            template_version_id=UUID(body.template_version_id),
            bound_by=user.id,
            confirm=body.confirm,
        )
        await db.commit()
        return result
    except TemplateServiceError as exc:
        await db.rollback()
        _raise(exc)


@router.get("/api/projects/{project_id}/consol-note-template-binding")
async def api_get_bindings(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """查看当前项目所有章节的模板绑定。"""
    return await get_bindings(db, project_id)


@router.get("/api/projects/{project_id}/consol-note-template-binding/{section_id}")
async def api_get_binding(
    project_id: UUID,
    section_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """查看单个章节的模板绑定。"""
    result = await get_binding(db, project_id, section_id)
    if result is None:
        raise HTTPException(status_code=404, detail="该章节未绑定模板")
    return result


# ─── 刷新预览与建议（Phase 2） ───────────────────────────────────────────────


class PreviewRequest(BaseModel):
    section_id: str
    year: int


class SuggestTemplateRequest(BaseModel):
    section_id: str
    year: int


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/preview")
async def api_preview_detail_refresh(
    project_id: UUID,
    body: PreviewRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """预览明细刷新：读取来源、检测 stale、生成建议。只读不写数据（stale 标记除外）。"""
    from app.services.consol_note_detail_source_service import preview_detail_refresh

    result = await preview_detail_refresh(
        db,
        project_id=project_id,
        section_id=body.section_id,
        year=body.year,
    )
    # preview 是只读操作，不需要 commit
    # 不返回内部 _token_data
    out = {k: v for k, v in result.items() if not k.startswith("_")}
    return out


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/suggest-template")
async def api_suggest_template(
    project_id: UUID,
    body: SuggestTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """扫描来源并生成模板行建议（按频率和金额排序）。"""
    from app.services.consol_note_detail_source_service import suggest_template_for_section

    return await suggest_template_for_section(
        db,
        project_id=project_id,
        section_id=body.section_id,
        year=body.year,
    )


class AutoMapRequest(BaseModel):
    year: int
    section_ids: list[str] | None = None  # 空 = 合并附注模板里有单体对应的全部章节


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/auto-map")
async def api_auto_map(
    project_id: UUID,
    body: AutoMapRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """⚡ 自动映射：未绑定的章节按来源建议建模板并绑定，能自动确认的结构组确认映射；其余组回报待人工确认
    （note-pull-header-formula-closure R6.3）。不写合并附注数据。"""
    from app.services.consol_note_auto_mapping import AutoMapError, auto_map_sections

    try:
        result = await auto_map_sections(
            db, project_id=project_id, year=body.year, section_ids=body.section_ids, user_id=user.id,
        )
        await db.commit()
    except AutoMapError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        raise
    return result


# ─── 映射规则 CRUD + confirm_mapping（Phase 3） ──────────────────────────────


class CreateRuleRequest(BaseModel):
    section_id: str
    template_version_id: str
    source_structure_hash: str
    mappings: list[dict]


class UpgradeRuleRequest(BaseModel):
    mappings: list[dict]


class ConfirmMappingGroup(BaseModel):
    template_version_id: str
    source_structure_hash: str
    mappings: list[dict]
    entity_node_keys: list[dict]  # [{node_key, project_id, hash}]
    excluded_node_keys: list[str] = Field(default_factory=list)


class ConfirmMappingRequest(ConfirmMappingGroup):
    section_id: str
    year: int
    preview_token: str | None = None
    current_entity_hashes: dict[str, str] | None = None


class ConfirmMappingsRequest(BaseModel):
    section_id: str
    year: int
    groups: list[ConfirmMappingGroup]
    preview_token: str | None = None


@router.get("/api/projects/{project_id}/consol-note-mapping/rules")
async def api_get_rules(
    project_id: UUID,
    section_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """列出项目的活跃映射规则。"""
    from app.services.consol_note_mapping_rule_service import get_active_rules
    return await get_active_rules(db, project_id=project_id, section_id=section_id)


@router.post("/api/projects/{project_id}/consol-note-mapping/rules")
async def api_create_rule(
    project_id: UUID,
    body: CreateRuleRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """创建映射规则（v1）。"""
    from app.services.consol_note_mapping_rule_service import MappingRuleError, create_rule
    try:
        result = await create_rule(
            db,
            project_id=project_id,
            section_id=body.section_id,
            template_version_id=UUID(body.template_version_id),
            source_structure_hash=body.source_structure_hash,
            mappings=body.mappings,
            confirmed_by=user.id,
        )
        await db.commit()
        return result
    except MappingRuleError as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status, detail={"error_code": exc.code, "message": exc.message, "detail": exc.detail})


@router.put("/api/projects/{project_id}/consol-note-mapping/rules/{rule_id}/deactivate")
async def api_deactivate_rule(
    project_id: UUID,
    rule_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """停用映射规则。"""
    from app.services.consol_note_mapping_rule_service import MappingRuleError, deactivate_rule
    try:
        result = await deactivate_rule(db, rule_id)
        await db.commit()
        return result
    except MappingRuleError as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status, detail={"error_code": exc.code, "message": exc.message})


@router.get("/api/projects/{project_id}/consol-note-mapping/rules/{rule_id}/versions")
async def api_get_rule_versions(
    project_id: UUID,
    rule_id: UUID,
    section_id: str = Query(...),
    source_structure_hash: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """查看映射规则版本历史。"""
    from app.services.consol_note_mapping_rule_service import get_rule_versions
    return await get_rule_versions(db, project_id=project_id, section_id=section_id, source_structure_hash=source_structure_hash)


async def _confirm_one_mapping_group(
    db: AsyncSession, *, project_id: UUID, section_id: str, year: int,
    group: ConfirmMappingGroup, authoritative: dict[str, dict[str, Any]],
    confirmed_by: UUID, preview_token: str | None,
) -> dict[str, Any]:
    """按服务端现读企业树/单体附注确认一组；只 flush，调用端统一 commit。"""
    from app.services.consol_note_detail_source_service import extract_source_rows
    from app.services.consol_note_mapping_rule_service import confirm_mapping

    canonical_entities: list[dict[str, Any]] = []
    source_rows_by_entity: dict[str, list[dict[str, Any]]] = {}
    canonical_hashes: set[str] = set()
    compatible_hashes: set[str] = set()
    for requested in group.entity_node_keys:
        node_key = str(requested.get("node_key") or "")
        current = authoritative.get(node_key)
        if current is None or current.get("project_id") is None:
            raise HTTPException(status_code=422, detail={
                "error_code": "ENTITY_NOT_IN_TREE",
                "message": f"企业节点 {node_key or '（空）'} 不在当前企业树的数据叶子中",
            })
        requested_pid = str(requested.get("project_id") or "")
        if requested_pid and requested_pid != str(current["project_id"]):
            raise HTTPException(status_code=422, detail={
                "error_code": "ENTITY_PROJECT_MISMATCH",
                "message": f"企业节点 {node_key} 与单体项目不匹配，请重新预览",
            })
        accepted_hashes = {current["hash"], current.get("legacy_hash")}
        if group.source_structure_hash not in accepted_hashes:
            raise HTTPException(status_code=409, detail={
                "error_code": "SOURCE_STRUCTURE_CONFLICT",
                "message": f"企业 {node_key} 的来源结构已变化，请重新预览",
            })
        canonical_hashes.add(current["hash"])
        if current.get("legacy_hash"):
            compatible_hashes.add(current["legacy_hash"])
        canonical_entities.append({
            "node_key": node_key, "project_id": str(current["project_id"]), "hash": current["hash"],
            "company_name": current.get("company_name") or "",
            "source_table": (current.get("source_status") or {}).get("table_name") or "",
        })
        source_rows_by_entity[node_key] = extract_source_rows(current.get("rows") or [])
    if not canonical_hashes:
        raise HTTPException(status_code=422, detail={
            "error_code": "EMPTY_MAPPING_ENTITIES",
            "message": "当前结构组没有可确认的企业",
        })
    if len(canonical_hashes) != 1:
        raise HTTPException(status_code=409, detail={
            "error_code": "SOURCE_STRUCTURE_CONFLICT",
            "message": "旧版结构组现已拆成多个 selector 结构，请重新预览后按组确认",
        })
    canonical_hash = next(iter(canonical_hashes))
    return await confirm_mapping(
        db, project_id=project_id, section_id=section_id, year=year,
        template_version_id=UUID(group.template_version_id),
        source_structure_hash=canonical_hash, mappings=group.mappings,
        entity_node_keys=canonical_entities, excluded_node_keys=group.excluded_node_keys,
        confirmed_by=confirmed_by, preview_token=preview_token,
        current_entity_hashes={item["node_key"]: item["hash"] for item in canonical_entities},
        source_rows_by_entity=source_rows_by_entity,
        legacy_hashes=sorted(compatible_hashes),
    )


def _validate_mapping_entity_set(
    scanned: list[dict[str, Any]], groups: list[ConfirmMappingGroup],
) -> None:
    """批量确认必须覆盖预览时全部可用企业，且每家只出现一次。"""
    usable = {
        str(item.get("node_key") or ""): item
        for item in scanned
        if item.get("project_id") is not None and item.get("rows")
    }
    expected = set(usable)
    expected_by_hash: dict[str, set[str]] = {}
    for node_key, item in usable.items():
        expected_by_hash.setdefault(str(item.get("hash") or ""), set()).add(node_key)
    counts: dict[str, int] = {}
    invalid_excluded: list[dict[str, Any]] = []
    partition_conflicts: list[dict[str, Any]] = []
    seen_hashes: dict[str, int] = {}
    for group_index, group in enumerate(groups):
        local_keys = [str(item.get("node_key") or "") for item in group.entity_node_keys]
        local_set = set(local_keys)
        for node_key in local_keys:
            counts[node_key] = counts.get(node_key, 0) + 1
        for node_key in group.excluded_node_keys:
            if node_key not in local_set:
                invalid_excluded.append({"group_index": group_index, "node_key": node_key})
        canonical_hashes = {str(usable[key].get("hash") or "") for key in local_set if key in usable}
        if len(canonical_hashes) != 1:
            partition_conflicts.append({"group_index": group_index, "hashes": sorted(canonical_hashes)})
            continue
        canonical_hash = next(iter(canonical_hashes))
        if canonical_hash in seen_hashes:
            partition_conflicts.append({
                "group_index": group_index,
                "hash": canonical_hash,
                "duplicate_of": seen_hashes[canonical_hash],
            })
        else:
            seen_hashes[canonical_hash] = group_index
        expected_partition = expected_by_hash.get(canonical_hash, set())
        if local_set != expected_partition:
            partition_conflicts.append({
                "group_index": group_index,
                "hash": canonical_hash,
                "missing": sorted(expected_partition - local_set),
                "extra": sorted(local_set - expected_partition),
            })
    requested = set(counts)
    missing = sorted(expected - requested)
    extra = sorted(requested - expected)
    duplicates = sorted(node_key for node_key, count in counts.items() if count > 1)
    if missing or extra or duplicates or invalid_excluded or partition_conflicts:
        raise HTTPException(status_code=409, detail={
            "error_code": "MAPPING_ENTITY_SET_CONFLICT",
            "message": "映射确认的企业集合与当前可用数据叶子不一致，请重新预览",
            "detail": {
                "missing": missing,
                "extra": extra,
                "duplicates": duplicates,
                "invalid_excluded": invalid_excluded,
                "hash_partition_conflicts": partition_conflicts,
            },
        })


def _broadcast_mapping_confirmed(project_id: UUID, section_id: str, year: int, bound_count: int) -> None:
    try:
        from app.services.event_bus import event_bus
        event_bus.broadcast_raw("consol.note_mapping_confirmed", {
            "project_id": str(project_id), "section_id": section_id,
            "year": year, "bound_count": bound_count,
        })
    except Exception:
        pass  # SSE 失败不阻断业务


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/confirm-mapping")
async def api_confirm_mapping(
    project_id: UUID,
    body: ConfirmMappingRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """单组确认已退役；必须一次提交全部结构组，避免同 hash 分组相互覆盖。"""
    raise HTTPException(status_code=410, detail={
        "error_code": "SINGLE_MAPPING_CONFIRM_RETIRED",
        "message": "单组映射确认已退役，请重新预览并一次确认全部结构组",
    })


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/confirm-mappings")
async def api_confirm_mappings(
    project_id: UUID,
    body: ConfirmMappingsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """一次事务确认全部结构组；任一组失败则全部回滚，不留下半确认规则。"""
    from app.services.consol_note_detail_source_service import scan_all_entities
    from app.services.consol_note_mapping_rule_service import MappingRuleError

    if not body.groups:
        raise HTTPException(status_code=422, detail={"error_code": "EMPTY_MAPPING_GROUPS", "message": "没有可确认的结构组"})
    scanned = await scan_all_entities(db, consol_project_id=project_id, section_id=body.section_id, year=body.year)
    authoritative = {item["node_key"]: item for item in scanned}
    results: list[dict[str, Any]] = []
    try:
        _validate_mapping_entity_set(scanned, body.groups)
        for group in body.groups:
            results.append(await _confirm_one_mapping_group(
                db, project_id=project_id, section_id=body.section_id, year=body.year,
                group=group, authoritative=authoritative,
                confirmed_by=user.id, preview_token=body.preview_token,
            ))
        await db.commit()
    except (MappingRuleError, HTTPException) as exc:
        await db.rollback()
        if isinstance(exc, MappingRuleError):
            raise HTTPException(status_code=exc.status, detail={
                "error_code": exc.code, "message": exc.message, "detail": exc.detail,
            })
        raise
    bound_count = sum(int(result.get("bound_count") or 0) for result in results)
    _broadcast_mapping_confirmed(project_id, body.section_id, body.year, bound_count)
    return {"action": "confirmed_batch", "groups": results, "bound_count": bound_count}


# ─── apply（Phase 4） ────────────────────────────────────────────────────────


class ApplyRequest(BaseModel):
    section_id: str
    year: int
    node_key: str | None = None
    preview_entity_hashes: dict[str, str] | None = None


@router.post("/api/projects/{project_id}/consol-note-detail-refresh/apply")
async def api_apply_detail_refresh(
    project_id: UUID,
    body: ApplyRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """按已确认映射规则将来源行转换后写入合并附注。409 表示来源已变化。"""
    from app.services.consol_note_detail_apply_service import ApplyError, apply_detail_refresh
    try:
        result = await apply_detail_refresh(
            db,
            project_id=project_id,
            section_id=body.section_id,
            year=body.year,
            node_key=body.node_key,
            preview_entity_hashes=body.preview_entity_hashes,
        )
        await db.commit()
        return result
    except ApplyError as exc:
        # SOURCE_CHANGED 在任何合并数据写入前产生；保留服务端刚标出的 mapping stale，
        # 让下一次预览和界面状态可见。其他错误仍整单回滚。
        if exc.code == "SOURCE_CHANGED":
            await db.commit()
        else:
            await db.rollback()
        raise HTTPException(status_code=exc.status, detail={
            "error_code": exc.code, "message": exc.message, "detail": exc.detail,
        })
