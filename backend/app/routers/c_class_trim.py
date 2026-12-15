"""C 类一键裁剪 API（spec c-class-one-click-trim R2 / R3）。

- ``GET  /api/projects/{pid}/c-class-trim/plan``：弹窗数据（分类与资格、按科目逐张的表与程序行、当前状态）。
- ``POST /api/projects/{pid}/c-class-trim/preview``：目标集合、表级增删、整行条目与粗裁预览凭证、``plan_digest``。
- ``POST /api/projects/{pid}/c-class-trim/apply``：核对摘要后执行；勾选为空 = 撤销本功能的全部裁剪。
- ``GET  /api/projects/{project_id}/c-class-trim/status``：项目有没有生效的 C 类裁剪（程序裁剪页决定默认隐藏）。

plan / preview / apply 挂项目委派人守卫 ``require_project_delegator_pid``（与程序裁剪 preview / apply 同一道门）；
status 只读，项目成员即可（程序裁剪页对只读成员也开放）。service 只 flush，这里 commit，出错回滚。
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_project_access
from app.services import c_class_trim_service as svc
from app.services.procedure_authorization import DelegatorContext, require_project_delegator_pid

router = APIRouter(prefix="/api/projects", tags=["procedure-row-tasks"])


class CClassTrimPreviewRequest(BaseModel):
    trim_keys: list[str] = Field(default_factory=list, max_length=3000)
    reason: str = Field(default="", max_length=svc.MAX_REASON_LENGTH)


class CClassTrimApplyRequest(CClassTrimPreviewRequest):
    plan_digest: str = Field(min_length=1, max_length=64)
    preview_id: UUID | None = None
    request_id: str = Field(min_length=1, max_length=80)
    confirm_substantive_recycle: bool = False


@router.get("/{project_id}/c-class-trim/status")
async def c_class_trim_status(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_project_access("readonly")),
):
    return await svc.status_view(db, project_id)


@router.get("/{pid}/c-class-trim/plan")
async def c_class_trim_plan(
    pid: UUID,
    db: AsyncSession = Depends(get_db),
    _guard: DelegatorContext = Depends(require_project_delegator_pid),
):
    return await svc.plan_view(db, pid)


@router.post("/{pid}/c-class-trim/preview")
async def c_class_trim_preview(
    pid: UUID,
    body: CClassTrimPreviewRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _guard: DelegatorContext = Depends(require_project_delegator_pid),
):
    try:
        result = await svc.preview(db, pid, actor_user_id=user.id, trim_keys=body.trim_keys, reason=body.reason)
    except Exception:
        await db.rollback()
        raise
    await db.commit()
    return result


@router.post("/{pid}/c-class-trim/apply")
async def c_class_trim_apply(
    pid: UUID,
    body: CClassTrimApplyRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
    _guard: DelegatorContext = Depends(require_project_delegator_pid),
):
    try:
        result = await svc.apply(
            db, pid, actor_user_id=user.id, trim_keys=body.trim_keys, reason=body.reason,
            plan_digest=body.plan_digest, preview_id=body.preview_id, request_id=body.request_id,
            confirm_substantive_recycle=body.confirm_substantive_recycle)
    except Exception:
        await db.rollback()
        raise
    await db.commit()
    return result
