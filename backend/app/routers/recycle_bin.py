# -*- coding: utf-8 -*-
"""回收站 API - 查询/恢复/永久删除已软删除的数据

支持：项目、底稿、附件、调整分录等所有软删除记录。
回收站容量上限可配置，超限时提示用户清理。

spec procedure-trim-generation-delegation-chain 需求 3.5：
- 底稿按 ``wp_index`` 列出（名称 = 编码 + 底稿名），恢复时 ``wp_index`` 与名下 ``working_paper`` 两层一起恢复；
  仍在程序裁剪中标为不执行的底稿不能直接恢复（先在程序裁剪中恢复执行，会自动从回收站恢复）。
- 底稿不支持彻底删除（409）：两层软删保留审计轨迹，硬删还会撞复核意见 / 附件 / 任务等外键。
- 列表与统计只含当前用户是成员的项目（admin 全部），不属于任何项目的记录只给 admin；恢复 / 彻底删除校验
  该行所属项目的编制权限；清空只给 admin。原先全部端点只校验登录，任何人可恢复 / 删除任何项目的数据。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import ObjectDeletedError

from app.core.bulk_operations import BulkRequest, bulk_hard_delete
from app.core.database import get_db
from app.core.pagination import PaginationParams
from app.deps import assert_project_permission, get_current_user
from app.models.core import Project, ProjectUser, User

router = APIRouter(prefix="/api/recycle-bin", tags=["recycle-bin"])

# 回收站容量上限（条数），超过时前端提示清理
RECYCLE_BIN_LIMIT = 500

#: 底稿：两层软删，不支持彻底删除
WORKPAPER_TYPE = "working_paper"
#: 附件：永久删除前过归档 / 法定保全 / 引用守卫（spec attachment-security-baseline 需求 4.3）
ATTACHMENT_TYPE = "attachment"
WORKPAPER_PURGE_FORBIDDEN = {
    "error": "workpaper_purge_forbidden",
    "message": "底稿不支持彻底删除：移入回收站的底稿保留编制内容与审计轨迹，需要时可随时恢复",
}

# 支持回收站的表（表名 -> ORM 模型）
_RECYCLABLE_TABLES: dict[str, tuple] = {}


def _get_recyclable_tables() -> dict:
    """延迟加载可回收的表（避免循环导入）"""
    global _RECYCLABLE_TABLES
    if not _RECYCLABLE_TABLES:
        from app.models.core import Project
        from app.models.audit_platform_models import (
            Adjustment, AccountChart, AccountMapping, TrialBalance,
        )
        from app.models.report_models import (
            FinancialReport, DisclosureNote, AuditReport,
        )
        from app.models.workpaper_models import (
            WpIndex, WpTemplate, ReviewRecord,
        )
        from app.models.attachment_models import Attachment
        from app.models.custom_query_models import CustomQueryTemplate

        _RECYCLABLE_TABLES = {
            "project": (Project, "项目", "name"),
            "adjustment": (Adjustment, "调整分录", "account_code"),
            # 底稿按索引列出（编码 + 名称）；原按 working_paper 列出，该表没有编码列 ⇒ 只显示 id 前 8 位
            WORKPAPER_TYPE: (WpIndex, "底稿", "wp_code"),
            "attachment": (Attachment, "附件", "file_name"),
            "account_chart": (AccountChart, "科目", "account_code"),
            "account_mapping": (AccountMapping, "科目映射", "original_account_code"),
            "trial_balance": (TrialBalance, "试算表", "standard_account_code"),
            "financial_report": (FinancialReport, "报表", "row_name"),
            # 名称列：章节号（原写 ``section_code``，附注表没有这一列 ⇒ 列表里附注只显示 id 前 8 位）
            "disclosure_note": (DisclosureNote, "附注", "note_section"),
            "audit_report": (AuditReport, "审计报告", "title"),
            "wp_template": (WpTemplate, "底稿模板", "template_name"),
            "review_record": (ReviewRecord, "复核记录", "id"),
            # 高级查询模板（spec advanced-query-linkage-closure 任务 25）：按作者可见，见 _OWNER_SCOPED
            "custom_query_template": (CustomQueryTemplate, "查询模板", "name"),
        }
    return _RECYCLABLE_TABLES


#: 按作者可见的类型（类型键 → 作者列表达式）：作者与 admin 可见、可恢复、可彻底删除，不走项目成员判定。
#: 查询模板不属于任何项目，作者多为系统 auditor（v-permission 按系统角色会把按钮藏掉）⇒ 列表逐行下发 can_restore /
#: can_purge。作者口径与模型 ``owner_id``（creator_id 优先、否则 created_by）一致。
_OWNER_SCOPED: dict[str, Any] = {
    "custom_query_template": lambda model: func.coalesce(model.creator_id, model.created_by),
}


def _is_row_owner(row, user: User) -> bool:
    return getattr(row, "owner_id", None) == user.id


def _is_admin(user: User) -> bool:
    return getattr(user.role, "value", user.role) == "admin"


async def _visible_project_ids(db: AsyncSession, user: User) -> set[UUID] | None:
    """当前用户可见的项目（``None`` = 不限，admin）。"""
    if _is_admin(user):
        return None
    rows = await db.execute(
        select(ProjectUser.project_id).where(ProjectUser.user_id == user.id, ProjectUser.is_deleted == False)  # noqa: E712
    )
    return {r[0] for r in rows.all()}


def _visibility_filter(tbl_key: str, model, visible: set[UUID] | None, user: User):
    """列表 / 统计的过滤条件；``False`` = 该类型对当前用户整体不可见。按作者可见的类型只给作者（admin 不限）。"""
    if visible is None:
        return None
    if tbl_key in _OWNER_SCOPED:
        return _OWNER_SCOPED[tbl_key](model) == user.id
    if tbl_key == "project":
        return model.id.in_(visible) if visible else False
    if not hasattr(model, "project_id"):
        return False  # 不属于任何项目（如底稿模板）只给 admin
    return model.project_id.in_(visible) if visible else False


def _row_project_id(item_type: str, row) -> UUID | None:
    return row.id if item_type == "project" else getattr(row, "project_id", None)


async def _authorize_row(db: AsyncSession, user: User, item_type: str, row) -> None:
    """恢复 / 彻底删除：admin 放行；按作者可见的类型只给作者；其余须是该行所属项目的编制（edit）成员；无项目归属的只给 admin。"""
    if _is_admin(user):
        return
    if item_type in _OWNER_SCOPED:
        if not _is_row_owner(row, user):
            raise HTTPException(status_code=403, detail="该记录只有作者本人或管理员可以操作")
        return
    project_id = _row_project_id(item_type, row)
    if project_id is None:
        raise HTTPException(status_code=403, detail="该记录不属于任何项目，仅管理员可操作")
    await assert_project_permission(db, user, project_id, "edit")


def _deleted_by(tbl_key: str, row) -> str | None:
    """返回删除人 user_id。

    - 底稿：回收站去向记录最后一条「移入」的操作人；
    - 项目：删除时写 ``updated_by`` 与 ``deleted_at``；
    - 其他类型：删除路径沿用 ``updated_by`` 作为操作人记录，旧数据没有该字段时留空。
    """
    if tbl_key == WORKPAPER_TYPE:
        from app.services.workpaper_recycle_service import last_recycle_actor

        return last_recycle_actor(getattr(row, "cross_ref_codes", None))
    if tbl_key in _OWNER_SCOPED:  # 只有作者能删除（模板端点 admin 亦不例外）⇒ 删除人即作者
        owner = getattr(row, "owner_id", None)
        return str(owner) if owner is not None else None
    updated_by = getattr(row, "updated_by", None)
    if updated_by is not None:
        return str(updated_by)
    return None


def _display_name(tbl_key: str, row, name_field: str) -> str:
    if tbl_key == WORKPAPER_TYPE:
        return f"{row.wp_code} {row.wp_name}".strip()
    name_val = getattr(row, name_field, None) if hasattr(row, name_field) else str(row.id)
    return str(name_val) if name_val else str(row.id)[:8]


async def _lock_deleted_projects_for_purge(
    db: AsyncSession,
    rows: list[Project],
) -> list[Project]:
    """与恢复共用年度锁，并在锁后确认仍是同一批已删除项目。"""
    if not rows:
        return []
    from app.services.group_topology_lock import lock_topology_years
    from app.services.project_audit_year import resolve_project_audit_year

    baseline = {row.id: resolve_project_audit_year(row) for row in rows}
    await lock_topology_years(db, baseline.values())
    current = list((await db.execute(
        select(Project)
        .where(Project.id.in_(baseline))
        .execution_options(populate_existing=True)
    )).scalars().all())
    if (
        set(baseline) != {row.id for row in current}
        or any(not row.is_deleted for row in current)
        or any(resolve_project_audit_year(row) != baseline[row.id] for row in current)
    ):
        raise HTTPException(status_code=409, detail="项目回收站状态已变化，请刷新后重试")
    return current


def _actor_role(user: User) -> str:
    return str(getattr(getattr(user, "role", None), "value", getattr(user, "role", "")))


def _error_text(exc: Exception) -> str:
    if isinstance(exc, HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            return str(detail.get("message") or detail.get("error_code") or "永久删除被拒绝")
        return str(detail)
    return f"{type(exc).__name__}：{exc}"


async def _purge_project_in_current_transaction(
    db: AsyncSession, user: User, project_id: UUID,
):
    """只写数据库、不提交；调用方提交成功后再消费 file_refs 清理物理对象。"""
    from app.services.project_purge_service import ProjectPurgeService

    return await ProjectPurgeService(db).purge(project_id, actor_role=_actor_role(user))


async def _batch_purge_projects(
    db: AsyncSession, user: User, rows: list[Project], ids: list[UUID],
) -> dict:
    """逐项目 SAVEPOINT 隔离，成功数只按真实删除计；整项目内部保持原子。"""
    by_id = {row.id: row for row in rows}
    succeeded: list[str] = []
    failed: list[dict[str, str]] = [
        {"id": str(pid), "error": "记录不存在"} for pid in ids if pid not in by_id
    ]
    file_refs = []
    table_counts: dict[str, int] = {}
    for pid in ids:
        if pid not in by_id:
            continue
        savepoint = await db.begin_nested()
        try:
            result = await _purge_project_in_current_transaction(db, user, pid)
            await savepoint.commit()
        except Exception as exc:  # 每个项目一个保存点；失败项目零变化，其他项目可继续
            await savepoint.rollback()
            failed.append({"id": str(pid), "error": _error_text(exc)})
            continue
        succeeded.append(str(pid))
        file_refs.extend(result.file_refs)
        for table, count in result.table_counts.items():
            table_counts[table] = table_counts.get(table, 0) + int(count)

    await db.commit()
    cleanup = await _unlink_purged_files(db, file_refs)
    return {
        "succeeded": succeeded,
        "failed": failed,
        "total": len(ids),
        "success_count": len(succeeded),
        "fail_count": len(failed),
        "deleted_count": len(succeeded),
        "table_counts": dict(sorted(table_counts.items())),
        "file_cleanup": cleanup,
    }


@router.get("")
async def list_recycle_bin(
    item_type: str | None = Query(None, description="筛选类型：project/adjustment/working_paper/attachment 等"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """查询回收站中的已删除记录（只含当前用户是成员的项目，admin 全部）"""
    tables = _get_recyclable_tables()
    visible = await _visible_project_ids(db, user)
    items = []
    total = 0

    target_tables = {item_type: tables[item_type]} if item_type and item_type in tables else tables

    for tbl_key, (model, label, name_field) in target_tables.items():
        if not hasattr(model, "is_deleted"):
            continue
        scope = _visibility_filter(tbl_key, model, visible, user)
        if scope is False:
            continue

        try:
            conds = [model.is_deleted == True]  # noqa: E712
            if scope is not None:
                conds.append(scope)

            if tbl_key == "adjustment":
                # adjustments 每条借贷行都复制组信息；回收站只列一笔，恢复/删除也以组为单位。
                rows = list((await db.execute(
                    select(model).where(*conds).order_by(
                        func.coalesce(model.deleted_at, model.updated_at).desc().nulls_last(),
                        model.id,
                    )
                )).scalars().all())
                representatives: dict[UUID, Any] = {}
                for row in rows:
                    representatives.setdefault(row.entry_group_id, row)
                total += len(representatives)
                for row in list(representatives.values())[:pagination.offset + pagination.page_size]:
                    deleted_at = row.deleted_at or row.updated_at
                    items.append({
                        "id": str(row.id),
                        "entry_group_id": str(row.entry_group_id),
                        "type": tbl_key,
                        "type_label": label,
                        "name": f"{row.adjustment_no} · {row.description or '无摘要'}",
                        "deleted_at": deleted_at.isoformat() if deleted_at else None,
                        "deleted_by": _deleted_by(tbl_key, row),
                        "project_id": str(row.project_id),
                        "purgeable": True,
                    })
                continue

            # 计数
            count_q = select(func.count()).select_from(model).where(*conds)
            count_result = await db.execute(count_q)
            tbl_count = count_result.scalar() or 0
            total += tbl_count

            if tbl_count == 0:
                continue

            # 查询记录 —— 排序键与下面合并排序同一个：删除时间（deleted_at，旧记录没有就用 updated_at）倒序、空值在后。
            # 🔴 原先按 deleted_at 倒序：PG 倒序空值排最前，旧记录 deleted_at 全空 ⇒ 新删的（有 deleted_at）排到所有旧记录之后，
            #    每表又只取一页 ⇒ 刚删的项目在回收站里看不到；且每表只取 page_size 条 ⇒ 单类型第 2 页起恒空。
            #    每表取 offset + page_size 条：多表合并后的前 offset + page_size 条一定都在里面。
            if hasattr(model, "deleted_at") and hasattr(model, "updated_at"):
                order_expr = func.coalesce(model.deleted_at, model.updated_at).desc().nulls_last()
            elif hasattr(model, "deleted_at"):
                order_expr = model.deleted_at.desc().nulls_last()
            elif hasattr(model, "updated_at"):
                order_expr = model.updated_at.desc().nulls_last()
            else:
                order_expr = model.id
            q = (
                select(model)
                .where(*conds)
                .order_by(order_expr, model.id)
                .limit(pagination.offset + pagination.page_size)
            )
            result = await db.execute(q)
            rows = result.scalars().all()

            for row in rows:
                deleted_at = getattr(row, "deleted_at", None) or getattr(row, "updated_at", None)
                item = {
                    "id": str(row.id),
                    "type": tbl_key,
                    "type_label": label,
                    "name": _display_name(tbl_key, row, name_field),
                    "deleted_at": deleted_at.isoformat() if deleted_at else None,
                    "deleted_by": _deleted_by(tbl_key, row),
                    "project_id": str(getattr(row, "project_id", "")) if hasattr(row, "project_id") else None,
                    "purgeable": tbl_key != WORKPAPER_TYPE,
                }
                if tbl_key in _OWNER_SCOPED:
                    # 逐行能力 = 与 _authorize_row 同一判定（界面据此显示按钮，不经按系统角色的 v-permission）；
                    # 其余类型不带这两个键，界面照旧按系统角色权限
                    item["can_restore"] = item["can_purge"] = _is_admin(user) or _is_row_owner(row, user)
                items.append(item)
        except Exception as e:
            # 单个表查询失败不阻断其他表
            import logging
            logging.getLogger(__name__).warning(f"回收站查询 {tbl_key} 失败: {e}")
            continue

    # 按删除时间排序
    items.sort(key=lambda x: x.get("deleted_at") or "", reverse=True)

    # 分页
    start = pagination.offset
    paged_items = items[start:start + pagination.page_size]
    # 底稿删除人：先读生命周期事件（spec procedure-chain-hardening-and-java-contracts R18），没有事件的旧数据沿用去向记录
    from app.services.workpaper_recycle_service import latest_recycle_actors

    wp_items = [i for i in paged_items if i["type"] == WORKPAPER_TYPE]
    if wp_items:
        actors = await latest_recycle_actors(db, [UUID(i["id"]) for i in wp_items])
        for item in wp_items:
            wid = UUID(item["id"])
            if wid in actors:
                item["deleted_by"] = actors[wid]
    # 删除人显示名（原先列表项没有删除人，回收站「删除人」恒空，spec procedure-chain-followup-closure R3.2）
    from app.services.user_display_names import resolve_user_display_names

    names = await resolve_user_display_names(db, {i["deleted_by"] for i in paged_items if i["deleted_by"]})
    for item in paged_items:
        item["deleted_by_name"] = names.get(item["deleted_by"]) if item["deleted_by"] else None

    return {
        "items": paged_items,
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
        "limit": RECYCLE_BIN_LIMIT,
        "is_over_limit": total > RECYCLE_BIN_LIMIT,
    }


async def _restore_workpaper(db: AsyncSession, user: User, row) -> None:
    """底稿两层恢复；仍在程序裁剪中标为不执行的不恢复（否则恢复出来也不能委派、生成会再跳过）。"""
    from app.services.procedure_scope_retention import TrimScopeUnavailable, load_trimmed_scope
    from app.services.workpaper_recycle_service import restore_from_recycle_bin

    try:
        scope = await load_trimmed_scope(db, row.project_id)
    except TrimScopeUnavailable as e:
        raise HTTPException(status_code=503, detail=e.http_detail())
    owner = scope.trim_owner(row.wp_code)
    if owner:
        raise HTTPException(status_code=409, detail={
            "error": "workpaper_still_trimmed",
            "message": f"底稿 {row.wp_code} 仍在程序裁剪中标为不执行（{owner}），请先在程序裁剪中恢复执行，"
                       "恢复执行会自动把它从回收站恢复",
        })
    await restore_from_recycle_bin(db, row.project_id, [row.wp_code], kind=None, reason="从回收站恢复",
                                   actor_user_id=user.id)


@router.post("/{item_type}/{item_id}/restore")
async def restore_item(
    item_type: str,
    item_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """恢复已删除的记录"""
    tables = _get_recyclable_tables()
    if item_type not in tables:
        raise HTTPException(status_code=400, detail=f"不支持的类型: {item_type}")

    model, label, _ = tables[item_type]
    result = await db.execute(
        select(model).where(model.id == item_id, model.is_deleted == True)  # noqa: E712
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在或未被删除")
    await _authorize_row(db, user, item_type, row)

    if item_type == ATTACHMENT_TYPE:
        # 永久删除服务也会锁同一附件根行。恢复先拿锁并重读状态，避免
        # purge 已经锁住后仍把同一对象恢复，或恢复提交后被旧对象物理删除。
        row = (
            await db.execute(
                select(model)
                .where(model.id == item_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=409, detail="附件已被永久删除，请刷新回收站")
        if not row.is_deleted:
            raise HTTPException(status_code=409, detail="附件已被其他操作恢复，请刷新回收站")

    if item_type == WORKPAPER_TYPE:
        await _restore_workpaper(db, user, row)
        await db.commit()
        return {"message": f"{label}已恢复", "id": str(item_id)}

    if item_type == "adjustment":
        from app.services.adjustment_group_writer import AdjustmentGroupWriter

        try:
            group_id = await AdjustmentGroupWriter(db).restore_by_adjustment_row_id(
                project_id=row.project_id,
                adjustment_row_id=item_id,
                user_id=user.id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await db.commit()
        return {"message": "调整分录组已恢复", "id": str(item_id), "entry_group_id": str(group_id)}

    if item_type == "project":
        from app.services.group_topology_lock import lock_topology_years
        from app.services.project_audit_year import resolve_project_audit_year

        await lock_topology_years(db, [resolve_project_audit_year(row)])
        try:
            await db.refresh(row)
        except (InvalidRequestError, ObjectDeletedError) as exc:
            raise HTTPException(
                status_code=409, detail="项目已被永久删除，请刷新回收站"
            ) from exc
        if not row.is_deleted:
            raise HTTPException(status_code=409, detail="项目已被其他操作恢复，请刷新后重试")
    row.is_deleted = False
    if hasattr(row, "deleted_at"):
        row.deleted_at = None
    if item_type == "disclosure_note":
        # 恢复附注章节 = 用户编辑附注：与编辑器「恢复章节」同样盖「最近一次编辑」
        # （spec disclosure-note-template-word-realignment Task 17）
        from app.services.note_edit_stamp import stamp_note_edit

        stamp_note_edit(row, user.id)
    if item_type == "project":
        # consol-tree-three-code-autobuild 需求 7.2：恢复项目后按三码重算本年度派生链接
        from app.services.group_links import sync_group_links_for

        await sync_group_links_for(db, row)
    await db.commit()

    return {"message": f"{label}已恢复", "id": str(item_id)}


async def _purge_adjustment_group(db: AsyncSession, anchor, user=None) -> tuple[UUID, int]:
    """永久删除完整调整分录组；明细先删，避免留下孤儿或撞 FK。

    同一事务连带删组级工作流数据（复核任务 / 处理事件 / 客户入账 / 协作 / 编辑锁 / 涉及的组都已不存在的通知，
    ``adjustment_group_purge``），并写一条审计日志（spec trim-review-followup-closure R3）。
    """
    from app.models.audit_platform_models import Adjustment, AdjustmentEntry
    from app.services.adjustment_group_purge import misstatement_refs, purge_group_records

    active = (await db.execute(select(func.count()).select_from(Adjustment).where(
        Adjustment.project_id == anchor.project_id,
        Adjustment.entry_group_id == anchor.entry_group_id,
        Adjustment.is_deleted == False,  # noqa: E712
    ))).scalar() or 0
    if active:
        raise HTTPException(status_code=409, detail="该分录组已有活跃行，永久删除已取消")
    if await misstatement_refs(db, anchor.project_id, anchor.entry_group_id):
        raise HTTPException(status_code=409, detail="该分录组已转为未更正错报，请先处理错报记录再永久删除")
    adjustment_no = getattr(anchor, "adjustment_no", None)
    await db.execute(delete(AdjustmentEntry).where(
        AdjustmentEntry.entry_group_id == anchor.entry_group_id,
        AdjustmentEntry.is_deleted == True,  # noqa: E712
    ))
    result = await db.execute(delete(Adjustment).where(
        Adjustment.project_id == anchor.project_id,
        Adjustment.entry_group_id == anchor.entry_group_id,
        Adjustment.is_deleted == True,  # noqa: E712
    ))
    deleted_rows = int(result.rowcount or 0)
    cleared = await purge_group_records(db, anchor.project_id, anchor.entry_group_id)
    from app.services.audit_log_helper import append_audit_log

    await append_audit_log(db, {
        "user_id": getattr(user, "id", None), "project_id": anchor.project_id,
        "action": "adjustment_group_purged", "resource_type": "adjustment_group",
        "resource_id": str(anchor.entry_group_id),
        "details": {"adjustment_no": adjustment_no, "adjustment_rows": deleted_rows,
                    "cleared": {k: v for k, v in cleared.items() if v}},
    })
    return anchor.entry_group_id, deleted_rows


@router.delete("/{item_type}/{item_id}")
async def permanently_delete(
    item_type: str,
    item_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """永久删除记录（不可恢复）"""
    tables = _get_recyclable_tables()
    if item_type not in tables:
        raise HTTPException(status_code=400, detail=f"不支持的类型: {item_type}")
    if item_type == WORKPAPER_TYPE:
        raise HTTPException(status_code=409, detail=WORKPAPER_PURGE_FORBIDDEN)

    model, label, _ = tables[item_type]
    result = await db.execute(
        select(model).where(model.id == item_id, model.is_deleted == True)  # noqa: E712
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在或未被删除")
    await _authorize_row(db, user, item_type, row)
    if item_type == "project":
        row = (await _lock_deleted_projects_for_purge(db, [row]))[0]
    if item_type == ATTACHMENT_TYPE:
        # 归档 423 / 法定保全 423 / 仍被引用 409，对管理员同样生效（spec attachment-security-baseline 需求 4.3）
        from app.services.attachment_destructive_guard import assert_destructible
        from app.services.attachment_permanent_delete_service import (
            AttachmentPurgeBlocked,
            permanently_delete_attachment,
        )

        await assert_destructible(db, user, row, operation="purge")
        try:
            purged = await permanently_delete_attachment(db, row)
        except AttachmentPurgeBlocked as exc:
            raise HTTPException(status_code=409, detail={
                "error_code": "ATTACHMENT_IN_USE",
                "message": str(exc),
            }) from exc
        await db.commit()
        cleanup = await _unlink_purged_files(db, purged.file_refs)
        return {
            "message": f"{label}已永久删除" + _cleanup_message(cleanup),
            "id": str(item_id),
            "file_cleanup": cleanup,
        }

    if item_type == "project":
        # 🔴 原写 `_cascade_delete_project(db, item_id)` 在全仓根本不存在
        #    （只有这一处引用）⇒ 这个分支一调就 NameError。正确入口是
        #    同文件 `_purge_project_in_current_transaction`（已在批量删除路径上使用）。
        await _purge_project_in_current_transaction(db, user, item_id)
    elif item_type == "adjustment":
        group_id, deleted_rows = await _purge_adjustment_group(db, row, user)
        await db.commit()
        return {
            "message": "调整分录组已永久删除",
            "id": str(item_id),
            "entry_group_id": str(group_id),
            "deleted_rows": deleted_rows,
        }
    else:
        file_refs = []
    await db.delete(row)

    await db.commit()
    cleanup = await _unlink_purged_files(db, file_refs)
    return {"message": f"{label}已永久删除" + _cleanup_message(cleanup), "id": str(item_id),
            **({"file_cleanup": cleanup} if file_refs else {})}


async def _unlink_purged_files(db: AsyncSession, file_refs) -> dict[str, int]:
    """提交之后删无人引用的附件文件（spec attachment-archive-and-a-class-evidence 需求 9）。"""
    from app.services.attachment_file_purge import unlink_unreferenced_files

    return await unlink_unreferenced_files(db, file_refs) if file_refs else {}


def _cleanup_message(stats: dict[str, int]) -> str:
    from app.services.attachment_file_purge import cleanup_message

    return cleanup_message(stats)


@router.post("/batch-delete")
async def batch_permanently_delete(
    body: BulkRequest,
    item_type: str = Query(..., description="记录类型：project/adjustment/working_paper 等"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """批量永久删除回收站中的记录（不可恢复）"""
    tables = _get_recyclable_tables()
    if item_type not in tables:
        raise HTTPException(status_code=400, detail=f"不支持的类型: {item_type}")
    if item_type == WORKPAPER_TYPE:
        raise HTTPException(status_code=409, detail=WORKPAPER_PURGE_FORBIDDEN)

    model, label, _ = tables[item_type]
    rows = (await db.execute(
        select(model).where(model.id.in_(body.ids), model.is_deleted == True)  # noqa: E712
    )).scalars().all()
    for row in rows:
        await _authorize_row(db, user, item_type, row)
    if item_type == ATTACHMENT_TYPE:
        from app.services.attachment_permanent_delete_service import batch_purge_attachments

        result, file_refs = await batch_purge_attachments(db, user, rows, body.ids)
        await db.commit()
        result["file_cleanup"] = await _unlink_purged_files(db, file_refs)
        return result
    if item_type == "project":
        # 必须走统一 purge service（保留期、级联子表、文件清理）；3cd7352a6（2026-11-01）合并时丢了这行 return，
        # 批量永久删项目一直落到下面的 bulk_hard_delete、按 ORM 直接删 projects 行
        rows = await _lock_deleted_projects_for_purge(db, list(rows))
        return await _batch_purge_projects(db, user, list(rows), body.ids)
    if item_type == "adjustment":
        representatives: dict[UUID, Any] = {}
        for row in rows:
            representatives.setdefault(row.entry_group_id, row)
        succeeded: list[str] = []
        failed: list[dict[str, str]] = []
        for group_id, anchor in representatives.items():
            try:
                async with db.begin_nested():
                    await _purge_adjustment_group(db, anchor, user)
                succeeded.append(str(group_id))
            except HTTPException as exc:
                failed.append({"id": str(group_id), "error": str(exc.detail)})
        found_row_ids = {row.id for row in rows}
        failed.extend({"id": str(row_id), "error": "记录不存在或未在回收站"} for row_id in body.ids if row_id not in found_row_ids)
        await db.commit()
        return {
            "succeeded": succeeded,
            "failed": failed,
            "total": len(body.ids),
            "success_count": len(succeeded),
            "fail_count": len(failed),
        }
    result = await bulk_hard_delete(db, model, body.ids, filter_deleted=True)
    await db.commit()
    return result
async def _purge_deleted_attachments(db: AsyncSession, user: User):
    """清空附件服务委托；提交和物理文件清理仍由路由统一负责。"""
    from app.services.attachment_permanent_delete_service import purge_deleted_attachments

    return await purge_deleted_attachments(db, user)


@router.post("/empty")
async def empty_recycle_bin(
    item_type: str | None = Query(None, description="清空指定类型，不传则清空全部"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """清空回收站（永久删除所有已软删除的记录，仅管理员；底稿不清除）

    对于项目类型，需要按 FK 依赖顺序级联删除子表数据。
    """
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="清空回收站会永久删除全部项目的已删除数据，仅管理员可操作")
    if item_type == WORKPAPER_TYPE:
        raise HTTPException(status_code=409, detail=WORKPAPER_PURGE_FORBIDDEN)

    tables = _get_recyclable_tables()

    if item_type == ATTACHMENT_TYPE:
        count, skipped, file_refs = await _purge_deleted_attachments(db, user)
        await db.commit()
        cleanup = await _unlink_purged_files(db, file_refs)
        return {"message": f"已永久删除 {count} 条记录" + _skipped_message(skipped) + _cleanup_message(cleanup),
                "deleted_count": count, "skipped": skipped, "file_cleanup": cleanup}

    # 如果指定了非 project 类型，直接删
    if item_type == "adjustment":
        from app.models.audit_platform_models import Adjustment

        rows = list((await db.execute(select(Adjustment).where(
            Adjustment.is_deleted == True,  # noqa: E712
        ))).scalars().all())
        representatives: dict[tuple[UUID, UUID], Any] = {}
        for row in rows:
            representatives.setdefault((row.project_id, row.entry_group_id), row)
        deleted_groups = 0
        for anchor in representatives.values():
            await _purge_adjustment_group(db, anchor, user)
            deleted_groups += 1
        await db.commit()
        return {"message": f"已永久删除 {deleted_groups} 笔调整分录", "deleted_count": deleted_groups}

    if item_type and item_type != "project" and item_type in tables:
        model = tables[item_type][0]
        if hasattr(model, "is_deleted"):
            result = await db.execute(delete(model).where(model.is_deleted == True))  # noqa: E712
            await db.commit()
            return {"message": f"已永久删除 {result.rowcount} 条记录", "deleted_count": result.rowcount}
        return {"message": "该类型不支持软删除", "deleted_count": 0}

    # 获取并冻结待删除项目；每个项目由统一 purge service 在 SAVEPOINT 内原子处理。
    deleted_projects = list((await db.execute(
        select(Project).where(Project.is_deleted == True)  # noqa: E712
    )).scalars().all())
    deleted_projects = await _lock_deleted_projects_for_purge(db, deleted_projects)
    project_result = await _batch_purge_projects(
        db, user, deleted_projects, [row.id for row in deleted_projects],
    )
    if item_type == "project":
        return {
            **project_result,
            "message": (
                f"已永久删除 {project_result['success_count']} 个项目"
                + (f"，{project_result['fail_count']} 个项目未删除" if project_result["fail_count"] else "")
                + _cleanup_message(project_result["file_cleanup"])
            ),
        }

    deleted_count = int(project_result["success_count"])
    skipped: dict[str, int] = {}
    file_refs = []
    failures: list[dict[str, str]] = list(project_result["failed"])

    # 项目先完整删除；再清理其余仍在回收站的独立记录。每类用 SAVEPOINT，失败不虚增成功数。
    for tbl_key, (model, label, _) in tables.items():
        if tbl_key in ("project", WORKPAPER_TYPE):
            continue
        if not hasattr(model, "is_deleted"):
            continue
        if tbl_key == ATTACHMENT_TYPE:
            count, skipped, refs = await _purge_deleted_attachments(db, user)
            deleted_count += count
            file_refs.extend(refs)
            continue
        if tbl_key == "adjustment":
            from app.models.audit_platform_models import Adjustment

            rows = list((await db.execute(select(Adjustment).where(
                Adjustment.is_deleted == True,  # noqa: E712
            ))).scalars().all())
            representatives: dict[tuple[UUID, UUID], Any] = {}
            for row in rows:
                representatives.setdefault((row.project_id, row.entry_group_id), row)
            for anchor in representatives.values():
                await _purge_adjustment_group(db, anchor, user)
                deleted_count += 1
            continue
        # 🔴 原写直接用 `savepoint` 却从未 `begin_nested()` ⇒ NameError。
        #    按同文件 `_batch_purge_projects` 的形式补上保存点。
        savepoint = await db.begin_nested()
        try:
            result = await db.execute(delete(model).where(model.is_deleted == True))  # noqa: E712
            count = int(result.rowcount or 0)
            await savepoint.commit()
        except Exception as exc:
            await savepoint.rollback()
            failures.append({"id": tbl_key, "error": f"{label}清理失败：{type(exc).__name__}"})
            continue
        deleted_count += count

    await db.commit()
    standalone_cleanup = await _unlink_purged_files(db, file_refs)
    project_cleanup = project_result["file_cleanup"]
    cleanup = {
        key: int(project_cleanup.get(key, 0)) + int(standalone_cleanup.get(key, 0))
        for key in {"deleted", "kept_referenced", "skipped_outside_root", "failed"}
    }
    return {
        "message": f"已永久删除 {deleted_count} 条记录（底稿不支持彻底删除，仍保留在回收站）"
                   + _skipped_message(skipped) + _cleanup_message(cleanup),
        "deleted_count": deleted_count,
        "skipped": skipped,
        "failed": failures,
        "fail_count": len(failures),
        "file_cleanup": cleanup,
    }


def _skipped_message(skipped: dict[str, int]) -> str:
    from app.services.attachment_destructive_guard import SKIP_REASONS

    if not skipped:
        return ""
    return "；以下附件未删除：" + "、".join(f"{SKIP_REASONS[k]} {v} 个" for k, v in skipped.items())


@router.get("/stats")
async def recycle_bin_stats(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """回收站统计（各类型数量；只含当前用户是成员的项目，admin 全部）"""
    tables = _get_recyclable_tables()
    visible = await _visible_project_ids(db, user)
    stats = {}
    total = 0

    for tbl_key, (model, label, _) in tables.items():
        if not hasattr(model, "is_deleted"):
            continue
        scope = _visibility_filter(tbl_key, model, visible, user)
        if scope is False:
            continue
        count_q = select(func.count()).select_from(model).where(model.is_deleted == True)  # noqa: E712
        if scope is not None:
            count_q = count_q.where(scope)
        count_result = await db.execute(count_q)
        count = count_result.scalar() or 0
        if count > 0:
            stats[tbl_key] = {"label": label, "count": count}
        total += count

    return {
        "total": total,
        "limit": RECYCLE_BIN_LIMIT,
        "is_over_limit": total > RECYCLE_BIN_LIMIT,
        "by_type": stats,
    }
