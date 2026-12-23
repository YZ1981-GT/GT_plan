"""C 类底稿 → disclosure_notes 模块单向同步端点

POST /api/projects/{project_id}/disclosure-notes/sync-from-workpaper
POST /api/wp-disclosure-sync/{wp_id}/sync-html  (US-3: HTML 渲染器路径)

按 design §12.1 推荐选项 A：底稿是编辑入口，单向 push 到附注模块。
disclosure_notes 模块继续保留独立编辑器（向后兼容），并在前端展示
"此数据由底稿同步" banner。

Validates: Requirements 3.11.5 §4.2（附注双源问题）+ design §12.1
Validates: Requirements US-3（C 类底稿 → 附注自动同步）
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
import sqlalchemy as sa

from app.core.database import get_db
from app.deps import get_current_user, require_project_access
from app.models.core import User
from app.services.disclosure.note_sync_deadlock_retry import run_with_deadlock_retry
from app.services.wp_disclosure_sync_service import (
    ConflictError,
    StandardMismatchError,
    sync_batch_from_workpaper,
    sync_from_workpaper,
    wp_disclosure_sync_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects",
    tags=["wp-disclosure-sync"],
)

# HTML 渲染器路径（US-3）使用独立前缀，避免叠加到 ``/api/projects`` 造成
# ``/api/projects/api/wp-disclosure-sync/...`` 死链（历史前缀 bug 修复）。
html_sync_router = APIRouter(
    prefix="/api/wp-disclosure-sync",
    tags=["wp-disclosure-sync"],
)


# ─── Schemas ─────────────────────────────────────────────────────────────────


class SyncFromWorkpaperRequest(BaseModel):
    """C 类底稿 → disclosure_notes 同步请求体"""

    wp_id: UUID = Field(..., description="源底稿 ID")
    sheet_name: str = Field(..., min_length=1, description="C 类附注 sheet 名")
    section_id: str = Field(
        ...,
        min_length=1,
        description='附注 section（如 "五-1-1 应收账款"）',
    )
    sub_table_data: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "子表数据：sub_table_id → 行列表。`_` 前缀键为元数据："
            "`_note_texts`（叙述正文）、`_removed_table_keys`（改版后待删除的旧表名）。"
            "非元数据键的值由服务层 `normalize_sub_table_data` 归一为行列表。"
        ),
    )
    columns: dict[str, list[dict]] | None = Field(
        None,
        description="列头元数据：sub_table_id → ColumnDef[]（{key,label,is_label?,align?,format?}），供附注模块投影渲染源模板表样",
    )
    current_standard: str = Field(
        ...,
        min_length=1,
        description='当前准则（如 "soe_standalone" / "listed_standalone"）',
    )
    year: int | None = Field(
        None,
        description="审计年度（可选；不传时取当前年）",
    )
    skip_auto_validation: bool = Field(
        False,
        description=(
            "本次同步后不自动补跑全项目附注校验。只给「一次刷新要连写几十条」的调用方用"
            "（离屏披露刷新逐章节同步 59 条，逐条各跑一次校验实测 343~500ms/次，"
            "而刷新末尾的 refresh-from-workpapers 本来就会统一校验一次 ⇒ 逐条那次纯重复）。"
            "单条人工保存保持默认 false，行为不变。"
        ),
    )


class SyncFromWorkpaperResponse(BaseModel):
    """同步结果"""

    success: bool
    section_id: str
    synced_at: str
    rows_synced: int
    created: bool = Field(
        ...,
        description="是否新建了 disclosure_notes 记录（False=更新现有）",
    )
    texts_synced: int = Field(0, description="写入的叙述正文章节数")
    # 以下字段服务层早就返回，原响应模型没声明 ⇒ 被 FastAPI 按 response_model 过滤掉，前端读到的恒为 undefined
    # （行级合并 fail closed 的提示从未出现过；spec note-pull-followup-closure R3 补齐，test_wp_disclosure_sync 钉住）
    revived: bool = Field(False, description="是否复活了被软删的同键章节")
    blocked_by_manual_override: bool = Field(False, description="是否被整节人工覆盖守卫拦下（表格未写）")
    row_scoped_tables: list[str] = Field(default_factory=list, description="本次走行级合并的表")
    row_scope_unresolved: list[str] = Field(default_factory=list, description="段边界解析失败而跳过写入的表")
    row_scope_unresolved_reasons: dict[str, str] = Field(default_factory=dict, description="逐表的解析失败原因")
    push_kept: list[dict[str, Any]] = Field(
        default_factory=list,
        description="公式推送写过、本次同步来的值与之不同而保持推送值的格（以试算表审定数为准）",
    )
    skipped: bool = Field(False, description="未写入：章节不适用于本项目口径，或从未由底稿同步、已有人工填写（见 reason）")
    reason: str | None = Field(None, description="跳过原因（section_not_applicable_to_report_scope / manual_values_never_synced）")
    blocked_writes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="写入归属被拒的格（spec formula-writer-ownership-and-stale design §13）",
    )
    pruned_rows: dict[str, int] = Field(
        default_factory=dict,
        description="按实际内容出行去掉的金额全空 / 全零行数 {表名: 行数}（spec disclosure-dynamic-rows-from-workpaper R8）",
    )
    overridden_formula_sections: list[str] = Field(
        default_factory=list,
        description="本次底稿同步覆盖过的「原由公式推送驱动」的章节号（通道竞争可发现性，"
                    "spec note-formula-disclosure-chain-closure R4；只回报不仲裁）",
    )


class SyncBatchItem(BaseModel):
    """批量同步中的单个章节载荷"""

    sheet_name: str = Field(..., min_length=1)
    section_id: str = Field(..., min_length=1)
    sub_table_data: dict[str, Any] = Field(
        default_factory=dict,
        description="子表数据（含 `_` 前缀元数据键，同单章节同步）",
    )
    columns: dict[str, list[dict]] | None = Field(None, description="列头元数据 sub_table_id → ColumnDef[]")
    owner_key: str | None = Field(
        None,
        min_length=1,
        description="该章节内的稳定子表 owner；与 replace_owned_tables 配合由服务端计算删除差集",
    )
    replace_owned_tables: bool = Field(
        False,
        description="是否以本次表集合替换该 owner 上次成功集合；纯叙述章节必须为 false",
    )


class SyncBatchFromWorkpaperRequest(BaseModel):
    """多章节一次事务同步请求"""

    wp_id: UUID
    current_standard: str = Field(..., min_length=1)
    items: list[SyncBatchItem] = Field(..., min_length=1)
    year: int | None = None
    require_all_applied: bool = Field(
        False,
        description="任一章节被跳过、人工覆盖拦截或行段未解析时整批回滚",
    )
    skip_auto_validation: bool = Field(
        False,
        description="同单条端点：批量写入后不自动补跑全项目校验（刷新末尾统一跑一次）",
    )


class StandardMismatchDetail(BaseModel):
    """409 跨主体类型准则冲突详情"""

    code: str = "STANDARD_MISMATCH"
    detail: str
    project_standard: str
    requested_standard: str
    allowed: list[str] = Field(default_factory=list)


def _standard_mismatch_http(exc: StandardMismatchError) -> HTTPException:
    """跨主体类型同步 → 409（拒绝写入，避免污染另一变体的章节）。"""
    return HTTPException(
        status_code=409,
        detail={
            "code": exc.code,
            "detail": str(exc),
            "project_standard": exc.project_standard,
            "requested_standard": exc.requested_standard,
            "allowed": exc.allowed,
        },
    )


class SyncBatchFromWorkpaperResponse(BaseModel):
    """批量同步结果"""

    success: bool
    sections_synced: int
    rows_synced: int
    texts_synced: int = 0
    synced_at: str
    results: list[dict] = Field(default_factory=list)


# ─── Endpoint ────────────────────────────────────────────────────────────────


async def _autorun_validation(
    db: AsyncSession, project_id: UUID, year: int | None
) -> None:
    """底稿同步后自动补跑附注校验（P0-4，fail-open，不改响应体）。

    year 缺省时由 ``run_validation_best_effort`` 的调用方负责——此处按
    ``projects.audit_year`` 权威解析（与同步端点同口径），解析失败则跳过。
    """
    try:
        from app.services.note_readiness_service import run_validation_best_effort
        from app.services.wp_disclosure_sync_service import _resolve_target_year

        eff_year = await _resolve_target_year(db, project_id, year)
        if eff_year:
            await run_validation_best_effort(db, project_id, eff_year)
    except Exception as err:  # pragma: no cover — 纯附加动作
        logger.warning("autorun validation after sync skipped: %s", err)


async def _publish_note_saved(
    db: AsyncSession,
    project_id: UUID,
    year: int | None,
    section_ids: list[str],
    *,
    wp_id: UUID,
) -> None:
    """披露数据提交后逐章节发布统一附注变更事件；失败不影响已提交同步。"""
    try:
        from app.models.audit_platform_schemas import EventPayload, EventType
        from app.services.event_bus import event_bus
        from app.services.wp_disclosure_sync_service import _resolve_target_year

        effective_year = await _resolve_target_year(db, project_id, year)
        if not effective_year:
            return
        for section_id in dict.fromkeys(section_ids):
            if section_id:
                await event_bus.publish(EventPayload(
                    event_type=EventType.NOTE_SECTION_SAVED,
                    project_id=project_id,
                    year=effective_year,
                    extra={
                        "section_code": section_id,
                        "action": "workpaper_disclosure_sync",
                        "wp_id": str(wp_id),
                    },
                ))
    except Exception as err:  # pragma: no cover — 业务已提交，通知只能 fail-open
        logger.warning("publish NOTE_SECTION_SAVED after disclosure sync skipped: %s", err, exc_info=True)


@router.post(
    "/{project_id}/disclosure-notes/sync-from-workpaper",
    response_model=SyncFromWorkpaperResponse,
    responses={
        409: {
            "model": StandardMismatchDetail,
            "description": "current_standard 与项目主体类型冲突（拒绝写入）",
        },
    },
)
async def sync_disclosure_from_workpaper(
    project_id: UUID,
    body: SyncFromWorkpaperRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
) -> SyncFromWorkpaperResponse:
    """C 类附注 sheet 保存触发的单向同步端点。

    EARS:
    - WHEN 用户在 C 类 sheet 保存附注披露数据 THEN 系统 SHALL 自动 push 到
      disclosure_notes 模块对应 section
    - WHEN disclosure_notes 模块直接编辑 THEN 系统 SHALL 仅更新 disclosure_notes 表，
      不反向写回 C 类 sheet
    """
    try:
        # 死锁兜底（spec note-stale-concurrency-deadlock-closure R4）：同步幂等，
        # PG 判环后 abort 的一方重放即可；超限如实失败不假装成功。
        result = await run_with_deadlock_retry(
            lambda: sync_from_workpaper(
                db,
                project_id,
                wp_id=body.wp_id,
                sheet_name=body.sheet_name,
                section_id=body.section_id,
                sub_table_data=body.sub_table_data,
                current_standard=body.current_standard,
                user=current_user,
                year=body.year,
                sub_table_columns=body.columns,
            ),
            label="sync-from-workpaper",
            db=db,
        )
    except StandardMismatchError as exc:
        raise _standard_mismatch_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "sync_disclosure_from_workpaper failed: project=%s wp_id=%s section=%s",
            project_id, body.wp_id, body.section_id,
        )
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"附注同步失败: {exc}",
        ) from exc

    if "skipped_reason" in result:
        # 项目没有审计年度、载荷也没带年度：服务层不按今年猜、不写入。原来把这个结果直接构造响应模型 ⇒ 缺必填字段
        # 抛 ValidationError、对外是 500（spec note-pull-followup-closure R3 顺带修）
        raise HTTPException(status_code=422, detail=f"附注未同步：{result['skipped_reason']}")

    if not result.get("blocked_by_manual_override") and not result.get("skipped"):
        await _publish_note_saved(
            db, project_id, body.year, [result["section_id"]], wp_id=body.wp_id,
        )

    # P0-4（附注联动复盘）：底稿同步成功（service 内已 commit）后自动补跑一次附注校验
    # 并落库，使 findings 在附注树/看板上可见。fail-open，不影响已提交的同步结果。
    # 批量写入调用方（离屏披露刷新）显式跳过：刷新末尾 refresh-from-workpapers 会统一校验一次，
    # 逐条各跑一次是纯重复（实测单次 343~500ms × 59 条）。
    if not body.skip_auto_validation:
        await _autorun_validation(db, project_id, body.year)

    return SyncFromWorkpaperResponse(**result)


@router.post(
    "/{project_id}/disclosure-notes/sync-batch-from-workpaper",
    response_model=SyncBatchFromWorkpaperResponse,
    responses={
        409: {
            "model": StandardMismatchDetail,
            "description": "current_standard 与项目主体类型冲突（拒绝写入）",
        },
    },
)
async def sync_disclosure_batch_from_workpaper(
    project_id: UUID,
    body: SyncBatchFromWorkpaperRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
) -> SyncBatchFromWorkpaperResponse:
    """多章节一次事务同步（国企 G7 等跨章节编排器用）。"""
    try:
        # 死锁兜底（同单章节端点口径）
        result = await run_with_deadlock_retry(
            lambda: sync_batch_from_workpaper(
                db,
                project_id,
                wp_id=body.wp_id,
                current_standard=body.current_standard,
                items=[item.model_dump() for item in body.items],
                user=current_user,
                year=body.year,
                require_all_applied=body.require_all_applied,
            ),
            label="sync-batch-from-workpaper",
            db=db,
        )
    except StandardMismatchError as exc:
        raise _standard_mismatch_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "sync_disclosure_batch_from_workpaper failed: project=%s wp_id=%s",
            project_id, body.wp_id,
        )
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"附注批量同步失败: {exc}",
        ) from exc

    changed_sections = [
        str(item.get("section_id") or "")
        for item in result.get("results", [])
        if not item.get("blocked_by_manual_override") and not item.get("skipped")
    ]
    await _publish_note_saved(db, project_id, body.year, changed_sections, wp_id=body.wp_id)
    if not body.skip_auto_validation:
        await _autorun_validation(db, project_id, body.year)

    return SyncBatchFromWorkpaperResponse(**result)


# ─── US-3: HTML 渲染器路径同步端点 ───────────────────────────────────────────


class SyncFromHtmlRequest(BaseModel):
    """HTML 渲染器 C 类底稿 → disclosure_notes 同步请求体"""

    sheet_name: str = Field(..., min_length=1, description="C 类附注 sheet 名")
    sub_table_data: dict = Field(
        default_factory=dict,
        description="子表数据",
    )
    columns: dict | None = Field(None, description="列头元数据 sub_table_id → ColumnDef[]")


class SyncFromHtmlResponse(BaseModel):
    """HTML 同步结果"""

    success: bool
    synced: bool = False
    section_id: str | None = None
    synced_at: str | None = None
    created: bool | None = None
    reason: str | None = None
    # 与 SyncFromWorkpaperResponse 同名同义（原模型没声明 ⇒ 被过滤；spec note-pull-followup-closure R3）
    row_scoped_tables: list[str] = Field(default_factory=list)
    row_scope_unresolved: list[str] = Field(default_factory=list)
    row_scope_unresolved_reasons: dict[str, str] = Field(default_factory=dict)
    push_kept: list[dict[str, Any]] = Field(default_factory=list)
    blocked_writes: list[dict[str, Any]] = Field(default_factory=list)


class ConflictDetail(BaseModel):
    """409 冲突详情"""

    detail: str
    note_id: str
    note_updated: str
    last_sync_at: str | None = None


@html_sync_router.post(
    "/{wp_id}/sync-html",
    response_model=SyncFromHtmlResponse,
    responses={
        409: {"model": ConflictDetail, "description": "附注侧有更新的手动编辑"},
    },
)
async def sync_html_to_disclosure(
    wp_id: UUID,
    body: SyncFromHtmlRequest,
    force: bool = Query(False, description="强制覆盖（跳过冲突检测）"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SyncFromHtmlResponse:
    """HTML 渲染器 C 类底稿保存后触发的附注同步端点。

    Validates: Requirements US-3（C 类底稿 → 附注自动同步）

    EARS:
    - WHEN GtCNoteTable 保存成功 THEN 系统 SHALL 自动同步到 disclosure_notes
    - WHEN disclosure_notes 有更新的手动编辑 THEN 系统 SHALL 返回 409 冲突
    - WHEN force=true THEN 系统 SHALL 跳过冲突检测强制覆盖
    """
    # 获取底稿所属 project_id
    from app.models.workpaper_models import WorkingPaper
    stmt = sa.select(WorkingPaper.project_id).where(WorkingPaper.id == wp_id)
    result = await db.execute(stmt)
    project_id = result.scalar_one_or_none()

    if not project_id:
        raise HTTPException(status_code=404, detail=f"底稿 {wp_id} 不存在")

    try:
        sync_result = await wp_disclosure_sync_service.sync_from_html(
            db,
            wp_id=wp_id,
            sheet_name=body.sheet_name,
            sub_table_data=body.sub_table_data,
            project_id=project_id,
            user=current_user,
            sub_table_columns=body.columns,
            force=force,
        )
    except ConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "detail": "附注模块有更新的手动编辑",
                "note_id": str(exc.note_id),
                "note_updated": exc.note_updated.isoformat() if exc.note_updated else "",
                "last_sync_at": exc.last_sync_at.isoformat() if exc.last_sync_at else None,
            },
        ) from exc
    except Exception as exc:  # pragma: no cover
        logger.exception(
            "sync_html_to_disclosure failed: wp_id=%s sheet=%s",
            wp_id, body.sheet_name,
        )
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"附注同步失败: {exc}",
        ) from exc

    if sync_result.get("synced") and sync_result.get("section_id"):
        await _publish_note_saved(
            db, project_id, None, [str(sync_result["section_id"])], wp_id=wp_id,
        )
    return SyncFromHtmlResponse(**sync_result)
