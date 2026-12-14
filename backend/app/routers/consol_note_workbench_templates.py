"""合并附注明细映射规则模板 API（spec consol-note-mapping-workbench 任务 6）。

  GET    /api/consol-note-workbench-templates                         — 当前用户可见的模板（登录 + 可见性过滤）
  POST   /api/projects/{pid}/consol-note-workbench-templates          — 把工作台当前对应保存为模板（项目 edit）
  PATCH  /api/consol-note-workbench-templates/{id}                    — 改名称 / 说明 / 共享范围（所有者或管理员）
  DELETE /api/consol-note-workbench-templates/{id}                    — 软删除（所有者或管理员）

引用模板走 ``GET /api/projects/{pid}/consol-note-workbench?template_id=…``（当前项目 readonly + 模板可见）。
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_project_access
from app.models.core import User

router = APIRouter()


def _http(exc: Any) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={
        "error_code": exc.code, "message": exc.message, "detail": exc.detail,
    })


@router.get("/api/consol-note-workbench-templates")
async def api_list_mapping_templates(
    template_type: str | None = Query(None, max_length=20),
    consol_parent: str | None = Query(None, max_length=128),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.services.consol_note_workbench_template_service import list_templates

    return {"items": await list_templates(db, user, template_type=template_type, consol_parent=consol_parent)}


class SaveTemplateRequest(BaseModel):
    year: int
    consol_parent: str = Field(min_length=1, max_length=128)
    node_key: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    share_scope: Literal["personal", "team"] = "personal"
    table_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    row_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=100000)


@router.post("/api/projects/{project_id}/consol-note-workbench-templates")
async def api_save_mapping_template(
    project_id: UUID,
    body: SaveTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_project_access("edit")),
):
    """目标行名按服务端模板行补齐（不信任客户端），口径取当前合并项目的附注口径。"""
    from app.services.consol_note_workbench_template_service import build_payload, create_template
    from app.services.consol_note_workbench_service import WorkbenchError
    from app.services.consol_note_workbench_source import load_workbench_source

    source = await load_workbench_source(db, project_id=project_id, year=body.year,
                                         consol_parent=body.consol_parent, node_key=body.node_key)
    if not source["targets"]:
        raise HTTPException(status_code=404, detail={"error_code": "SUBJECT_NOT_FOUND",
                                                     "message": f"附注科目「{body.consol_parent}」没有可对应的合并表"})
    payload = build_payload(body.table_mappings, body.row_mappings,
                            {t["consol_section_id"]: t for t in source["targets"]})
    try:
        result = await create_template(
            db, user=user, project_id=project_id, name=body.name, description=body.description,
            template_type=source["template_type"], consol_parent=body.consol_parent,
            share_scope=body.share_scope, payload=payload,
        )
    except WorkbenchError as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return result


class UpdateTemplateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    share_scope: Literal["personal", "team"] | None = None


@router.patch("/api/consol-note-workbench-templates/{template_id}")
async def api_update_mapping_template(
    template_id: UUID,
    body: UpdateTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.services.consol_note_workbench_template_service import update_template
    from app.services.consol_note_workbench_service import WorkbenchError

    try:
        result = await update_template(db, user=user, template_id=template_id,
                                       changes=body.model_dump(exclude_unset=True))
    except WorkbenchError as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return result


@router.delete("/api/consol-note-workbench-templates/{template_id}")
async def api_delete_mapping_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.services.consol_note_workbench_template_service import delete_template
    from app.services.consol_note_workbench_service import WorkbenchError

    try:
        await delete_template(db, user=user, template_id=template_id)
    except WorkbenchError as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return {"deleted": True}
