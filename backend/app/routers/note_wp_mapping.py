"""附注-底稿映射 API

Phase 9 Task 9.21
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_project_access
from app.models.core import User
from app.schemas._common import OptionalAmountDecimal
from app.services.note_edit_gate import require_note_edit_access
from app.services.note_readiness_service import run_validation_best_effort
from app.services.note_wp_mapping_service import NoteWpMappingService

router = APIRouter(prefix="/api/disclosure-notes", tags=["note-wp-mapping"])


# 原先被 disclosure_notes 的 /{project_id}/{year} 截走、从未可达（只挂了登录）；2026-10-31 改由 router_registry
# 先注册后可达，按附注其余只读端点同级补项目只读鉴权（spec platform-performance-residual-findings-closure）。
@router.get("/{project_id}/wp-mapping")
async def get_mapping(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_project_access("readonly")),
):
    svc = NoteWpMappingService(db)
    return await svc.get_mapping(project_id)


@router.put("/{project_id}/wp-mapping")
async def update_mapping(
    project_id: UUID,
    mapping: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _gate=Depends(require_note_edit_access(consol_lock=False)),
):
    svc = NoteWpMappingService(db)
    result = await svc.update_mapping(project_id, mapping)
    await db.commit()
    return result


@router.post("/{project_id}/{year}/refresh-from-workpapers")
async def refresh_from_workpapers(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _gate=Depends(require_note_edit_access(consol_lock=False)),
):
    svc = NoteWpMappingService(db)
    result = await svc.refresh_from_workpapers(project_id, year)
    await db.commit()
    # 透传更丰富返回体：显式添加 cells_updated 便于前端消费
    # service 返回 refreshed=cells_updated（向后兼容旧键名），
    # 同时增加 cells_updated 明确语义供前端区分提示文案（Req 2.7, 2.8）
    result["cells_updated"] = result.get("refreshed", 0)
    # P0-4（附注联动复盘）：刷新后自动补跑校验并落库（fail-open，不影响已提交刷新）
    result["validation"] = await run_validation_best_effort(db, project_id, year)
    return result


@router.post("/{project_id}/{year}/refresh-all-bindings")
async def refresh_all_bindings(
    project_id: UUID,
    year: int,
    note_section: str | None = Query(default=None, description="指定章节号则只刷新该章节"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _gate=Depends(require_note_edit_access(consol_lock=False)),
):
    """已退役的错数写路径；显式 410，禁止静默缩小范围后冒充兼容。

    请使用 ``refresh-from-workpapers``（全项目）或 ``{note_section}/refresh-from-workpaper``（当前章）。
    """
    raise HTTPException(status_code=410, detail={
        "error_code": "NOTE_REFRESH_ALL_BINDINGS_RETIRED",
        "message": "该刷新入口已退役，请使用附注页“刷新”或“全部刷新”",
        "replacement": f"/api/disclosure-notes/{project_id}/{year}/refresh-from-workpapers",
    })


@router.post("/{project_id}/{year}/{note_section}/refresh-from-workpaper")
async def refresh_section_from_workpaper(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _gate=Depends(require_note_edit_access(consol_lock=False)),
):
    """只重算单个章节的科目数据（当前页面刷新）。

    与项目级 refresh-from-workpapers 区别：后端仅重算 note_section 本节，
    使「刷新」按钮的前后端行为一致（只动当前节，避免全量写库→前端只重载
    当前节造成的其它章节前后端不一致）。
    """
    svc = NoteWpMappingService(db)
    result = await svc.refresh_section_from_workpapers(project_id, year, note_section)
    await db.commit()
    result["cells_updated"] = result.get("refreshed", 0)
    # P0-4：单章节刷新后同样自动补跑校验（fail-open）
    result["validation"] = await run_validation_best_effort(db, project_id, year)
    return result


class ToggleModeRequest(BaseModel):
    row_label: str
    col_index: int  # 数据列序号（从 0 起，不含标签列；与 ``_cell_modes`` 键一致）
    mode: Literal["auto", "manual"]
    manual_value: OptionalAmountDecimal = None


@router.post("/{project_id}/{year}/{note_id}/toggle-mode")
async def toggle_mode(
    project_id: UUID,
    year: int,
    note_id: UUID,
    data: ToggleModeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_note_edit_access(consol_lock=False)),
):
    """改单元格模式 = 用户编辑附注：附注编辑门禁 + 只认本项目本年度的章节 + 以当前用户盖「最近一次编辑」
    （原来只校验登录、按章节 id 不看项目；spec disclosure-note-template-word-realignment Task 17）。"""
    svc = NoteWpMappingService(db)
    result = await svc.toggle_cell_mode(project_id, year, note_id, data.row_label, data.col_index, data.mode,
                                        data.manual_value, user_id=user.id)
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    await db.commit()
    return result
