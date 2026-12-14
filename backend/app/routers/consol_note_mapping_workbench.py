"""合并附注明细映射工作台 API（spec consol-note-mapping-workbench 任务 5 / 7）。

  GET  /api/projects/{pid}/consol-note-workbench                   — 工作台载荷（readonly）
  POST /api/projects/{pid}/consol-note-workbench/row-presets       — 改表对应后重算行对应建议（readonly）
  PUT  /api/projects/{pid}/consol-note-workbench/draft             — 保存草稿（edit，CAS）
  POST /api/projects/{pid}/consol-note-workbench/confirm           — 确认（可选同时汇总）（edit）
  GET  /api/projects/{pid}/consol-note-workbench/export            — 导出空模板 / 半成品（readonly）
  POST /api/projects/{pid}/consol-note-workbench/import            — 导入差异预览（edit，只读不落库）

每个端点都有前端调用方（工作台弹窗），鉴权与既有合并附注明细映射路由对齐。
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import check_consol_lock, require_project_access
from app.models.core import User

router = APIRouter()


def _http(exc: Any) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={
        "error_code": exc.code, "message": exc.message, "detail": exc.detail,
    })


async def _subject_of(db: AsyncSession, project_id: UUID, section_id: str | None) -> str:
    from app.services.consol_note_detail_source_service import resolve_section_template_type
    from app.services.consol_note_section_mapping import resolve_mapping_entry

    entry = resolve_mapping_entry(await resolve_section_template_type(db, project_id), section_id) if section_id else None
    parent = str((entry or {}).get("consol_parent") or "").strip()
    if not parent:
        raise HTTPException(status_code=422, detail={
            "error_code": "SUBJECT_REQUIRED",
            "message": "请指定附注科目（当前章节没有对应的单体附注科目，不能用明细对应工作台）",
        })
    return parent


@router.get("/api/projects/{project_id}/consol-note-workbench")
async def api_get_workbench(
    project_id: UUID,
    year: int = Query(...),
    consol_parent: str | None = Query(None, min_length=1, max_length=128),
    section_id: str | None = Query(None, max_length=64),
    node_key: str | None = Query(None, max_length=128),
    template_id: UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """左右栏、预设、草稿与统计。带 ``template_id`` 时把该规则模板作为最高一级预设套用（只读，不落库）。

    科目可直接给 ``consol_parent``，或给一张合并表的 ``section_id`` 由章节映射换算（附注页从当前章节打开）。
    """
    from app.services.consol_note_workbench_service import WorkbenchError, load_workbench

    if not consol_parent:
        consol_parent = await _subject_of(db, project_id, section_id)
    payload = None
    if template_id is not None:
        from app.services.consol_note_workbench_template_service import get_visible_template

        try:
            payload = (await get_visible_template(db, user, template_id)).payload
        except WorkbenchError as exc:
            raise _http(exc) from exc
    return await load_workbench(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                node_key=node_key, template_payload=payload)


class RowPresetsRequest(BaseModel):
    year: int
    consol_parent: str = Field(min_length=1, max_length=128)
    node_key: str | None = Field(default=None, max_length=128)
    table_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    template_id: UUID | None = None


@router.post("/api/projects/{project_id}/consol-note-workbench/row-presets")
async def api_row_presets(
    project_id: UUID,
    body: RowPresetsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """改了表对应后重算行对应建议（只读）。"""
    from app.services.consol_note_workbench_service import WorkbenchError, suggest_rows

    try:
        payload = None
        if body.template_id is not None:
            from app.services.consol_note_workbench_template_service import get_visible_template

            payload = (await get_visible_template(db, user, body.template_id)).payload
        rows = await suggest_rows(db, project_id=project_id, year=body.year, consol_parent=body.consol_parent,
                                  node_key=body.node_key, table_mappings=body.table_mappings,
                                  template_payload=payload)
    except WorkbenchError as exc:
        raise _http(exc) from exc
    return {"row_mappings": rows}


class DraftRequest(BaseModel):
    year: int
    consol_parent: str = Field(min_length=1, max_length=128)
    node_key: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any]
    expected_version: int | None = None


@router.put("/api/projects/{project_id}/consol-note-workbench/draft")
async def api_save_draft(
    project_id: UUID,
    body: DraftRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    from app.services.consol_note_workbench_service import WorkbenchError, save_draft

    try:
        result = await save_draft(db, project_id=project_id, year=body.year, consol_parent=body.consol_parent,
                                  node_key=body.node_key, payload=body.payload,
                                  expected_version=body.expected_version, user_id=user.id)
    except WorkbenchError as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return result


class ConfirmRequest(BaseModel):
    year: int
    consol_parent: str = Field(min_length=1, max_length=128)
    node_key: str | None = Field(default=None, max_length=128)
    table_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    row_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=100000)
    apply: bool = False


@router.post("/api/projects/{project_id}/consol-note-workbench/confirm")
async def api_confirm_workbench(
    project_id: UUID,
    body: ConfirmRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
    _lock_check=Depends(check_consol_lock),
):
    """确认表对应与行对应；``apply=true`` 时确认后逐表汇总（汇总失败不撤销确认，结果逐表回报）。"""
    from app.services.consol_note_mapping_rule_service import MappingRuleError
    from app.services.consol_note_workbench_service import WorkbenchError, confirm_workbench

    try:
        result = await confirm_workbench(
            db, project_id=project_id, year=body.year, consol_parent=body.consol_parent, node_key=body.node_key,
            table_mappings=body.table_mappings, row_mappings=body.row_mappings, user_id=user.id,
        )
    except (WorkbenchError, MappingRuleError) as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    if body.apply:
        result["applied"] = await _apply_sections(db, project_id, body.year, body.node_key, result["sections"])
    return result


async def _apply_sections(db: AsyncSession, project_id: UUID, year: int, node_key: str | None,
                          section_ids: list[str]) -> list[dict[str, Any]]:
    from app.services.consol_note_detail_apply_service import ApplyError, apply_detail_refresh

    out: list[dict[str, Any]] = []
    for sid in section_ids:
        try:
            res = await apply_detail_refresh(db, project_id=project_id, section_id=sid, year=year, node_key=node_key)
            await db.commit()
            out.append({"section_id": sid, "status": res.get("status", "applied")})
        except ApplyError as exc:
            await db.rollback()
            out.append({"section_id": sid, "status": "failed", "code": exc.code, "message": exc.message})
    return out


@router.get("/api/projects/{project_id}/consol-note-workbench/export")
async def api_export_workbench(
    project_id: UUID,
    year: int = Query(...),
    consol_parent: str = Query(..., min_length=1, max_length=128),
    kind: str = Query("blank", pattern="^(blank|prefilled)$"),
    node_key: str | None = Query(None, max_length=128),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("readonly")),
):
    """导出空模板 / 半成品（不含金额）。"""
    from fastapi.responses import Response

    from app.services.consol_note_workbench_excel import build_workbook
    from app.services.consol_note_workbench_service import load_workbench
    from app.services.formula_management.delivery_export import content_disposition_attachment

    data = await load_workbench(db, project_id=project_id, year=year, consol_parent=consol_parent, node_key=node_key)
    content = build_workbook(data, kind=kind)
    label = "半成品" if kind == "prefilled" else "空模板"
    filename = f"合并附注明细对应_{consol_parent}_{label}.xlsx"
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": content_disposition_attachment(
                        filename, ascii_fallback="consol_note_mapping.xlsx")})


_IMPORT_LIMIT = 10 * 1024 * 1024


@router.post("/api/projects/{project_id}/consol-note-workbench/import")
async def api_import_workbench(
    project_id: UUID,
    year: int = Query(...),
    consol_parent: str = Query(..., min_length=1, max_length=128),
    node_key: str | None = Query(None, max_length=128),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
):
    """解析导入的规则模板：只返回差异预览，不落库（用户确认后前端放进草稿）。"""
    from app.services.consol_note_workbench_excel import ImportFormatError, parse_workbook
    from app.services.consol_note_workbench_service import load_workbench

    content = await file.read(_IMPORT_LIMIT + 1)
    if len(content) > _IMPORT_LIMIT:
        raise HTTPException(status_code=413, detail={"error_code": "FILE_TOO_LARGE", "message": "文件超过 10MB"})
    data = await load_workbench(db, project_id=project_id, year=year, consol_parent=consol_parent, node_key=node_key)
    try:
        return parse_workbook(data, content)
    except ImportFormatError as exc:
        raise HTTPException(status_code=422, detail={"error_code": "IMPORT_FORMAT", "message": str(exc)}) from exc
